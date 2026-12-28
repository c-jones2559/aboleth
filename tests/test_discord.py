import json
import sys
import tempfile
import threading
import unittest
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent.parent))
import discord_history  # noqa: E402
from collect import Collector  # noqa: E402
from discord_history import Discord, Later, Stopped, Trouble, id_at, sent  # noqa: E402
from stats import Stats  # noqa: E402
from store import Diary  # noqa: E402
from summarise import collected  # noqa: E402

LONDON = ZoneInfo("Europe/London")
TOKEN = "made-up.token"
SECRET = "nobody should ever save this"
ME, ROBIN, ALEX = "1", "2", "3"


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=LONDON).timestamp()


def message(when, author=ME, channel="10", kind=0, extra=0, **more):
    return {"id": str(id_at(at(when)) + extra), "type": kind, "channel_id": channel, "content": SECRET,
            "author": {"id": author}, **more}


class DiscordTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "diary"
        self.now = at("2026-07-20T12:00")
        for name in ("collect.time.time", "discord_history.time.time"):
            clock = mock.patch(name, lambda: self.now)
            clock.start()
            self.addCleanup(clock.stop)
        self.chats = [{"id": "10", "type": 1, "recipients": [{"id": ROBIN, "username": "robin7", "global_name": "Robin"}]}]
        self.servers = [{"id": "50", "name": "Book Club"}]
        self.messages = {"10": [], "50": []}  # everything there is, by chat or server
        self.instead = []  # (status, headers, body) to answer with first
        self.asked = []
        self.waits = []
        test = self

        class Fake(BaseHTTPRequestHandler):
            def do_GET(self):
                address = urllib.parse.urlsplit(self.path)
                query = dict(urllib.parse.parse_qsl(address.query))
                test.asked.append(address.path)
                test.assertEqual((self.headers["Authorization"], self.headers["User-Agent"]), (TOKEN, "aboleth"))
                status, headers, body = test.instead.pop(0) if test.instead else (200, {}, test.answer(address.path, query))
                body = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                for name, value in {"Content-Length": str(len(body)), **headers}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        api = mock.patch("discord_history.API", f"http://127.0.0.1:{server.server_port}")
        api.start()
        self.addCleanup(api.stop)
        self.collector = self.make()

    def make(self):
        collector = Collector(Diary(self.root), {"DISCORD_TOKEN": TOKEN, "ABOLETH_TZ": "Europe/London"})
        collector.discord.stop = mock.Mock(wait=self.waits.append, is_set=lambda: False)
        return collector

    def answer(self, path, query):
        if path == "/users/@me":
            return {"id": ME}
        if path == "/users/@me/channels":
            return [{**c, "last_message_id": max((m["id"] for m in self.messages[c["id"]]), key=int, default=None)}
                    for c in self.chats]
        if path == "/users/@me/guilds":
            return self.servers
        if path == "/guilds/50/channels":
            return [{"id": "51", "name": "general"}]
        place, after = path.split("/")[2], int(query.get("after", query.get("min_id", 0)))
        newer = sorted((m for m in self.messages[place] if int(m["id"]) > after), key=lambda m: int(m["id"]))
        if path.endswith("/search"):
            self.assertEqual((query["author_id"], query["sort_order"]), (ME, "asc"))
            newer = [m for m in newer if m["author"]["id"] == ME]
            return {"total_results": len(newer), "messages": [[m] for m in newer[:25]],
                    "threads": [{"id": "52", "name": "July pick"}]}
        return newer[:int(query["limit"])][::-1]

    def file(self, day):
        path = self.root / f"2026/07/{day}/discord.md"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def test_messages_and_calls(self):
        self.messages["10"] = [
            message("2026-07-15T20:00"), message("2026-07-15T20:01", ROBIN), message("2026-07-15T21:30", kind=19),
            message("2026-07-16T03:00"),  # before dawn, so still the 15th
            message("2026-07-16T19:00", ROBIN, kind=3, call={"participants": [ROBIN, ME], "ended_timestamp": "2026-07-16T19:20:00+00:00"}),
            message("2026-07-16T21:00", kind=3, call={"participants": [ME], "ended_timestamp": "2026-07-16T20:01:00+00:00"}),
            message("2026-07-16T21:05", kind=6),
        ]
        self.messages["50"] = [message("2026-07-16T12:00", channel="51"), message("2026-07-16T12:01", ALEX, "51"),
                               message("2026-07-16T12:02", channel="52"), message("2026-07-16T12:03", channel="99"),
                               message("2026-07-16T12:04", channel="51", kind=7)]
        self.assertEqual(self.collector.discord.visit(), "working, 1 chats and 1 servers")
        self.collector.run()
        self.assertEqual(self.file(15), "---\nday: 2026-07-15\nsource: Discord\nmessages: 3\n---\n\n"
                                        "- 20:00 to 03:00 Robin: 3 messages\n")
        self.assertEqual(self.file(16), "---\nday: 2026-07-16\nsource: Discord\nmessages: 3\nin_calls: 1h 20m\n---\n\n"
                                        "- 12:00 general in Book Club: 1 message\n- 12:02 July pick in Book Club: 1 message\n"
                                        "- 12:03 Book Club: 1 message\n- 19:00 Call with Robin (1h 20m)\n")
        stats = Stats(Diary(self.root))
        found = stats.overview("month", datetime(2026, 7, 1).date(), datetime(2026, 7, 20).date())["discord"]
        self.assertEqual((found["total"], found["top"][0]), (6, ["Robin", 3]))
        self.assertNotIn("Robin", collected(stats.diary, stats, datetime(2026, 7, 16).date()))
        for path in self.root.rglob("*"):
            if path.is_file():
                saved = path.read_bytes()
                self.assertNotIn(SECRET.encode(), saved)
                self.assertNotIn(TOKEN.encode(), saved)
        self.assertIn("6 messages so far", self.collector.check()["Discord"])

    def test_only_new_things_are_read(self):
        self.messages["10"] = [message("2026-07-15T20:00", extra=n) for n in range(250)]
        self.messages["50"] = [message("2026-07-15T20:00", channel="51", extra=1000 + n) for n in range(60)]
        self.collector.discord.visit()
        self.assertEqual((self.asked.count("/channels/10/messages"), self.asked.count("/guilds/50/messages/search")), (3, 3))
        self.assertGreaterEqual(self.waits.count(discord_history.PACE), len(self.asked))
        self.collector.run()
        self.assertIn("messages: 310", self.file(15))
        self.asked.clear()
        self.messages["50"].append(message("2026-07-15T19:59", channel="51"))  # its search was behind
        self.collector.discord.visit()
        self.assertNotIn("/channels/10/messages", self.asked)
        self.collector.run()
        self.assertIn("messages: 311", self.file(15))

    def test_a_call_that_is_still_going(self):
        call = message("2026-07-20T11:00", ROBIN, kind=3, call={"participants": [ROBIN, ME], "ended_timestamp": None})
        self.messages["10"] = [call, message("2026-07-20T11:30")]
        self.collector.discord.visit()
        self.collector.run()
        self.assertNotIn("Call", self.file(20))
        call["call"]["ended_timestamp"] = "2026-07-20T11:45:00+00:00"
        self.collector.discord.visit()
        self.collector.run()
        self.assertIn("- 11:00 Call with Robin (1h 45m)", self.file(20))
        self.assertIn("messages: 1\n", self.file(20))

    def test_carries_on_after_stopping_halfway(self):
        self.messages["10"] = [message("2026-07-15T20:00", extra=n) for n in range(150)]
        real, calls = self.collector.discord.get, []

        def get(path, **params):
            calls.append(path)
            if calls.count("/channels/10/messages") == 2:
                raise Trouble("down")
            return real(path, **params)

        with mock.patch.object(self.collector.discord, "get", get), self.assertRaises(Trouble):
            self.collector.discord.visit()
        self.assertTrue(self.collector.discord.due(self.now))
        self.asked.clear()
        self.collector.discord.visit()
        self.assertEqual(self.asked.count("/channels/10/messages"), 1)
        self.collector.run()
        self.assertIn("messages: 150", self.file(15))

    def test_waits_when_told_to(self):
        self.instead = [(429, {}, {"retry_after": 7.5}), (200, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset-After": "3"}, {"id": ME})]
        self.collector.discord.visit()
        self.assertIn(8.5, self.waits)
        self.assertIn(3.0, self.waits)
        self.instead = [(429, {"Retry-After": "7200"}, b"slow down")]
        with self.assertRaises(Later) as caught:
            self.collector.discord.visit()
        self.assertEqual(caught.exception.wait, 7201)
        self.instead = [(429, {}, {"retry_after": 1})] * 5
        with self.assertRaises(Later):
            self.collector.discord.visit()

    def test_stops_when_discord_objects(self):
        for status, body in ((401, {"message": "401: Unauthorized", "code": 0}), (403, {"code": 40002}),
                             (400, {"captcha_key": ["captcha-required"]}), (403, b"<html>blocked</html>")):
            self.instead, self.asked = [(status, {}, body)], []
            self.collector.discord.forever()  # comes back, because it has given up
            self.assertEqual(len(self.asked), 1)
            self.assertTrue(self.collector.discord.status.startswith("not working: "))
        self.collector.said = self.collector.run()
        self.assertIn("blocking", self.collector.connected()["discord"])

    def test_one_closed_server_doesnt_stop_the_rest(self):
        self.servers.insert(0, {"id": "49", "name": "Shut"})
        self.messages["50"] = [message("2026-07-15T20:00", channel="51")]
        real = self.collector.discord._once

        def once(path, params):
            return (403, {}, b'{"code": 50001}') if "/49/" in path else real(path, params)

        with mock.patch.object(self.collector.discord, "_once", once):
            self.assertIn("1 couldn't be read", self.collector.discord.visit())
        self.collector.run()
        self.assertIn("general in Book Club", self.file(15))

    def test_the_token_is_never_shown(self):
        self.collector.discord.token = f"{TOKEN}\nmore"
        with self.assertRaises(Stopped) as caught:
            self.collector.discord.visit()
        self.assertNotIn(TOKEN, str(caught.exception))
        self.collector.discord.token = TOKEN
        self.instead = [(302, {"Location": "http://127.0.0.1:1/elsewhere"}, b"")]
        with self.assertRaisesRegex(Trouble, "error 302"):  # it isn't followed
            self.collector.discord.visit()

    def test_once_a_night(self):
        discord = self.collector.discord
        self.assertTrue(discord.due(self.now))
        discord.visit()
        self.assertFalse(discord.due(at("2026-07-21T03:59")))
        self.assertTrue(discord.due(at("2026-07-21T04:00")))
        self.assertAlmostEqual(sent(id_at(self.now)), self.now, places=2)

    def test_off_without_a_token(self):
        collector = Collector(Diary(self.root), {"DISCORD_TOKEN": ""})
        self.assertIsNone(collector.discord)
        self.assertEqual(collector.connected()["discord"], "off")
        self.assertTrue(collector.check()["Discord"].startswith("off"))
        self.assertNotIn("Discord", collector.run())


if __name__ == "__main__":
    unittest.main()
