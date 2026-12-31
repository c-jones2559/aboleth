import base64
import json
import re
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
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent.parent))
import collect  # noqa: E402
from collect import Collector, NotReady, collect_now  # noqa: E402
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

    def test_a_round_on_request(self):
        self.navidrome(("sam", "a", "2026-07-14T14:00"))
        self.collector.start()
        with mock.patch("collect.time.sleep", lambda _: threading.Event().wait(0.02)):
            found = collect_now(self.diary, date(2026, 7, 14), patience=10, notice=10)
        self.assertEqual(found, [])
        self.assertIn("plays: 1", self.file(14, "music"))

    def test_nobody_answers_a_request(self):
        self.assertIsNone(collect_now(self.diary, date(2026, 7, 14), patience=0.2, notice=0.1))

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

    def dawarich(self, entries, months, tracks=()):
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
                if url.path == "/api/v1/tracks":
                    body = {"type": "FeatureCollection", "features": tracks if query["page"] == "1" else []}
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

    def test_map(self):
        def track(number, start, points, mode="walking", kind="LineString"):
            return {"type": "Feature", "geometry": {"type": kind, "coordinates": points},
                    "properties": {"id": number, "start_at": start, "end_at": start, "dominant_mode": mode}}

        bend = [[2.5, 1.5], [2.505, 1.500001], [2.51, 1.5], [2.51, 1.51]]  # the second point is on the way
        self.dawarich([
            self.visit(1, "2026-07-14T18:00:00+01:00", "2026-07-15T09:00:00+01:00", "Home"),
            self.visit(2, "2026-07-15T10:00:00+01:00", "2026-07-15T11:00:00+01:00"),
            self.visit(3, "2026-07-15T12:00:00+01:00", "2026-07-15T13:00:00+01:00", "Wrong", status="declined"),
            self.visit(4, "2026-07-15T14:00:00+01:00", "2026-07-15T15:00:00+01:00", "Hidden",
                       place={"name": "Hidden", "lat": None, "lng": None}),
        ], {}, [
            track(1, "2026-07-15T09:30:00+01:00", bend),
            track(2, "2026-07-15T16:00:00+01:00", [bend[:2], bend[2:]], "driving", "MultiLineString"),
            track(3, "2026-07-15T17:00:00+01:00", bend, "stationary"),
            track(4, "2026-07-13T17:00:00+01:00", bend),
        ])
        self.collector.env["DAWARICH_KEY"] = "d"
        before = sorted(self.diary.root.rglob("*"))
        first, last = date(2026, 7, 14), date(2026, 7, 15)
        found = self.collector.map(first, last)
        dawn = self.collector.day_start(last)
        evening = round((dawn - collect.read_time("2026-07-14T18:00:00+01:00")) / 60)
        self.assertEqual(found["stops"], [
            ["2026-07-14", "Home", 1.5, 2.5, evening],
            ["2026-07-15", "Home", 1.5, 2.5, 15 * 60 - evening],
            ["2026-07-15", "", 1.5, 2.5, 60]])
        self.assertEqual(found["lines"], [
            ["2026-07-15", "walking", [[1.5, 2.5], [1.5, 2.51], [1.51, 2.51]]],
            ["2026-07-15", "driving", [[1.5, 2.5], [1.5, 2.505]]],
            ["2026-07-15", "driving", [[1.5, 2.51], [1.51, 2.51]]]])
        self.assertEqual(sorted(self.diary.root.rglob("*")), before)  # nothing is saved
        self.assertEqual(self.collector.map(date(2126, 1, 1), date(2126, 1, 2)), {"lines": [], "stops": []})
        with self.assertRaises(ValueError):
            self.collector.map(date(2026, 1, 1), date(2026, 3, 1))
        del self.collector.env["DAWARICH_KEY"]
        with self.assertRaises(collect.NotReady):
            self.collector.map(first, last)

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

    def nextcloud(self, calendars):
        """A stand-in for Nextcloud, from {path: {name, version, events, tasks}}. Returns what it was asked.

        Its replies are copied from the shape of a real Nextcloud 35's, which lists repeats one by one.
        """
        asked = []

        def answer(method, path, body):
            home = "/cloud/remote.php/dav/calendars/sam/"
            if path == "/cloud/remote.php/dav/":
                return [(path, "<d:current-user-principal><d:href>/cloud/remote.php/dav/principals/users/sam/</d:href>"
                               "</d:current-user-principal>")]
            if "/principals/" in path:
                return [(path, f"<cal:calendar-home-set><d:href>{home}</d:href></cal:calendar-home-set>"
                               "<cal:calendar-user-address-set><d:href>mailto:sam@example.com</d:href>"
                               "</cal:calendar-user-address-set>")]
            if method == "PROPFIND":
                return [(home + "inbox/", "<d:resourcetype><d:collection/><cal:schedule-inbox/></d:resourcetype>")] + [
                    (f"{home}{key}/", "<d:resourcetype><d:collection/><cal:calendar/></d:resourcetype>"
                     f"<d:displayname>{c['name']}</d:displayname><cs:getctag>{c['version']}</cs:getctag>"
                     '<cal:supported-calendar-component-set><cal:comp name="VEVENT"/><cal:comp name="VTODO"/>'
                     "</cal:supported-calendar-component-set>") for key, c in calendars.items()]
            calendar = calendars[path.split("/")[-2]]
            found = calendar.get("tasks", [])
            if "VTODO" not in body:
                start, end = re.search(r'time-range start="(\w+)" end="(\w+)"', body).groups()
                found = [text for began, ended, text in calendar["events"] if began < end and ended > start]
            return [(f"{path}{n}.ics", "<cal:calendar-data>" + escape(
                f"BEGIN:VCALENDAR\n{text}END:VCALENDAR\n").replace("\n", "&#13;\n") + "</cal:calendar-data>")
                for n, text in enumerate(found)]

        class Handler(BaseHTTPRequestHandler):
            def reply(self):
                body = self.rfile.read(int(self.headers["Content-Length"])).decode()
                asked.append((self.command, self.path.split("/")[-2]))
                allowed = self.headers["Authorization"] == "Basic " + base64.b64encode(b"sam:app").decode()
                broken = calendars.get(self.path.split("/")[-2], {}).get("broken")
                self.send_response(401 if not allowed else 500 if broken else 207)
                self.end_headers()
                rows = "".join(f"<d:response><d:href>{href}</d:href><d:propstat><d:prop>{prop}</d:prop></d:propstat>"
                               "</d:response>" for href, prop in answer(self.command, self.path, body))
                self.wfile.write(f'<?xml version="1.0"?>\n<d:multistatus xmlns:d="DAV:" xmlns:cs="http://calendarserver.org'
                                 f'/ns/" xmlns:cal="urn:ietf:params:xml:ns:caldav">{rows}</d:multistatus>'.encode())

            do_PROPFIND = do_REPORT = reply

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.cloud = {"NEXTCLOUD_URL": f"http://127.0.0.1:{server.server_port}/cloud/index.php/apps/calendar",
                      "NEXTCLOUD_USER": "sam", "NEXTCLOUD_PASSWORD": "app"}
        return asked

    @staticmethod
    def event(uid, start, end, title, *more):
        starts, ends = (f":{t}" if "T" in t else f";VALUE=DATE:{t}" for t in (start, end))
        return start, end, "\n".join(["BEGIN:VEVENT", f"UID:{uid}", f"DTSTART{starts}", f"DTEND{ends}",
                                      f"SUMMARY:{title}", *more, "END:VEVENT", ""])

    def run_at(self, collector, days):
        with mock.patch("collect.time.time", lambda: self.now + days * 86400):
            return collector.run()["Nextcloud"]

    def test_nextcloud(self):
        event = self.event
        first = self.root / "2024/03/25/entry.md"
        first.parent.mkdir(parents=True)
        first.write_text("---\nday: 2024-03-25\nrating: 5\n---\n")
        personal = {"name": "Personal", "version": 1, "events": [
            event("choir", "20260714T180000Z", "20260714T190000Z", "Choir\\, up\n stairs", "BEGIN:VALARM",
                  "SUMMARY:Alarm", "TRIGGER:-PT5M", "END:VALARM"),
            event("choir", "20260713T180000Z", "20260713T190000Z", "Called off", "STATUS:CANCELLED"),
            event("no", "20260713T100000Z", "20260713T110000Z", "Said no",
                  'ATTENDEE;CN="Sam: S";PARTSTAT=DECLINED:mailto:Sam@example.com'),
            event("late", "20260714T230000Z", "20260715T000000Z", "Past midnight"),
            event("away", "20260710", "20260712", "Away"),
            event("trip", "20260710T170000Z", "20260712T140000Z", "Trip"),
            event("soon", "20260717T180000Z", "20260717T190000Z", "Tomorrow"),
            event("long", "20200101", "20240328", "Since before the diary"),
            event("old", "20240501T120000Z", "20240501T123000Z", "Old")]}
        shared = {"name": "Work, etc", "version": 1, "events": [
            event("x", "20260714T180000Z", "20260714T190000Z", "Choir\\, upstairs"),
            event("y", "20260713", "20260714", "Bank holiday")]}
        asked = self.nextcloud({"personal": personal, "shared": shared})
        self.collector.receive(b"event | 2026-07-14T19:00:00+01:00 | 2026-07-14T20:00:00+01:00 | No | Choir, upstairs\n"
                               b"event | 2026-07-15T19:00:00+01:00 | 2026-07-15T20:00:00+01:00 | No | From the phone\n")
        self.collector.run()
        self.assertTrue(self.file(15, "calendar"))

        collector = self.make(**self.cloud)
        self.assertEqual(self.run_at(collector, 0), "working")
        self.assertTrue(self.file(14, "calendar").endswith(
            "events: 2\n---\n\n- 19:00 to 20:00 Choir, upstairs\n- 00:00 to 01:00 Past midnight\n"))
        self.assertTrue(self.file(13, "calendar").endswith("events: 1\n---\n\n- all day: Bank holiday\n"))
        self.assertIsNone(self.file(15, "calendar"))  # the phone's events give way
        self.assertTrue(self.file(10, "calendar").endswith("- all day: Away\n- 18:00 to 06:00 Trip\n"))
        self.assertTrue(self.file(11, "calendar").endswith("- all day: Away\n- all day: Trip\n"))
        self.assertTrue(self.file(12, "calendar").endswith("events: 1\n---\n\n- 06:00 to 15:00 Trip\n"))
        self.assertIsNone(self.file(17, "calendar"))
        self.assertEqual(collector.coming(date(2026, 7, 16)), {date(2026, 7, 17): ["Tomorrow"]})
        self.assertIn("13:00 to 13:30 Old", (self.root / "2024/05/01/calendar.md").read_text())
        self.assertTrue((self.root / "2024/03/27/calendar.md").exists())
        self.assertFalse((self.root / "2024/03/24").exists())

        # Nothing changed, so nothing is read again, and tomorrow's event turns up when it's tomorrow.
        asked.clear()
        self.run_at(collector, 1)
        self.assertNotIn("REPORT", [method for method, _ in asked])
        self.assertIn("Tomorrow", self.file(17, "calendar"))

        # One moved, one deleted, and an old one renamed.
        personal["version"] = 2
        personal["events"][0] = event("choir", "20260715T180000Z", "20260715T190000Z", "Choir")
        del personal["events"][5]
        personal["events"][-1] = event("old", "20240501T120000Z", "20240501T123000Z", "Renamed")
        asked.clear()
        self.run_at(collector, 1)
        self.assertIn("19:00 to 20:00 Choir\n", self.file(15, "calendar"))
        self.assertNotIn("Trip", self.file(10, "calendar") + self.file(11, "calendar"))
        self.assertIsNone(self.file(12, "calendar"))
        self.run_at(collector, 2.5)
        self.assertIn("Renamed", (self.root / "2024/05/01/calendar.md").read_text())

        # Leaving one out takes it off old days too, and its name can have a comma in it.
        collector = self.make(**self.cloud, NEXTCLOUD_LEAVE_OUT="nope, work, ETC")
        self.assertIn("working, 1 calendars: Personal; left out: Work, etc; NEXTCLOUD_LEAVE_OUT has nope,",
                      collector.check()["Nextcloud"])
        self.run_at(collector, 2.5)
        self.assertIsNone(self.file(13, "calendar"))
        self.assertTrue(self.file(10, "calendar"))

        # A Nextcloud that starts again from nothing only loses the last month.
        personal.update(version=3, events=[])
        self.run_at(collector, 4)
        self.assertIsNone(self.file(10, "calendar"))
        self.assertTrue((self.root / "2024/05/01/calendar.md").exists())

    def test_nextcloud_in_trouble(self):
        good = {"name": "Good", "version": 1, "events": [
            self.event("a", "20260714T180000Z", "20260714T190000Z", "Quiz")]}
        bad = {"name": "Bad", "version": 1, "events": [], "broken": True}
        first = self.root / "2026/07/01/entry.md"
        first.parent.mkdir(parents=True)
        first.write_text("---\nday: 2026-07-01\nrating: 5\n---\n")
        asked = self.nextcloud({"bad": bad, "good": good})
        collector = self.make(**self.cloud)
        self.assertEqual(collector.run()["Nextcloud"], "not working: Bad: it answered with error 500")
        self.assertIn("Quiz", self.file(14, "calendar"))
        collector.said = collector.run()
        self.assertEqual(collector.connected()["calendar"], "Bad: it answered with error 500")
        bad["broken"] = False
        self.assertEqual(collector.run()["Nextcloud"], "working")

        # A wrong password isn't tried over and over, or Nextcloud slows everyone down.
        collector = self.make(**{**self.cloud, "NEXTCLOUD_PASSWORD": "wrong"})
        self.assertIn("error 401", collector.run()["Nextcloud"])
        asked.clear()
        self.assertIn("refused the password", collector.run()["Nextcloud"])
        self.assertEqual(asked, [])
        self.assertTrue(self.file(14, "calendar"))

        # Turned off, what it found stays, and the phone takes over from there.
        self.now += 86400
        self.addCleanup(setattr, self, "now", self.now - 86400)
        collector = self.make()
        collector.receive(b"event | 2026-07-14T19:00:00+01:00 | 2026-07-14T20:00:00+01:00 | No | Copy\n"
                          b"event | 2026-07-17T10:00:00+01:00 | 2026-07-17T11:00:00+01:00 | No | From the phone\n")
        collector.run()
        self.assertIn("events: 1", self.file(14, "calendar"))
        self.assertIn("From the phone", self.file(17, "calendar"))

    def test_nextcloud_tasks(self):
        def task(uid, title, *more):
            return "\n".join(["BEGIN:VTODO", f"UID:{uid}", f"SUMMARY:{title}", *more, "END:VTODO", ""])

        done = "STATUS:COMPLETED", "COMPLETED:20260715T110500Z"
        tasks = {"name": "Tasks", "version": 1, "events": [], "tasks": [
            task("a", "Post parcel", *done), task("b", "Buy stamps", *done), task("c", "Not yet")]}
        first = self.root / "2026/07/01/entry.md"
        first.parent.mkdir(parents=True)
        first.write_text("---\nday: 2026-07-01\nrating: 5\n---\n")
        self.nextcloud({"tasks": tasks})
        self.make(**self.cloud).run()
        self.assertIsNone(self.file(15, "reminders"))  # only when it's asked for
        collector = self.make(**self.cloud, NEXTCLOUD_TASKS="yes")
        collector.receive(b"reminder | 2026-07-15T12:05:09+01:00 | Post parcel")
        collector.run()
        self.assertTrue(self.file(15, "reminders").endswith("finished: 2\n---\n\n- 12:05 Buy stamps\n- 12:05 Post parcel\n"))
        # One is unticked, and the other is cleared away once it's done.
        tasks.update(version=2, tasks=[task("b", "Buy stamps")])
        collector.run()
        self.assertTrue(self.file(15, "reminders").endswith("- 12:05 Post parcel\n"))
        self.assertNotIn("stamps", self.file(15, "reminders"))

    def test_nextcloud_files(self):
        def change(number, kind, when, *paths, was=()):
            rich = {f"oldfile{n}": {"type": "file", "id": str(n), "path": path} for n, path in enumerate(was)}
            return {"activity_id": number, "type": kind, "datetime": f"2026-07-{when}:00+00:00", "subject_rich": ["", rich],
                    "objects": {str(n): path for n, path in enumerate(paths)}}

        history = [
            change(1, "file_created", "14T09:00", "/Notes", "/Notes/plan.md"),
            change(2, "file_changed", "14T09:30", "/Notes/plan.md"),
            change(3, "calendar_event", "14T09:30", ""),
            change(4, "file_changed", "14T10:00", "/old.md", "/.obsidian/workspace.json"),
            change(5, "file_created", "14T11:00", "/temp.txt"),
            change(6, "file_deleted", "14T11:05", "/temp.txt", "/gone.txt"),
            change(7, "file_changed", "14T12:00", "/b.md", "//d.md", was=("a.md", "Notes/c.md")),
            change(8, "file_changed", "15T00:30", "/late.md"),
            *[change(n, "file_created", f"15T{n}:00", *(f"/Phone/Camera/{n}-{i}.jpg" for i in range(5))) for n in (10, 11, 12)],
        ]
        asked = []

        def send(cloud, method, address, headers, body=None, hints=()):
            query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(address).query))
            since, limit = int(query["since"]), int(query["limit"])
            asked.append(since)
            rows = history[::-1][:limit] if query["sort"] == "desc" else [
                r for r in history if r["activity_id"] > since][:min(limit, 4)]
            last = {"X-Activity-Last-Given": str(rows[-1]["activity_id"])} if rows else {}
            return (json.dumps({"ocs": {"data": rows}}).encode() if rows else b""), last

        for target, stand_in in (("_send", send), ("calendars", lambda cloud: ({}, set()))):
            patch = mock.patch.object(collect.Nextcloud, target, stand_in)
            patch.start()
            self.addCleanup(patch.stop)
        cloud = {"NEXTCLOUD_URL": "cloud.example.com", "NEXTCLOUD_USER": "sam", "NEXTCLOUD_PASSWORD": "app"}
        collector = self.make(**cloud)
        self.assertEqual(collector.run()["Nextcloud files"], "working")
        self.assertTrue(self.file(14, "files").endswith("""files: 6
---

- 10:00 added Notes/plan.md
- 11:00 changed old.md
- 12:05 deleted gone.txt
- 13:00 moved Notes/c.md to the top folder as d.md
- 13:00 renamed a.md to b.md
- 01:30 changed late.md
"""))
        self.assertTrue(self.file(15, "files").endswith(
            "files: 15\n---\n\n- 11:00 to 13:00 added 15 files in Phone/Camera\n"))

        asked.clear()
        collector.run()
        self.assertEqual(asked, [0])  # just whether there's anything new
        history.append(change(13, "file_deleted", "15T14:00", "/Phone"))  # everything added that day goes again
        collector.run()
        self.assertTrue(self.file(15, "files").endswith("files: 1\n---\n\n- 15:00 deleted Phone\n"))
        self.assertIn("starts 2026-07-14", collector.check()["Nextcloud files"])
        self.assertNotIn("Nextcloud files", self.make(**cloud, NEXTCLOUD_FILES="no").run())

    def test_nextcloud_files_in_bulk(self):
        changes = [(n * 60, "added", f"Backup/{n % 40}/deep/{n}.txt", "") for n in range(80)]
        self.assertEqual(collect.file_groups(changes), [(0, 79 * 60, "added 80 files in Backup")])
        changes = [(0, "changed", f"{n}.txt", "") for n in range(3)]
        self.assertEqual(len(collect.file_groups(changes)), 3)

    def vikunja(self, tasks):
        """A stand-in for Vikunja, from {id: (title, done, done_at, repeat_after, updated)}. Returns what it was asked.

        Its replies are copied from the shape of a real Vikunja 2.9's, with two tasks to a page.
        """
        asked = []

        def fetch(url, params, headers, hints):
            self.assertEqual((url, headers), ("https://tasks.example.com/api/v2/tasks", {"Authorization": "Bearer tk"}))
            since = params["filter"].removeprefix("updated >= ")
            asked.append((since, params["page"]))
            found = [{"id": n, "title": title, "done": done, "done_at": at or "0001-01-01T00:00:00Z",
                      "repeat_after": repeat, "repeat_mode": 0, "updated": updated}
                     for n, (title, done, at, repeat, updated) in sorted(tasks.items()) if updated >= since]
            start = (params["page"] - 1) * 2
            return {"items": found[start:start + 2] or None, "total": len(found), "page": params["page"],
                    "per_page": 2, "total_pages": (len(found) + 1) // 2}

        fake = mock.patch("collect.fetch_json", fetch)
        fake.start()
        self.addCleanup(fake.stop)
        return asked

    def test_vikunja(self):
        first = self.root / "2026/07/01/entry.md"
        first.parent.mkdir(parents=True)
        first.write_text("---\nday: 2026-07-01\nrating: 5\n---\n")
        early, noon = "2026-07-14T01:30:00Z", "2026-07-15T11:05:09Z"
        tasks = {1: ("Post parcel", True, noon, 0, noon), 2: ("Water plants", False, early, 86400, early),
                 3: ("Not yet", False, None, 0, noon), 11: ("Buy stamps", True, noon, 0, noon),
                 12: ("Before the diary", True, "2026-06-01T12:00:00Z", 0, noon)}
        asked = self.vikunja(tasks)
        collector = self.make(VIKUNJA_URL="tasks.example.com/projects/1", VIKUNJA_KEY="tk")
        collector.receive(b"reminder | 2026-07-15T12:09:00+01:00 | Post Parcel\n"
                          b"reminder | 2026-07-15T18:00:00+01:00 | Post parcel\n")
        self.assertEqual(collector.run()["Vikunja"], "working")
        self.assertEqual(asked, [("1970-01-01T00:00:00Z", page) for page in (1, 2, 3)])
        self.assertTrue(self.file(15, "reminders").endswith(
            "finished: 3\n---\n\n- 12:05 Buy stamps\n- 12:05 Post parcel\n- 18:00 Post parcel\n"))
        self.assertTrue(self.file(13, "reminders").endswith("- 02:30 Water plants\n"))  # before dawn on the 14th
        self.assertFalse((self.root / "2026/06").exists())
        self.assertEqual(collector.connected()["reminders"], "on")
        self.assertEqual(collector.check()["Vikunja"], "working, 3 tasks finished in the last week")

        # One unticked, one deleted, and the repeating one finished again, then no longer repeating.
        later = "2026-07-16T10:00:00Z"
        tasks[11] = ("Buy stamps", False, None, 0, later)
        tasks[2] = ("Water plants", False, later, 86400, later)
        del tasks[1]
        asked.clear()
        collector.run()
        self.assertEqual(asked[0][0], "2026-07-15T11:00:00Z")
        tasks[2] = ("Water plants", True, "2026-07-16T10:30:00Z", 0, later)
        collector.run()
        self.assertNotIn("stamps", self.file(15, "reminders"))
        self.assertIn("- 12:05 Post parcel", self.file(15, "reminders"))
        self.assertIn("Water plants", self.file(13, "reminders"))
        self.assertTrue(self.file(16, "reminders").endswith("- 11:00 Water plants\n- 11:30 Water plants\n"))

    def test_vikunja_in_trouble(self):
        collector = self.make(VIKUNJA_URL="https://tasks.example.com", VIKUNJA_KEY="tk")
        for reply in ({}, [], {"total_pages": 1, "items": [{"id": 1}]}):
            with mock.patch("collect.fetch_json", return_value=reply):
                self.assertIn("changed shape", collector.run()["Vikunja"])
        with mock.patch("collect.fetch_json", side_effect=NotReady("it answered with error 401")):
            collector.said = collector.run()
        self.assertEqual(collector.connected()["reminders"], "it answered with error 401")
        self.assertIn("off", self.make().check()["Vikunja"])

    def test_weather(self):
        self.diary.location = (51.5, -0.1)
        day = {"weather_code": 61, "temperature_2m_max": 20.5, "temperature_2m_min": 11,
               "precipitation_sum": 2.5, "sunrise": "2026-07-16T05:02", "sunset": "2026-07-16T21:10"}
        reply = {"daily": {"time": ["2026-07-16"], **{k: [v] for k, v in day.items()}}}
        with mock.patch("collect.fetch_json", return_value=reply):
            self.assertEqual(self.collector.run()["Weather"], "working")
        self.assertIn("weather: light rain\nhigh_c: 20.5\nlow_c: 11\nrain_mm: 2.5\nsunrise: \"05:02\"",
                      self.file(16, "weather"))

    def old_weather(self, first="2026/06/01", **env):
        """Set up a diary that began then, with a made-up Open-Meteo. Returns the collector and what it was asked."""
        self.diary.location = (51.48, -0.12)
        folder = self.root / first
        folder.mkdir(parents=True)
        (folder / "entry.md").write_text("---\n---\n")
        asked, real = [], collect.fetch_json

        def fetch(url, params, *rest):
            if "open-meteo" not in url:
                return real(url, params, *rest)
            start, end = (date.fromisoformat(params[n]) for n in ("start_date", "end_date"))
            new = start >= self.collector.local(self.now).date() - timedelta(days=3)
            (self.asked_new if new else asked).append((
                url.split("/")[2].split(".")[0], params["latitude"], params["longitude"], str(start), str(end)))
            if self.broken and not new:
                raise NotReady("it answered with error 429")
            days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
            return {"daily": {"time": [str(d) for d in days], "weather_code": [3] * len(days),
                              "temperature_2m_max": [None if str(d) == self.unknown else params["latitude"] for d in days],
                              "temperature_2m_min": [1] * len(days), "precipitation_sum": [0] * len(days),
                              "sunrise": [f"{d}T05:00" for d in days], "sunset": [f"{d}T21:00" for d in days]}}

        self.broken, self.unknown, self.asked_new = False, None, []
        patch = mock.patch("collect.fetch_json", fetch)
        patch.start()
        self.addCleanup(patch.stop)
        return self.make(**env), asked

    def test_old_weather(self):
        collector, asked = self.old_weather()
        (self.root / "2026/06/10").mkdir()
        (self.root / "2026/06/10/weather.md").write_text("my own")
        self.unknown = "2026-06-20"
        self.assertEqual(collector.run()["Old weather"], "working")
        self.assertEqual(asked, [("archive-api", 51.5, -0.1, "2026-06-01", "2026-07-06"),
                                 ("api", 51.5, -0.1, "2026-07-07", "2026-07-12")])
        self.assertIn("weather: overcast\nhigh_c: 51.5\n", (self.root / "2026/06/01/weather.md").read_text())
        self.assertEqual(self.asked_new, [("api", 51.5, -0.1, "2026-07-13", "2026-07-16")])
        self.assertIn("high_c: 51.5\n", self.file(16, "weather"))
        self.assertEqual((self.root / "2026/06/10/weather.md").read_text(), "my own")
        self.assertFalse((self.root / "2026/06/20/weather.md").exists())
        self.assertFalse((self.root / "2026/05/31").exists())

        collector.run()
        self.assertEqual(len(asked), 2)  # once a day is enough
        self.now += 86400
        self.unknown = None
        collector.run()
        self.assertEqual(asked[2:], [("archive-api", 51.5, -0.1, "2026-06-20", "2026-06-20")])
        self.assertTrue((self.root / "2026/06/20/weather.md").exists())

    def test_old_weather_goes_back_a_year_at_a_time(self):
        collector, asked = self.old_weather("2024/01/01")
        self.broken = True
        report = collector.run()
        self.assertEqual((report["Weather"], report["Old weather"]),
                         ("working", "not working: it answered with error 429"))
        self.broken = False
        collector.run()
        self.assertEqual(len(asked), 1)  # it waits an hour after a problem
        self.now += 3600
        for _ in range(4):
            collector.run()
        self.assertEqual([a[3:] for a in asked[1:]], [
            ("2025-07-12", "2026-07-06"), ("2026-07-07", "2026-07-12"), ("2024-07-11", "2025-07-11"),
            ("2024-01-01", "2024-07-10")])
        self.assertEqual(len(list(self.root.glob("*/*/*/weather.md"))), 928)

    def test_old_weather_where_the_day_was_spent(self):
        def stay(number, start, end, lat, lon):
            return self.visit(number, start, end, place={"name": "Somewhere", "lat": lat, "lng": lon})

        self.dawarich([
            # Slept at one place, then spent the next day at another.
            stay(1, "2026-06-02T17:00:00Z", "2026-06-03T08:00:00Z", 10.123456, 20.123456),
            stay(2, "2026-06-03T09:00:00Z", "2026-06-03T18:00:00Z", 30.123456, 40.123456),
        ], [{"year": 2026, "months": ["Jun"]}], tracks=[
            {"geometry": {"type": "LineString", "coordinates": [[1.234, 2.345], [50.678, 60.789]]},
             "properties": {"id": 1, "start_at": "2026-06-05T10:00:00Z", "dominant_mode": "train"}}])
        collector, asked = self.old_weather(DAWARICH_KEY="d")
        self.assertEqual(collector.run()["Old weather"], "working")
        highs = {day: re.search("high_c: (.*)", (self.root / f"2026/06/0{day}/weather.md").read_text())[1]
                 for day in range(1, 7)}
        self.assertEqual(highs, {1: "51.5", 2: "10.1", 3: "30.1", 4: "51.5", 5: "60.8", 6: "51.5"})
        # Nothing more exact than that leaves the server, or is kept on it.
        self.assertEqual({a[1:3] for a in asked}, {(51.5, -0.1), (10.1, 20.1), (30.1, 40.1), (60.8, 50.7)})
        kept = (self.root / ".aboleth/collected.db").read_bytes()
        self.assertNotIn(b"30.123456", kept)

    def test_new_weather_follows(self):
        def stay(number, start, end, lat, lon):
            return self.visit(number, start, end, place={"name": "Somewhere", "lat": lat, "lng": lon})

        entries = [stay(1, "2026-07-14T08:00:00Z", "2026-07-15T21:00:00Z", 10.123456, 20.123456)]
        self.dawarich(entries, [{"year": 2026, "months": ["Jul"]}])
        collector, _ = self.old_weather("2026/07/16", DAWARICH_KEY="d")

        def highs():
            self.assertEqual(collector.run()["Weather"], "working")
            return [re.search("high_c: (.*)", self.file(day, "weather"))[1] for day in range(13, 17)]

        self.assertEqual(highs(), ["51.5", "10.1", "10.1", "51.5"])
        self.assertEqual({a[1:3] for a in self.asked_new}, {(51.5, -0.1), (10.1, 20.1)})
        entries.append(stay(2, "2026-07-16T08:00:00Z", "2026-07-16T10:00:00Z", 30.123456, 40.123456))
        self.assertEqual(highs(), ["51.5", "10.1", "10.1", "30.1"])
        # Without an answer from Dawarich, what's there stays, and a new day gets the usual place.
        collector.env["DAWARICH_KEY"] = "wrong"
        self.assertEqual(highs(), ["51.5", "10.1", "10.1", "30.1"])
        self.now += 86400
        self.assertEqual(highs(), ["51.5", "10.1", "10.1", "30.1"])
        self.assertIn("high_c: 51.5\n", self.file(17, "weather"))

    def test_old_weather_at_old_homes(self):
        collector, asked = self.old_weather("2026/06/01")
        collector.run()
        high = lambda day: float(re.search("high_c: (.*)", (self.root / f"2026/{day}/weather.md").read_text())[1])
        self.assertEqual(high("06/01"), 51.5)
        asked.clear()
        collector.env["ABOLETH_OLD_HOMES"] = "20.04,3 before 2026-06-20;10.04,3 before 2026-06-10"
        self.assertEqual(collector.run()["Old weather"], "working")  # without waiting for the next day
        self.assertEqual([a[1:] for a in asked], [(10.0, 3.0, "2026-06-01", "2026-06-09"),
                                                  (20.0, 3.0, "2026-06-10", "2026-06-19")])
        self.assertEqual([high(d) for d in ("06/09", "06/10", "06/19", "06/20")], [10, 20, 20, 51.5])
        collector.env["ABOLETH_OLD_HOMES"] = "somewhere"
        report = collector.run()
        self.assertEqual(report["Weather"], "working")
        self.assertIn("should look like", report["Old weather"])

    def test_old_weather_from_before_homes_were_noted(self):
        collector, asked = self.old_weather("2026/07/01")
        collector.run()
        with sqlite3.connect(self.root / ".aboleth/collected.db") as db:
            db.execute("UPDATE events SET data = json_remove(data, '$.home') WHERE kind = 'weather'")
            db.execute("UPDATE notes SET value = json_remove(value, '$.homes') WHERE name = 'old weather'")
        db.close()
        asked.clear()
        for _ in range(2):
            collector.run()
        self.assertEqual([a[3:] for a in asked], [("2026-07-01", "2026-07-06"), ("2026-07-07", "2026-07-12")])

    def test_old_weather_when_places_turn_up_later(self):
        def stay(number, start, end, lat, lon):
            return self.visit(number, start, end, place={"name": "Somewhere", "lat": lat, "lng": lon})

        entries = [stay(1, "2026-06-03T09:00:00Z", "2026-06-03T18:00:00Z", 30.123456, 40.123456)]
        months = [{"year": 2026, "months": ["Jun"]}]
        self.dawarich(entries, months)
        collector, asked = self.old_weather("2026/06/01", DAWARICH_KEY="d")
        collector.run()
        high = lambda day: re.search("high_c: (.*)", (self.root / f"2026/06/{day}/weather.md").read_text())[1]
        self.assertEqual([high(d) for d in ("03", "05")], ["30.1", "51.5"])
        asked.clear()
        entries.append(stay(2, "2026-06-05T09:00:00Z", "2026-06-05T18:00:00Z", 11.123456, 12.123456))
        self.now += 86400  # when all the months are gone through again
        unchanged = (self.root / "2026/06/03/weather.md").stat().st_mtime_ns
        for _ in range(3):
            self.assertEqual(collector.run()["Old weather"], "working")
        self.assertEqual([high(d) for d in ("03", "05", "06")], ["30.1", "11.1", "51.5"])
        self.assertEqual([a[1:4] for a in asked if a[3] < "2026-07"], [(11.1, 12.1, "2026-06-05")])
        self.assertEqual((self.root / "2026/06/03/weather.md").stat().st_mtime_ns, unchanged)

    def test_old_weather_waits_for_places(self):
        self.dawarich([], [])
        collector, asked = self.old_weather(DAWARICH_KEY="d")
        self.assertIn("waiting for Dawarich", collector.run()["Old weather"])
        self.assertEqual(asked, [])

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

    def test_nights_without_a_watch(self):
        """Time in bed only counts on the nights when nothing knew about sleep."""
        hour = 3600
        rows = [(0, 8 * hour, {"stage": "in bed"}), (hour, 7 * hour, {"stage": "core"}),
                (24 * hour, 27 * hour, {"stage": "in bed"}), (27.5 * hour, 31 * hour, {"stage": "in bed"})]
        self.assertEqual([block[:3] for block in collect.sleep_blocks(rows)],
                         [(hour, 7 * hour, 6 * hour), (24 * hour, 31 * hour, 6.5 * hour)])

    def test_a_garmin_watch_goes_first(self):
        rows = [(0, 100, {"qty": 500, "source": "iPhone"}), (0, 100, {"qty": 90, "source": "Connect"})]
        self.assertEqual(sum(qty for _, qty in collect.count_steps(rows)), 90)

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
