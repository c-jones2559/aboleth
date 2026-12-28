import json
import os
import sys
import tempfile
import threading
import unittest
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent.parent))
from reminder import NUDGE, Reminder  # noqa: E402
from settings import Settings, web_address  # noqa: E402
from store import Diary  # noqa: E402

LONDON = ZoneInfo("Europe/London")


def at(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=LONDON).timestamp()


class Ntfy(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.server.got.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        status, body = self.server.answer
        self.send_response(status)
        if status == 301:
            self.send_header("Location", "/elsewhere")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # what a followed redirect would find
        self.server.got.append((self.path, None))
        self.send_response(200)
        self.end_headers()


class ReminderTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        quiet = mock.patch("builtins.print")
        quiet.start()
        self.addCleanup(quiet.stop)
        direct = mock.patch.dict(os.environ, {"no_proxy": "127.0.0.1"})
        direct.start()
        self.addCleanup(direct.stop)
        self.ntfy = ThreadingHTTPServer(("127.0.0.1", 0), Ntfy)
        self.ntfy.got, self.ntfy.answer = [], (200, b'{"event": "message"}')
        threading.Thread(target=self.ntfy.serve_forever, daemon=True).start()
        self.addCleanup(self.ntfy.server_close)
        self.addCleanup(self.ntfy.shutdown)
        self.diary = Diary(Path(temp.name))
        self.settings = Settings(self.diary)
        self.reminder = Reminder(self.diary, "Europe/London")
        self.change(on=True, address=f"http://127.0.0.1:{self.ntfy.server_port}", page="https://diary.example.com")
        self.reminder.look(at("2026-01-15 12:00"))

    def change(self, **changes):
        return self.settings.change({"reminder": changes})["reminder"]

    def write(self, day, text="---\nrating: 6\n---\n"):
        folder = self.diary.folder(date.fromisoformat(day))
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "entry.md").write_text(text)

    def went(self, *times):
        return [self.reminder.look(at(time)) for time in times]

    def test_once_a_day_at_the_time(self):
        self.assertEqual(self.went("2026-01-15 20:59", "2026-01-15 21:00", "2026-01-15 21:01", "2026-01-16 20:59", "2026-01-16 21:00"),
                         [False, True, False, False, True])
        topic = self.settings.read()["reminder"]["topic"]
        self.assertEqual(self.ntfy.got[0], ("/", {"topic": topic, "title": "aboleth", "message": NUDGE, "click": "https://diary.example.com"}))

    def test_not_twice_after_a_restart(self):
        self.went("2026-01-15 21:00")
        self.reminder = Reminder(self.diary, "Europe/London")
        self.assertEqual(self.went("2026-01-15 21:01"), [False])

    def test_not_when_something_is_written(self):
        self.write("2026-01-15")
        self.write("2026-01-16", "---\nday: 2026-01-16\n---\n\n")  # nothing in it
        self.assertEqual(self.went("2026-01-15 21:00", "2026-01-16 21:00"), [False, True])

    def test_off(self):
        self.change(on=False)
        self.assertEqual(self.went("2026-01-15 21:00"), [False])
        self.change(on=True)  # after it would have gone, so not until tomorrow
        self.assertEqual(self.went("2026-01-15 21:30", "2026-01-16 21:00"), [False, True])

    def test_picking_another_time(self):
        self.went("2026-01-15 21:00")
        self.change(time="20:00")
        self.assertEqual(self.went("2026-01-15 21:05"), [False])
        self.change(time="22:00")
        self.assertEqual(self.went("2026-01-15 21:06", "2026-01-15 22:00"), [False, True])

    def test_after_midnight_is_for_the_day_before(self):
        self.change(time="00:30")
        self.went("2026-01-15 12:00")
        self.write("2026-01-15")
        self.assertEqual(self.went("2026-01-16 00:30", "2026-01-17 00:30"), [False, True])
        self.diary.set_slept(datetime(2026, 1, 18, 0, 10, tzinfo=LONDON), True)
        self.assertEqual(self.went("2026-01-18 00:30"), [False])

    def test_late(self):
        self.assertEqual(self.went("2026-01-15 23:01"), [False])
        self.assertEqual(self.went("2026-01-16 22:59"), [True])
        self.change(time="23:30")
        self.went("2026-01-17 12:00")
        self.assertEqual(self.went("2026-01-18 00:45"), [True])  # still the 17th

    def test_tries_again_when_it_fails(self):
        self.ntfy.answer = 500, b""
        self.assertEqual(self.went("2026-01-15 21:00", "2026-01-15 21:01"), [False, False])
        self.assertEqual((len(self.ntfy.got), self.reminder.problem), (1, "ntfy answered with error 500"))
        self.ntfy.answer = 200, b'{"event": "message"}'
        self.assertEqual(self.went("2026-01-15 21:05"), [True])
        self.assertEqual(self.reminder.problem, "")

    def test_only_ntfy_counts_as_sent(self):
        self.assertEqual(self.reminder.test(), "")
        self.ntfy.answer = 200, b"<html>"
        self.assertIn("wasn't ntfy", self.reminder.test())
        self.ntfy.answer = 301, b""
        self.assertIn("another one", self.reminder.test())
        self.assertNotIn(None, [body for _, body in self.ntfy.got])

    def test_topic_is_made_once(self):
        topic = self.settings.read()["reminder"]["topic"]
        self.assertRegex(topic, r"^aboleth-[0-9a-f]{16}$")
        self.assertEqual(self.change(on=False)["topic"], topic)
        self.assertEqual(self.change(on=True)["topic"], topic)

    def test_choosing_a_topic(self):
        self.assertEqual(self.change(topic=" my_diary-1 ")["topic"], "my_diary-1")
        self.assertRegex(self.change(topic="")["topic"], r"^aboleth-")
        for wrong in ("my diary", "a/b", "x" * 65, "caf\u00e9", None):
            with self.assertRaises(ValueError):
                self.change(topic=wrong)

    def test_topic_is_there_before_its_switched_on(self):
        self.settings.path.unlink()
        self.settings.make_topic()
        found = self.settings.read()["reminder"]
        self.assertEqual((found["on"], len(found["topic"])), (False, 24))
        self.settings.make_topic()
        self.assertEqual(self.settings.read()["reminder"], found)
        self.settings.path.write_text("{broken")
        self.settings.make_topic()
        self.assertEqual(self.settings.path.read_text(), "{broken")

    def test_addresses(self):
        for typed, meant in (("ntfy.example.com", "https://ntfy.example.com"), (" http://10.0.0.2:8080/ ", "http://10.0.0.2:8080"), ("", ""),
                             ("https://NTFY.example.com", "https://NTFY.example.com")):
            self.assertEqual(web_address(typed), meant)
        for wrong in ("https://ntfy.example.com/topic", "ftp://a.example", "file:///etc/passwd", "a b", "https://me:pw@a.example",
                      "https://a.example:port", "https://a.example?x", None, 5):
            with self.assertRaises(ValueError):
                web_address(wrong)
        for wrong in ({"time": "24:00"}, {"time": "9:00"}, {"topic": "a/b"}, {"on": 1}):
            with self.assertRaises(ValueError):
                self.change(**wrong)
