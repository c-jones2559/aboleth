import json
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent.parent))
import collect  # noqa: E402
from collect import Collector, NotReady  # noqa: E402
from server import day_facts, make_handler  # noqa: E402
from store import Diary  # noqa: E402

LONDON = ZoneInfo("Europe/London")
KEY = "k" * 32


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=LONDON).timestamp()


class CollectTest(unittest.TestCase):
    now = at("2026-07-16T12:00")  # summer, so London isn't on UTC

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "diary"
        self.sources = Path(temp.name) / "sources"
        self.sources.mkdir()
        self.diary = Diary(self.root)  # no location: dawn is 06:00
        clock = mock.patch("collect.time.time", lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.collector = self.make()

    def make(self, **env):
        return Collector(self.diary, {"ABOLETH_TZ": "Europe/London", "ABOLETH_PHONE_KEY": KEY,
                                      "ABOLETH_SOURCES": str(self.sources), **env})

    def file(self, day, name):
        path = self.root / f"2026/07/{day:02}/{name}.md"
        return path.read_text() if path.exists() else None

    def navidrome(self, *plays, users=("sam",)):
        folder = self.sources / "navidrome"
        folder.mkdir(exist_ok=True)
        db = sqlite3.connect(folder / "navidrome.db")
        self.addCleanup(db.close)
        db.executescript("""
            PRAGMA journal_mode = WAL;
            CREATE TABLE user (id TEXT, user_name TEXT);
            CREATE TABLE media_file (id TEXT, title TEXT, artist TEXT);
            CREATE TABLE scrobbles (id INTEGER PRIMARY KEY, media_file_id TEXT, user_id TEXT,
                                    submission_time INTEGER);
            INSERT INTO media_file VALUES ('a', 'Song A', 'Artist'), ('b', 'Song B', 'Artist');
        """)
        db.executemany("INSERT INTO user VALUES (?, ?)", [(u, u) for u in users])
        for user, song, when in plays:
            db.execute("INSERT INTO scrobbles (media_file_id, user_id, submission_time) "
                       "VALUES (?, ?, ?)", (song, user, int(at(when))))
        db.commit()
        return db

    def jellyfin(self, *rows):
        folder = self.sources / "jellyfin"
        folder.mkdir()
        with sqlite3.connect(folder / "playback_reporting.db") as db:
            db.execute("CREATE TABLE PlaybackActivity (DateCreated DATETIME, UserId TEXT, ItemId TEXT, "
                       "ItemType TEXT, ItemName TEXT, PlaybackMethod TEXT, ClientName TEXT, "
                       "DeviceName TEXT, PlayDuration INT)")
            db.executemany("INSERT INTO PlaybackActivity VALUES (?, ?, '', ?, ?, '', '', '', ?)", rows)
        db.close()
        with sqlite3.connect(folder / "jellyfin.db") as db:
            db.execute("CREATE TABLE Users (Id TEXT, Username TEXT)")
            db.execute("INSERT INTO Users VALUES ('AB-CD', 'sam'), ('EF-01', 'alex')")
        db.close()

    def test_day_rule_for_music(self):
        self.navidrome(("sam", "a", "2026-07-15T23:30"), ("sam", "a", "2026-07-16T03:00"),
                       ("sam", "b", "2026-07-16T07:00"))
        self.collector.run()
        self.assertIn("plays: 2\ntop_song: Song A by Artist\n", self.file(15, "music"))
        self.assertIn("- 03:00 Song A by Artist\n", self.file(15, "music"))
        self.assertIn("- 07:00 Song B by Artist\n", self.file(16, "music"))

        # The watch says sleep began at 01:00, so 03:00 was the next day after all.
        self.collector.receive(b"sleep | 2026-07-16T00:00:00Z | 2026-07-16T01:45:00Z | Core\n"
                               b"sleep | 2026-07-16T02:30:00Z | 2026-07-16T06:00:00Z | Deep")
        self.assertIn("started: 2026-07-16 01:00", self.file(16, "day"))
        self.collector.run()
        self.assertNotIn("03:00", self.file(15, "music"))
        self.assertIn("- 03:00 Song A", self.file(16, "music"))
        self.assertIn("slept: 5h 15m", self.file(16, "sleep"))
        self.assertIn("- 01:00 to 07:00, 5h 15m (deep 3h 30m, core 1h 45m)", self.file(16, "sleep"))

    def test_file_goes_when_its_contents_move(self):
        self.navidrome(("sam", "a", "2026-07-16T03:00"))
        self.collector.run()
        self.assertTrue(self.file(15, "music"))
        self.collector.receive(b"sleep | 2026-07-15T23:00:00Z | 2026-07-16T06:00:00Z | Asleep")
        self.collector.run()
        self.assertIsNone(self.file(15, "music"))
        self.assertTrue(self.file(16, "music"))

    def test_changing_the_day_by_hand_sticks(self):
        night = b"sleep | 2026-07-16T00:00:00Z | 2026-07-16T06:00:00Z | Asleep"
        self.collector.receive(night)
        path = self.root / "2026/07/16/day.md"
        path.write_text("---\nstarted: 2026-07-16 04:00\n---\n")
        self.collector.receive(night)
        self.assertIn("04:00", path.read_text())

    def test_naps_dont_start_a_day(self):
        self.collector.receive(b"sleep | 2026-07-15T14:00:00Z | 2026-07-15T16:00:00Z | Asleep\n"
                               b"sleep | 2026-07-15T19:00:00Z | 2026-07-15T19:40:00Z | Asleep\n"
                               b"sleep | 2026-07-16T06:00:00Z | 2026-07-16T09:00:00Z | Asleep")
        self.collector.run()
        self.assertIsNone(self.file(16, "day"))  # stayed up past dawn
        self.assertIn("- 07:00 to 10:00", self.file(16, "sleep"))
        self.assertIn("- 15:00 to 17:00", self.file(15, "sleep"))

    def test_hand_edited_files_are_left_alone(self):
        db = self.navidrome(("sam", "a", "2026-07-16T09:00"))
        self.collector.run()
        path = self.root / "2026/07/16/music.md"
        path.write_text(path.read_text() + "\nmy note\n")
        db.execute("INSERT INTO scrobbles (media_file_id, user_id, submission_time) VALUES ('b', 'sam', ?)",
                   (at("2026-07-16T10:00"),))
        db.commit()
        self.collector.run()
        self.assertIn("my note", path.read_text())
        self.assertNotIn("Song B", path.read_text())

    def test_two_navidrome_users(self):
        self.navidrome(("sam", "a", "2026-07-16T09:00"), ("alex", "b", "2026-07-16T09:00"),
                       users=("sam", "alex"))
        self.assertIn("set NAVIDROME_USER to one of:", self.collector.run()["Navidrome"])
        self.assertIsNone(self.file(16, "music"))
        self.assertEqual(self.make(NAVIDROME_USER="Sam").run()["Navidrome"], "working")
        self.assertNotIn("Song B", self.file(16, "music"))

    def test_navidrome_that_is_shut_down(self):
        db = self.navidrome(("sam", "a", "2026-07-16T09:00"))
        db.close()
        self.assertFalse((self.sources / "navidrome/navidrome.db-wal").exists())
        self.assertEqual(self.collector.run()["Navidrome"], "working")

    def test_jellyfin(self):
        self.jellyfin(("2026-07-16 08:00:00.1234567", "abcd", "Movie", "A Film", 1800),
                      ("2026-07-16 09:00:00.1234567", "abcd", "Movie", "A Film", 3600),
                      ("2026-07-16 09:30:00", "abcd", "Audio", "A Song", 200),
                      ("2026-07-16 09:30:00", "abcd", "Episode", "Skipped", 5),
                      ("2026-07-16 09:30:00", "ef01", "Movie", "Someone else's", 5000))
        self.assertIn("one of: sam, alex", self.collector.run()["Jellyfin"])
        self.make(JELLYFIN_USER="sam", JELLYFIN_TZ="UTC").run()
        self.assertTrue(self.file(16, "watching").endswith("---\n\n- 09:00 A Film (1h 30m)\n"))

    def test_missing_files_are_explained(self):
        (self.sources / "navidrome").mkdir()
        self.assertEqual(self.collector.run()["Navidrome"],
                         "not working: no navidrome.db in the folder it was given")
        self.assertTrue(self.collector.check()["Jellyfin"].startswith("off"))

    def test_steam_records_changes(self):
        def games(**totals):
            return {a: {"name": f"Game {a}", "playtime_forever": t, "playtime_2weeks": 30}
                    for a, t in totals.items()}

        collector = self.make(STEAM_KEY="x", STEAM_ID="1")
        for minutes, reply in ((0, games(a=100)), (10, games(a=100)), (20, games(a=110)),
                               (30, NotReady("down")), (40, games(a=125, b=500))):
            type(self).now = at("2026-07-16T12:00") + minutes * 60
            with mock.patch("collect.steam_games", side_effect=[reply]):
                collector.run()
        type(self).now = at("2026-07-16T12:00")
        page = self.file(16, "games")
        self.assertIn("played: 55m", page)
        self.assertIn("- Game a (25m, between about 12:10 and 12:40)", page)
        self.assertIn("- Game b (30m,", page)

    def test_github(self):
        def commit(sha, when, message, parents=1, author="sam"):
            return {"sha": sha, "parents": [{}] * parents, "author": author and {"login": author},
                    "commit": {"message": message, "author": {"date": when}}}

        first = commit("1", "2026-07-15T13:00:00Z", "Add a page\n\nDetails")
        replies = {
            "/user": {"login": "sam", "id": 7},
            "/user/repos": [
                {"full_name": "sam/diary", "name": "diary", "pushed_at": "a", "owner": {"login": "sam"},
                 "fork": False},
                {"full_name": "band/site", "name": "site", "pushed_at": "a", "owner": {"login": "band"},
                 "fork": True},
                {"full_name": "sam/empty", "name": "empty", "pushed_at": None, "owner": {"login": "sam"},
                 "fork": False}],
            "/repos/sam/diary/branches": [{"commit": {"sha": "1"}}],
            "/repos/band/site/branches": [{"commit": {"sha": "9"}}],
            "/repos/sam/diary/commits": [first],
            "/repos/band/site/commits": [
                commit("9", "2026-07-16T02:00:00Z", "Fix"),
                commit("8", "2026-07-16T02:00:00Z", "By someone else", author="alex"),
                commit("7", "2026-07-16T02:00:00Z", "By nobody known", author=None)],
        }
        asked = []

        def fetch(url, params, headers=()):
            asked.append(url)
            self.assertEqual(dict(headers)["Authorization"], "Bearer t")
            return replies[url.removeprefix("https://api.github.com")]

        with mock.patch("collect.fetch_json", fetch):
            collector = self.make(GITHUB_TOKEN="t")
            self.assertEqual(collector.run()["GitHub"], "working")
            self.assertTrue(self.file(15, "github").endswith(
                "commits: 2\n---\n\n- 14:00 diary: Add a page\n- 03:00 band/site: Fix\n"))
            asked.clear()
            collector.run()
            self.assertEqual(len(asked), 2)  # nothing was pushed, so nothing more to ask

            # A later push with an old commit, a rebased copy and a merge.
            replies["/user/repos"][0]["pushed_at"] = "b"
            replies["/repos/sam/diary/branches"] = [{"commit": {"sha": "4"}}]
            replies["/repos/sam/diary/commits"] = [
                commit("4", "2026-07-16T10:00:00Z", "Merge", 2),
                commit("3", "2026-07-15T13:00:00Z", "Add a page"),
                commit("2", "2026-07-02T10:00:00Z", "Old work"), first]
            collector.run()
        self.assertIn("commits: 2\n", self.file(15, "github"))
        self.assertIn("- 11:00 diary: Old work", self.file(2, "github"))
        self.assertIsNone(self.file(16, "github"))

    def dawarich(self, entries, months):
        """A stand-in for Dawarich, with made-up places. Returns the server and what it was asked."""
        asked = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                url = urllib.parse.urlsplit(self.path)
                query = dict(urllib.parse.parse_qsl(url.query))
                asked.append((url.path, query.get("start_at", "")[:10]))
                status = 401 if self.headers["Authorization"] != "Bearer d" else \
                    403 if self.headers["Host"] != "localhost" else 200
                body = months
                if url.path == "/api/v1/timeline":
                    start, end = (collect.read_time(query[name]) for name in ("start_at", "end_at"))
                    if end - start > 31 * 86400:
                        status = 400
                    inside = [e for e in entries if collect.read_time(e["started_at"]) <= end
                              and collect.read_time(e["ended_at"]) > start]
                    # The real one lists an entry under every date it touches.
                    body = {"days": [{"date": "x", "entries": inside}, {"date": "y", "entries": inside}]}
                self.send_response(status)
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        real = collect.dawarich
        local = f"http://127.0.0.1:{server.server_port}"

        def through(url, *args, **params):  # "dawarich_app" is only a name inside Docker
            fetch = collect.fetch_json
            with mock.patch("collect.fetch_json", lambda address, *rest: fetch(address.replace(url, local), *rest)):
                return real(url, *args, **params)

        patch = mock.patch("collect.dawarich", through)
        patch.start()
        self.addCleanup(patch.stop)
        return asked

    @staticmethod
    def visit(number, start, end, name="Unknown Location", **more):
        return {"type": "visit", "visit_id": number, "name": name, "status": "suggested", "started_at": start,
                "ended_at": end, "place": {"name": name, "lat": 1.5, "lng": 2.5}, "center": None, **more}

    def test_places(self):
        visit = self.visit
        entries = [
            visit(1, "2026-07-14T18:00:00+01:00", "2026-07-15T09:00:00+01:00", "Home"),
            visit(2, "2026-07-15T10:00:00+01:00", "2026-07-15T11:10:00+01:00", "Some Cafe (upstairs)"),
            visit(3, "2026-07-15T12:00:00+01:00", "2026-07-15T12:30:00+01:00"),
            visit(4, "2026-07-15T13:00:00+01:00", "2026-07-15T13:30:00+01:00", "Wrong", status="declined"),
            visit(5, "2026-07-15T18:00:00+01:00", "2026-07-16T06:02:00+01:00", "Home"),
            {"type": "journey", "track_id": 1, "started_at": "2026-07-15T09:00:00+01:00", "distance_unit": "km",
             "ended_at": "2026-07-15T10:00:00+01:00", "distance": 4.2, "dominant_mode": "walking"},
            {"type": "journey", "track_id": 2, "started_at": "2026-07-15T17:00:00+01:00", "distance_unit": "km",
             "ended_at": "2026-07-15T18:00:00+01:00", "distance": 10.0, "dominant_mode": "driving"},
            {"type": "journey", "track_id": 3, "started_at": "2026-07-15T20:00:00+01:00", "distance_unit": "km",
             "ended_at": "2026-07-15T21:00:00+01:00", "distance": 0.3, "dominant_mode": "stationary"},
            {"type": "something new", "started_at": "2026-07-15T10:00:00Z", "ended_at": "2026-07-15T11:00:00Z"},
        ]
        months = [{"year": 2026, "months": ["Jul"]}]
        asked = self.dawarich(entries, months)
        collector = self.make(DAWARICH_KEY="d")
        self.assertEqual(collector.run()["Dawarich"], "working")
        self.assertEqual(self.file(15, "places"), """---
day: 2026-07-15
source: Dawarich
places: 2
distance_km: 14.2
travel: "driving 10.0 km, walking 4.2 km"
---

- 06:00 to 09:00 Home (3h 00m)
- 10:00 to 11:10 Some Cafe (upstairs) (1h 10m)
- 12:00 to 12:30 Unnamed place (30m)
- 18:00 to 06:00 Home (12h 00m)
""")
        self.assertIn("- 18:00 to 06:00 Home (12h 00m)", self.file(14, "places"))
        self.assertIsNone(self.file(16, "places"))  # two minutes past dawn isn't worth a line
        for path in self.root.rglob("*"):  # coordinates never reach the diary, or our own notes
            if path.is_file():
                self.assertNotIn(b"1.5", path.read_bytes())

        # Years of history imported later, and an old place that gets a name.
        entries.append(visit(6, "2026-02-10T12:00:00+00:00", "2026-02-10T13:00:00+00:00"))
        months.insert(0, {"year": 2025, "months": ["Oct", "Dec"]})
        months.append({"year": 2026, "months": ["Feb"]})
        asked.clear()
        collector.run()
        self.assertEqual([start for path, start in asked if path.endswith("timeline")],
                         ["2026-07-12", "2026-02-01", "2025-12-01", "2025-10-01"])
        old = self.root / "2026/02/10/places.md"
        self.assertIn("Unnamed place", old.read_text())
        entries[-1] = visit(7, "2026-02-10T12:00:00+00:00", "2026-02-10T13:00:00+00:00", "Library")
        asked.clear()
        collector.run()
        self.assertEqual(len(asked), 2)  # the last few days and the list of months, until tomorrow
        with mock.patch("collect.time.time", lambda: self.now + 86400):
            collector.run()
        self.assertIn("Library", old.read_text())
        self.assertNotIn("Unnamed", old.read_text())

        # Dawarich starting again from nothing doesn't empty the diary.
        entries.clear()
        with mock.patch("collect.time.time", lambda: self.now + 2 * 86400):
            collector.run()
        self.assertIn("Library", old.read_text())
        self.assertTrue(self.file(15, "places"))

    def test_places_in_trouble(self):
        entries = [self.visit(1, "2026-07-15T10:00:00Z", "2026-07-15T11:00:00Z", "Library")]
        self.dawarich(entries, [])
        self.assertIn("check DAWARICH_KEY", self.make(DAWARICH_KEY="x").run()["Dawarich"])
        self.assertIn("APPLICATION_HOSTS", self.make(
            DAWARICH_KEY="d", DAWARICH_URL="http://dawarich.example.com").run()["Dawarich"])
        self.assertIn("1 visits in the last week, 1 of them", self.make(DAWARICH_KEY="d").check()["Dawarich"])
        for reply in ({}, [], {"days": [{"entries": [{"type": "visit", "from": "?"}]}]}):
            with mock.patch("collect.dawarich", return_value=reply):
                self.assertIn("changed shape", self.make(DAWARICH_KEY="d").run()["Dawarich"])

    def test_weather(self):
        self.diary.location = (51.5, -0.1)
        day = {"weather_code": 61, "temperature_2m_max": 20.5, "temperature_2m_min": 11,
               "precipitation_sum": 2.5, "sunrise": "2026-07-16T05:02", "sunset": "2026-07-16T21:10"}
        reply = {"daily": {"time": ["2026-07-16"], **{k: [v] for k, v in day.items()}}}
        with mock.patch("collect.fetch_json", return_value=reply):
            self.assertEqual(self.collector.run()["Weather"], "working")
        self.assertIn("weather: light rain\nhigh_c: 20.5\nlow_c: 11\nrain_mm: 2.5\nsunrise: \"05:02\"",
                      self.file(16, "weather"))

    def test_connected(self):
        self.assertEqual(set(self.collector.connected().values()), {"off"})
        (self.sources / "jellyfin").mkdir()
        self.navidrome(("sam", "a", "2026-07-16T10:00"))
        self.collector.receive(b"reminder | 2026-07-16T12:05:00+01:00 | Post the parcel")
        self.collector.said = self.collector.run()
        states = self.collector.connected()
        self.assertEqual([states[n] for n in ("music", "reminders", "sleep", "games")], ["on", "on", "off", "off"])
        self.assertIn("no playback_reporting.db", states["watching"])

    def test_calendar_and_reminders(self):
        result = self.collector.receive(
            "event | 2026-07-15T18:00:00+01:00 | 2026-07-15T19:00:00+01:00 | No | Pub | quiz 🍺\n"
            "event | 2026-07-14T00:00:00+01:00 | 2026-07-15T23:59:59+01:00 | Yes | Holiday\n"
            "event | 2026-07-20T18:00:00+01:00 | 2026-07-20T19:00:00+01:00 | No | Not yet\n"
            "reminder | 2026-07-15T12:05:00+01:00 | Post parcel\n\nnonsense\n".encode())
        self.assertEqual(result, {"saved": 4, "skipped": 1})
        self.collector.run()
        self.assertTrue(self.file(15, "calendar").endswith(
            "events: 2\n---\n\n- all day: Holiday\n- 18:00 to 19:00 Pub | quiz 🍺\n"))
        self.assertTrue(self.file(14, "calendar"))
        self.assertIsNone(self.file(20, "calendar"))
        self.assertIn("- 12:05 Post parcel", self.file(15, "reminders"))
        for bad in (b"nonsense", b"\xff\xfe", b"sleep | 0001-01-01T00:00:00Z | x | Core"):
            with self.assertRaises((ValueError, KeyError)):
                self.collector.receive(bad)

    def test_health_auto_export(self):
        def steps(*points):
            return json.dumps({"data": {"metrics": [{"name": "step_count", "units": "count", "data": [
                {"date": f"2026-07-15 {hour}:00:00 +0100", "qty": n} for hour, n in points]}]}}).encode()

        self.collector.receive(json.dumps({"data": {
            "metrics": [{"name": "sleep_analysis", "units": "hr", "data": [
                {"startDate": "2026-07-15 00:30:00 +0100", "endDate": "2026-07-15 07:30:00 +0100",
                 "value": "Core", "qty": 7}]}, {"name": "unknown", "data": [{}]}],
            "workouts": [{"id": "1", "name": "Outdoor Walk", "start": "2026-07-15 15:00:00 +0100",
                          "end": "2026-07-15 16:10:00 +0100", "distance": {"qty": 5.123, "units": "km"}}],
        }}).encode())
        self.collector.receive(steps(("00", 50), ("10", 4000), ("15", 3000)))
        self.collector.receive(steps(("15", 1000)))  # part of a day mustn't replace all of it
        self.collector.run()
        self.assertIn("started: 2026-07-15 00:30", self.file(15, "day"))
        self.assertIn("steps: 7000\n---\n\n- 15:00 Outdoor Walk (1h 10m, 5.12 km)", self.file(15, "health"))
        self.assertIn("steps: 50\n", self.file(14, "health"))
        self.collector.receive(steps(("00", 9000)))  # the same day as a single total
        self.collector.run()
        self.assertIn("steps: 9000\n", self.file(15, "health"))
        self.assertIsNone(self.file(14, "health"))

    def test_watch_data_from_a_shortcut(self):
        lines = """
            sleep | 2026-07-15T00:30:00+01:00 | 2026-07-15T07:30:00+01:00 | Core | Sam's Apple Watch
            steps | 2026-07-15T10:00:00+01:00 | 2026-07-15T10:10:00+01:00 | 1,000 | Sam\u2019s Apple\u00a0Watch
            steps | 2026-07-15T10:05:00+01:00 | 2026-07-15T10:15:00+01:00 | 900 | Sam's iPhone
            steps | 2026-07-15T12:00:00+01:00 | 2026-07-15T12:10:00+01:00 | 500 count | Sam's iPhone
            steps | 2026-07-15T12:02:00+01:00 | 2026-07-15T12:04:00+01:00 | 80 | Another app
            steps | 2026-07-16T00:20:00+01:00 | 2026-07-16T00:21:00+01:00 | 50 | Sam's Apple Watch
            heart | 2026-07-15T08:00:00+01:00 | 2026-07-15T08:00:00+01:00 | 58 count/min
            workout | 2026-07-15T15:00:00+01:00 | 2026-07-15T16:10:00+01:00 | Hiking | 5.12 km
            workout | 2026-07-15T17:00:00+01:00 | 2026-07-15T17:30:00+01:00 | Yoga
            steps | 2026-07-15T17:00:00+01:00 | 2026-07-15T17:30:00+01:00 | | Sam's iPhone
        """.encode()
        for _ in range(2):  # sending it again changes nothing
            self.assertEqual(self.collector.receive(lines), {"saved": 9, "skipped": 1})
            self.collector.run()
            # 1000 on the watch, half of the 900 that overlap it, 500 on the phone alone, 50 after midnight
            self.assertTrue(self.file(15, "health").endswith(
                "steps: 2000\nresting_heart_rate: 58\n---\n\n- 15:00 Hiking (1h 10m, 5.12 km)\n"
                "- 17:00 Yoga (30m)\n"))
        self.assertIn("core 7h 00m", self.file(15, "sleep"))
        self.assertEqual(self.collector.connected()["health"], "on")

    def test_every_heart_rate_reading(self):
        def at_time(clock, bpm, day="2026-07-15"):
            return f"pulse | {day}T{clock}+01:00 | {day}T{clock}+01:00 | {bpm}"

        lines = "\n".join([
            at_time("09:00:00", "60 count/min"), at_time("09:05:00", 64), at_time("14:01:00", 70),
            *[at_time(f"14:1{n // 60}:{n % 60:02}", 150) for n in range(0, 600, 5)],
            at_time("00:30:00", 55, "2026-07-16"), at_time("10:00:00", 0),
            "steps | 2026-07-15T14:10:00+01:00 | 2026-07-15T14:20:00+01:00 | 1200 | Watch",
            "steps | 2026-07-15T16:00:00+01:00 | 2026-07-15T16:05:00+01:00 | 90 | Watch"]).encode()
        for _ in range(2):
            self.assertEqual(self.collector.receive(lines), {"saved": 126, "skipped": 1})
            self.collector.run()
            self.assertTrue(self.file(15, "heart").endswith(
                "lowest: 55\naverage: 84\nhighest: 150\nreadings: 124\n---\n\n"
                "- 09:00 average 62, from 60 to 64\n- 14:00 average 149, from 70 to 150, 1200 steps\n"
                "- 00:00 average 55, from 55 to 55\n"), self.file(15, "heart"))
        points = [[540, 60, 62, 64, 0], [840, 70, 70, 70, 0], [850, 150, 150, 150, 1200],
                  [960, None, None, None, 90], [1470, 55, 55, 55, 0]]
        self.assertEqual(self.collector.heart_graph(date(2026, 7, 15)), points)
        facts = {file["name"]: file for file in day_facts(self.diary, date(2026, 7, 15), self.collector)}
        self.assertEqual(facts["heart"]["points"], points)
        self.assertNotIn("points", facts["health"])
        self.assertEqual(self.collector.connected()["heart"], "on")

    def test_heart_rate_from_apps(self):
        self.collector.receive(json.dumps({"data": {"metrics": [{"name": "heart_rate", "data": [
            {"start": "2026-07-15T09:00:00Z", "end": "2026-07-15T09:00:00Z", "qty": 71.6, "source": "Watch"},
            {"date": "2026-07-15 12:00:00 +0100", "Min": 60, "Avg": 65.2, "Max": 90},
            {"date": "2026-07-15", "Min": 50, "Avg": 80, "Max": 150}]}]}}).encode())
        self.collector.run()
        self.assertIn("lowest: 65\naverage: 68\nhighest: 72\nreadings: 2\n", self.file(15, "heart"))

    def test_steps_match_a_slow_count(self):
        random = __import__("random").Random(1)
        rows = []
        for source in ("Watch", "iPhone", "Other"):
            for _ in range(60):
                start = random.randrange(2000)
                rows.append((start, start + random.randrange(1, 60), {"qty": 60, "source": source}))
        order, covered, total = ["Watch", "iPhone", "Other"], set(), 0
        for source in order:
            mine = [range(s, e) for s, e, d in rows if d["source"] == source]
            total += sum(60 * sum(t not in covered for t in r) / len(r) for r in mine)
            covered.update(t for r in mine for t in r)
        self.assertAlmostEqual(sum(qty for _, qty in collect.count_steps(sorted(rows, key=lambda r: r[:2]))), total)

    def test_marrow(self):
        def send(**data):
            return self.collector.receive(json.dumps({"data": data}).encode())["saved"]

        self.assertEqual(self.collector.receive(b'{"test": true}'), {"saved": 0, "skipped": 0})
        self.assertEqual(send(metrics=[
            {"name": "sleep_analysis", "units": "stage", "data": [
                {"start": "2026-07-14T23:30:00Z", "end": "2026-07-15T06:30:00Z", "qty": 0, "stage": "deep"}]},
            {"name": "step_count", "units": "count", "data": [
                {"start": "2026-07-15T09:00:00Z", "end": "2026-07-15T09:10:00Z", "qty": 700, "source": "Watch"},
                {"start": "2026-07-15T09:00:00Z", "end": "2026-07-15T09:10:00Z", "qty": 650, "source": "iPhone"}]},
            {"name": "resting_heart_rate", "units": "bpm", "data": [
                {"start": "2026-07-15T09:00:00Z", "end": "2026-07-15T09:00:00Z", "qty": 57}]}]), 4)
        self.assertEqual(send(workouts=[{"activity": "Running", "start": "2026-07-15T17:00:00Z",
                                         "end": "2026-07-15T17:30:00Z", "distance_mi": 3}]), 1)
        self.collector.run()
        self.assertIn("deep 7h 00m", self.file(15, "sleep"))
        self.assertIn("steps: 700\nresting_heart_rate: 57\n", self.file(15, "health"))
        self.assertIn("- 18:00 Running (30m, 4.83 km)", self.file(15, "health"))
        self.assertEqual(send(metrics=[{"name": "step_count", "data": [{"date": "2026-07-15", "qty": 900}]}]), 1)
        self.collector.run()
        self.assertIn("steps: 900\n", self.file(15, "health"))

    def test_only_the_phone_can_send(self):
        def send(collector, key, body=b"reminder | 2026-07-15T12:05:00Z | Post parcel"):
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.diary, "secret", collector))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/api/phone", body,
                                             {"Authorization": f"Bearer {key}"})
            try:
                with urllib.request.urlopen(request) as reply:
                    return reply.status, json.load(reply)
            except urllib.error.HTTPError as error:
                with error:
                    return error.code, None

        self.assertEqual(send(self.collector, KEY), (200, {"saved": 1, "skipped": 0}))
        self.assertEqual(send(self.collector, KEY, b"nonsense")[0], 400)
        self.assertEqual(send(self.collector, "wrong")[0], 401)
        self.assertEqual(send(self.make(ABOLETH_PHONE_KEY="short"), "short")[0], 401)
        self.assertEqual(send(self.make(ABOLETH_PHONE_KEY=""), "")[0], 401)

    def test_one_broken_source_doesnt_stop_the_rest(self):
        self.navidrome(("sam", "a", "2026-07-16T09:00"))
        self.collector.receive(b"reminder | 2026-07-15T12:05:00Z | Post parcel")
        with mock.patch("collect.navidrome", side_effect=TypeError("odd")):
            self.assertIn("TypeError", self.collector.run()["Navidrome"])
        self.assertTrue(self.file(15, "reminders"))
        self.assertEqual(self.collector.run()["Navidrome"], "working")


if __name__ == "__main__":
    unittest.main()
