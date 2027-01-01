import json
import socketserver
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))
from collect import Collector  # noqa: E402
from server import make_handler  # noqa: E402
from store import Diary  # noqa: E402

CODE = ["101", "010", "101"]


class LinkTest(unittest.TestCase):
    """Everything here is made up, and nothing is asked of WhatsApp or Discord."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        env = mock.patch.dict("os.environ", {"ABOLETH_DOOR": temp.name})
        env.start()
        self.addCleanup(env.stop)
        sleep = mock.patch("server.time.sleep")
        self.slept = sleep.start()
        self.addCleanup(sleep.stop)
        self.collector = Collector(Diary(self.folder / "diary"), {"ABOLETH_CHATS": str(self.folder / "chats"), "ABOLETH_KEYS": str(self.folder / "keys")})
        self.words, self.now = [], {"state": "unlinked", "problem": "", "code": None, "messages": 0}

    def serve(self, password="pass", collector=True):
        handler = make_handler(Diary(self.folder / "diary"), password, self.collector if collector else None)
        return self.run_server(ThreadingHTTPServer(("127.0.0.1", 0), handler))

    def run_server(self, server):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def reader(self):
        test = self

        class Reader(socketserver.StreamRequestHandler):
            def handle(self):
                test.words.append(self.rfile.readline().decode().strip())
                if test.words[-1] == "link":
                    test.now = {**test.now, "state": "code", "code": CODE}
                self.wfile.write(json.dumps(test.now).encode())

        self.run_server(socketserver.ThreadingUnixStreamServer(str(self.folder / "whatsapp.sock"), Reader))

    def ask(self, server, path, body=None, cookie=""):
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}{path}", body and json.dumps(body).encode(),
                                         {"X-Aboleth": "1", "Cookie": cookie})
        try:
            with urllib.request.urlopen(request) as reply:
                self.cookie = (reply.headers["Set-Cookie"] or "").split(";")[0]
                return reply.status, json.load(reply)
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.load(error)

    def signed_in(self, server):
        self.ask(server, "/api/login", {"password": "pass"})
        cookie = self.cookie
        return lambda path, body=None: self.ask(server, path, body, cookie)

    def test_whatsapp(self):
        server = self.serve()
        ask = self.signed_in(server)
        self.assertEqual(ask("/api/settings")[1]["linking"]["whatsapp"]["state"], "off")
        self.reader()
        self.assertEqual(ask("/api/settings")[1]["linking"], {"whatsapp": {"state": "unlinked", "problem": ""}, "discord": {"on": False, "here": False}})
        self.assertEqual(self.ask(server, "/api/link", {"op": "whatsapp", "password": "pass"})[0], 401)  # not signed in
        self.assertEqual(ask("/api/link", {"op": "whatsapp", "password": "guess"}), (403, {"error": "Wrong password."}))
        self.slept.assert_called_once_with(1)
        self.assertEqual(ask("/api/link", {"op": "whatsapp"})[0], 400)
        for ticket in ("", "guess"):
            self.assertEqual(ask("/api/link", {"op": "look", "ticket": ticket})[0], 403)
        self.assertNotIn("link", self.words)
        status, found = ask("/api/link", {"op": "whatsapp", "password": "pass"})
        self.assertEqual((status, found["code"]), (200, CODE))
        # Only whoever typed the password gets the code.
        self.assertNotIn("101", json.dumps(ask("/api/settings")[1]))
        self.assertEqual(ask("/api/link", {"op": "look", "ticket": "guess"})[0], 403)
        self.assertEqual(ask("/api/link", {"op": "look", "ticket": found["ticket"]})[1]["code"], CODE)
        ask("/api/link", {"op": "stop", "ticket": found["ticket"]})
        self.assertEqual(self.words[-1], "stop")
        with mock.patch("server.time.monotonic", lambda: 1e12):
            self.assertEqual(ask("/api/link", {"op": "look", "ticket": found["ticket"]})[0], 403)

    def test_discord(self):
        ask = self.signed_in(self.serve())
        token = "made-up.token-from-the-page"
        with mock.patch.object(self.collector, "link_discord", return_value="") as link:
            self.assertEqual(ask("/api/link", {"op": "discord", "password": "no", "token": token})[0], 403)
            link.assert_not_called()
            self.assertEqual(ask("/api/link", {"op": "discord", "password": "pass", "token": token})[0], 200)
            link.assert_called_once_with(token)
        self.collector.discord_token.save(token)
        for path in ("/api/settings", "/api/offline?tz=Europe/London"):
            self.assertNotIn(token, json.dumps(ask(path)[1]))
        self.assertTrue(ask("/api/settings")[1]["linking"]["discord"]["here"])
        self.assertFalse(ask("/api/link", {"op": "forget discord"})[1]["linking"]["discord"]["here"])

    def test_not_without_a_password(self):
        self.reader()
        for server in (self.serve(""), self.serve("", False)):
            self.assertIsNone(self.ask(server, "/api/settings")[1]["linking"])
            for body in ({"op": "whatsapp", "password": ""}, {"op": "forget discord"}, {"op": "discord", "password": "", "token": "x" * 30}):
                self.assertEqual(self.ask(server, "/api/link", body)[0], 404)
        self.assertEqual(self.words, [])


if __name__ == "__main__":
    unittest.main()
