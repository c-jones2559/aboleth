import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date, datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent.parent))
from server import make_handler  # noqa: E402
from store import Conflict, Diary, civil_dawn  # noqa: E402

LONDON = ZoneInfo("Europe/London")
DAY = date(2026, 12, 25)
NOW = datetime(2026, 12, 26, 4, 40, tzinfo=LONDON)


def entry(**changes):
    return {"version": "", "rating": "", "song": "", "text": "", "activities": {}, **changes}


class StoreTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.diary = Diary(self.root)
        self.path = self.root / "2026/12/25/entry.md"

    def test_round_trip(self):
        tricky = ["alex", "a, b", 'say "hi"', "it's", "2048", "yes", "c: d", "[x]", "# no", "😀 é"]
        saved = self.diary.save(DAY, entry(rating="7", song="night song <3", text="one\n\n---\ntwo: x",
                                           activities={"people": tricky}), NOW)
        self.assertEqual(saved["activities"], {"people": tricky})
        self.assertEqual((saved["rating"], saved["song"], saved["text"]),
                         ("7", "night song <3", "one\n\n---\ntwo: x"))
        self.assertEqual(saved["written"], "2026-12-26 04:40")

    def test_hand_edits_survive(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("---\nweather: wet\nplaces:\n  - hill\npeople:\n  - alex\n  - \"m, n\"\n"
                             "rating: 7.5\n---\nhello\n")
        loaded = self.diary.read(DAY)
        self.assertEqual(loaded["activities"], {"people": ["alex", "m, n"]})
        self.diary.save(DAY, {**loaded, "text": "bye"}, NOW)
        text = self.path.read_text()
        self.assertIn("weather: wet\nplaces:\n  - hill\n", text)
        self.assertIn("rating: 7.5\n", text)
        self.assertTrue(text.endswith("---\n\nbye\n"))

    def test_file_without_front_matter(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("just words\n")
        self.assertEqual(self.diary.read(DAY)["text"], "just words")

    def test_stale_save_is_refused(self):
        first = self.diary.save(DAY, entry(text="one"), NOW)
        self.diary.save(DAY, {**first, "text": "two"}, NOW)
        with self.assertRaises(Conflict):
            self.diary.save(DAY, {**first, "text": "three"}, NOW)
        self.assertEqual(self.diary.read(DAY)["text"], "two")

    def test_blank_day_makes_no_file(self):
        self.diary.save(DAY, entry(activities={"people": []}), NOW)
        self.assertFalse(self.path.exists())

    def test_day_rule(self):
        def day(hour, minute=0):
            return self.diary.now(datetime(2026, 12, 26, hour, minute, tzinfo=LONDON))["day"]
        self.assertEqual(day(4, 40), "2026-12-25")
        self.assertEqual(day(6), "2026-12-26")
        self.assertEqual(day(23, 59), "2026-12-26")
        self.diary.set_slept(NOW, True)
        self.assertEqual(day(4, 40), "2026-12-26")
        self.diary.set_slept(NOW, False)
        self.assertEqual(day(4, 40), "2026-12-25")

    def test_dawn(self):
        # Civil dawn in London is about 07:26 on 26 Dec, 03:55 BST on 21 June.
        winter = civil_dawn(date(2026, 12, 26), 51.5, -0.12).astimezone(LONDON)
        summer = civil_dawn(date(2026, 6, 21), 51.5, -0.12).astimezone(LONDON)
        self.assertLess(abs(winter.hour * 60 + winter.minute - (7 * 60 + 26)), 5)
        self.assertLess(abs(summer.hour * 60 + summer.minute - (3 * 60 + 55)), 5)
        self.assertIsNone(civil_dawn(date(2026, 6, 21), 70, 20))

    def test_activities(self):
        self.diary.edit_activities("add", "People", "🧑‍🎤 sam")
        self.diary.edit_activities("add", "People", "SAM")
        self.diary.edit_activities("add_group", "Places I went")
        groups = {g["key"]: g["items"] for g in self.diary.groups()}
        self.assertEqual(groups["people"], [{"icon": "🧑‍🎤", "name": "sam"}])
        self.assertEqual(groups["places_i_went"], [])
        self.diary.edit_activities("remove", "People", "sam")
        self.diary.edit_activities("remove_group", "People")
        self.assertNotIn("people", [g["key"] for g in self.diary.groups()])
        self.assertIn("An emoji at the start", self.diary.activities_path.read_text())
        for bad in ("Song", "!!"):
            with self.assertRaises(ValueError):
                self.diary.edit_activities("add_group", bad)


class ServerTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(Diary(temp.name), "secret"))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_port}"

    def call(self, path, body=None, **headers):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data, headers)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(request) as response:
                return response.status, response.headers, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.headers, error.read()

    def test_password_and_paths(self):
        write = {"X-Aboleth": "1"}
        self.assertEqual(self.call("/api/entry?day=2026-12-25")[0], 401)
        self.assertEqual(self.call("/api/entry", entry(day="2026-12-25"), **write)[0], 401)
        self.assertEqual(self.call("/api/login", {"password": "nope"}, **write)[0], 401)
        self.assertEqual(self.call("/api/login", {"password": "secret"})[0], 403)
        status, headers, _ = self.call("/api/login", {"password": "secret"}, **write)
        self.assertEqual(status, 200)
        cookie = {"Cookie": headers["Set-Cookie"].split(";")[0]}
        self.assertEqual(self.call("/api/entry?day=2026-12-25", **cookie)[0], 200)
        self.assertEqual(self.call("/api/entry?day=../../etc", **cookie)[0], 400)
        self.assertEqual(self.call("/../server.py", **cookie)[0], 404)
        self.assertEqual(self.call("/api/entry", entry(day="2026-12-25", text="hi"), **write, **cookie)[0], 200)
        self.assertEqual(self.call("/api/entry", entry(day="2026-12-25", text="x"), **write, **cookie)[0], 409)


if __name__ == "__main__":
    unittest.main()
