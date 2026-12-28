#!/usr/bin/env python3
"""Passes questions from aboleth's Ask tab to the Claude Code that's signed in on this server.

aboleth runs in a container and Claude Code doesn't, so this waits outside for it, on a socket in the
`link` folder that both can reach. There's no port, so nothing else on the network can use it. Claude gets
text and gives text back, with no tools. Nothing is written down here. Python standard library only.
"""

import argparse
import json
import os
import socketserver
import sys
from pathlib import Path

from summarise import MADE_UP, Declined, Limit, Trouble, ask_claude

PATIENCE = 120  # seconds for one answer, while someone waits
MOST = 1_000_000  # bytes in one question


class Request(socketserver.StreamRequestHandler):
    timeout = 10  # for the question to arrive

    def handle(self):
        try:
            sent = self.rfile.read(MOST + 1)
            if not sent:
                return  # only checking that this is here
            if len(sent) > MOST:
                raise Trouble("that's too long")
            asked = json.loads(sent)
            answer, model, used = self.server.ask(asked["instructions"], asked["material"], asked["shape"],
                                               self.server.model, PATIENCE)
            reply = {"answer": answer, "model": model, "used": used}
        except Declined:
            reply = {"problem": "declined"}
        except Limit as error:
            reply = {"problem": "limit", "said": str(error)}
        except Trouble as error:
            reply = {"problem": "trouble", "said": str(error)}
        except (ValueError, KeyError, TypeError, TimeoutError):
            reply = {"problem": "trouble", "said": "the question was garbled"}
        if "problem" in reply:
            print(f"no answer: {reply['problem']} {reply.get('said', '')}".rstrip(), flush=True)
        try:
            self.wfile.write(json.dumps(reply).encode())
        except OSError:
            pass  # they stopped waiting


class Door(socketserver.UnixStreamServer):  # one at a time, and the rest queue
    request_queue_size = 64

    def __init__(self, path, ask=ask_claude, model="sonnet"):
        self.ask, self.model = ask, model
        path.parent.mkdir(exist_ok=True)
        path.unlink(missing_ok=True)  # left over from last time
        old = os.umask(0o177)  # only this user, which the container runs as too
        try:
            super().__init__(str(path), Request)
        finally:
            os.umask(old)


def main():
    parser = argparse.ArgumentParser(description="Let aboleth's Ask tab use Claude.")
    parser.add_argument("--socket", type=Path, default=Path(__file__).resolve().parent / "link" / "claude.sock")
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--check", action="store_true", help="try it on a made-up day, sending nothing from the diary")
    wanted = parser.parse_args()
    if wanted.check:
        from ask import instructions_for, shape_for
        try:
            answer, *_ = ask_claude(instructions_for(), f"2026-01-03\n{MADE_UP}\nThe question: when did I lose my umbrella?\n\nAnswer now.",
                                   shape_for(last=True), wanted.model, PATIENCE)
        except (Declined, Limit, Trouble) as error:
            sys.exit(f"It isn't working: {type(error).__name__}: {error}")
        print(answer.get("answer") or "It isn't working: Claude gave no answer.")
        return
    with Door(wanted.socket, model=wanted.model) as door:
        print(f"waiting for questions at {wanted.socket}", flush=True)
        try:
            door.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
