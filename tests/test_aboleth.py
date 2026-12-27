import json
import random
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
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

    def test_facts(self):
        self.diary.save(DAY, entry(text="mine"), NOW)
        folder = self.path.parent
        (folder / "day.md").write_text("---\nstarted: 2026-12-25 01:00\n---\n")
        (folder / "music.md").write_text('---\nday: 2026-12-25\nplays: 1\ntop_song: "a: b"\n---\n\n- 14:02 Song - x by Y\n')
        (folder / "notes.md").write_text("# By hand\n\nplain words\n")
        self.assertEqual(self.diary.facts(DAY), [
            {"name": "music", "fields": {"day": "2026-12-25", "plays": "1", "top_song": "a: b"},
             "lines": ["14:02 Song - x by Y"]},
            {"name": "notes", "fields": {}, "lines": ["By hand", "plain words"]}])
        self.assertEqual(self.diary.facts(DAY + timedelta(days=1)), [])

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
        self.assertEqual([(i["icon"], i["name"]) for i in groups["people"]], [("🧑‍🎤", "sam")])
        self.assertEqual(groups["places_i_went"], [])
        self.diary.edit_activities("remove", "People", "sam")
        self.diary.edit_activities("remove_group", "People")
        self.assertNotIn("people", [g["key"] for g in self.diary.groups()])
        self.assertIn("An emoji at the start", self.diary.activities_path.read_text())
        for bad in ("Song", "!!"):
            with self.assertRaises(ValueError):
                self.diary.edit_activities("add_group", bad)

    def test_streaks(self):
        def goals(day, *names):
            self.diary.save(date(2026, 12, day), entry(activities={"goals": list(names)}), NOW)
        self.diary.edit_activities("add", "Goals", "📖 read")
        for label in ("stretch [40 days to 2026-12-22]", "tidy [9 days to 2026-12-20]", "swim"):
            self.diary.edit_activities("add", "Goals", label)
        self.assertEqual([i["name"] for g in self.diary.groups() if g["key"] == "goals" for i in g["items"]],
                         ["read", "stretch", "tidy", "swim"])
        goals(22, "read", "tidy")
        goals(23, "read", "stretch", "tidy")
        goals(24, "read", "stretch", "tidy")
        self.assertEqual(self.diary.streaks(DAY), {"": 3, "read": 3, "stretch": 42, "tidy": 3, "swim": 0})
        # Looking back at a day inside the carried streak
        self.assertEqual(self.diary.streaks(date(2026, 12, 20))["stretch"], 37)
        self.diary.edit_activities("remove", "Goals", "stretch")
        self.assertNotIn("stretch", self.diary.streaks(DAY))

    def test_streaks_match_a_plain_count(self):
        # Random diaries, with days filled in late and out of order, against the obvious way of counting.
        rng = random.Random(7)
        for _ in range(30):
            with tempfile.TemporaryDirectory() as folder:
                diary = Diary(folder)
                length, until = rng.randint(1, 9), DAY - timedelta(days=rng.randint(1, 9))
                diary.edit_activities("add", "Goals", "read")
                diary.edit_activities("add", "Goals", f"swim [{length} days to {until}]")
                days = [DAY - timedelta(days=n) for n in range(1, 25)]
                rng.shuffle(days)
                done = {}
                for day in days:
                    done[day] = [g for g in ("read", "swim") if rng.random() < .85]
                    text = "hi" if rng.random() < .8 else ""
                    diary.save(day, entry(text=text, activities={"goals": done[day]}), NOW)
                    done[day] += [""] if text or done[day] else []
                expected = {}
                for name in ("", "read", "swim"):
                    day, count = DAY - timedelta(days=1), 0
                    while name in done.get(day, []) or (name == "swim" and 0 <= (until - day).days < length):
                        day, count = day - timedelta(days=1), count + 1
                    expected[name] = count
                self.assertEqual(diary.streaks(DAY), expected)

    def test_backfilled_files_join_the_streaks(self):
        self.diary.edit_activities("add", "Goals", "read [3 days to 2026-12-24]")
        self.diary.save(date(2026, 12, 24), entry(text="hi"), NOW)
        self.assertEqual(self.diary.streaks(DAY), {"": 1, "read": 3})
        for n in range(10, 24):  # files dropped into the folder, overlapping what was carried
            path = self.root / f"2026/12/{n}/entry.md"
            path.parent.mkdir(parents=True)
            path.write_text("---\ngoals: [read]\n---\n" if n != 12 else "---\nmood: good\n---\n")
        self.assertEqual(self.diary.streaks(DAY), {"": 12, "read": 12})

    def test_goals_work_without_the_group(self):
        self.diary.activities_path.write_text("## People\n- alex\n")
        self.assertEqual(self.diary.streaks(DAY), {"": 0})
        self.diary.edit_activities("add", "Goals", "read")
        self.assertEqual(self.diary.activities_path.read_text(), "## People\n- alex\n\n## Goals\n- read\n")

    LIST = ("# mine\n\n## People\n- alex (aka Al, Lex)\n\n### Band\n- 🥁 sam (hidden)\n\n### Work\n\n"
            "## Games\n- chess\n\n## Goals\n- read [9 days to 2026-12-24]\n")

    def item(self, name, group="people"):
        items = next(g["items"] for g in self.diary.groups() if g["key"] == group)
        return next((i for i in items if i["name"] == name), None)

    def update(self, old, group="People", **changes):
        change = {"name": old, "icon": "", "aliases": [], "hidden": False, "group": group, "section": "", **changes}
        self.diary.edit_activities("update", group, old, item=change)

    def test_sections_aliases_and_hiding(self):
        self.diary.activities_path.write_text(self.LIST)
        self.assertEqual(self.item("alex")["aliases"], ["Al", "Lex"])
        sam = self.item("sam")
        self.assertEqual((sam["icon"], sam["hidden"], sam["section"]), ("🥁", True, "Band"))
        self.diary.edit_activities("add", "People", "lex")  # an alias, so nothing new
        self.diary.edit_activities("add", "People", "kim", "Work")
        self.diary.edit_activities("add_section", "People", section="School")
        self.update("alex", section="School", aliases=["Al"], hidden=True)
        self.assertEqual(self.diary.activities_path.read_text(),
                         "# mine\n\n## People\n\n### Band\n- 🥁 sam (hidden)\n\n### Work\n- kim\n\n"
                         "### School\n- alex (aka Al) (hidden)\n\n"
                         "## Games\n- chess\n\n## Goals\n- read [9 days to 2026-12-24]\n")
        self.update("sam", group="People", name="sam")
        with self.assertRaises(ValueError):
            self.diary.edit_activities("remove_section", "People", section="Work")
        self.diary.edit_activities("remove_section", "People", section="Band")
        for bad in ({"name": "al"}, {"aliases": ["KIM"]}, {"icon": "x"}, {"name": ""}, {"name": "a (hidden)"},
                    {"section": "Nowhere"}):
            before = self.diary.activities_path.read_text()
            with self.assertRaises(ValueError):
                self.update("sam", **bad)
            self.assertEqual(self.diary.activities_path.read_text(), before)

    def test_renaming_keeps_history(self):
        self.diary.activities_path.write_text(self.LIST)
        self.diary.save(DAY, entry(activities={"people": ["alex", "sam"], "goals": ["read"]}), NOW)
        self.update("alex", name="Alexandra", aliases=["Al"])
        self.update("read", group="Goals", name="read a page")
        self.assertEqual(self.diary.read(DAY)["activities"]["people"], ["Alexandra", "sam"])
        self.assertEqual(self.diary.catalogue("people")["Alexandra"], {"days": 1, "last": "2026-12-25"})
        self.assertEqual(self.diary.streaks(date(2026, 12, 26)), {"": 1, "read a page": 10})
        self.diary.save(DAY, {**self.diary.read(DAY), "activities": {"people": ["al", "Alexandra"]}}, NOW)
        self.assertIn("people: [Alexandra]\n", self.path.read_text())

    ARRANGE = ("# mine\n\n## People\n- alex\n\n### Band\n- sam\n- kim\n\n## Goals\n- read\n\n"
               "## Hobbies\n- walk\n- chess\n\n## Places\n- home\n")

    def arrange(self, op, group, item, label="", section=""):
        self.diary.edit_activities(op, group, label, section, item)
        return [[g["name"], *(f"{i['section']}/{i['name']}".strip("/") for i in g["items"])] for g in self.diary.groups()]

    def test_moving_and_hiding(self):
        self.diary.activities_path.write_text(self.ARRANGE)
        self.diary.save(DAY, entry(activities={"hobbies": ["chess", "walk"], "people": ["alex"]}), NOW)
        after = self.arrange("move", "People", {"group": "People", "section": "Band", "before": "kim"}, "alex")
        self.assertEqual(after[0], ["People", "Band/sam", "Band/alex", "Band/kim"])
        after = self.arrange("move", "Hobbies", {"group": "Places", "section": "", "before": ""}, "chess")
        self.assertEqual(after[2:], [["Hobbies", "walk"], ["Places", "home", "chess"]])
        # The day it was ticked on follows it, on the page and in the counts.
        self.assertEqual(self.diary.read(DAY)["activities"], {"people": ["alex"], "hobbies": ["walk"], "places": ["chess"]})
        self.assertEqual(self.diary.catalogue("places"), {"chess": {"days": 1, "last": "2026-12-25"}})
        self.arrange("hide", "Places", {"hidden": True}, "chess")
        self.assertTrue(self.item("chess", "places")["hidden"])
        self.arrange("add", "People", None, "home")
        for group, target in (("People", "Places"), ("Goals", "Places"), ("Places", "Goals"), ("Places", "Nowhere")):
            before = self.diary.activities_path.read_text()
            with self.assertRaises(ValueError):
                self.arrange("move", group, {"group": target, "section": "", "before": ""}, "read" if group == "Goals" else "home")
            self.assertEqual(self.diary.activities_path.read_text(), before)

    def test_arranging_groups(self):
        self.diary.activities_path.write_text(self.ARRANGE)
        self.diary.save(DAY, entry(activities={"hobbies": ["walk"], "people": ["sam"]}), NOW)
        self.arrange("rename_group", "Hobbies", {"name": "Fun"})
        self.assertIn("## Fun (aka Hobbies)\n", self.diary.activities_path.read_text())
        self.assertEqual(self.diary.read(DAY)["activities"], {"people": ["sam"], "fun": ["walk"]})
        self.diary.save(DAY, {**self.diary.read(DAY), "text": "hi"}, NOW)
        self.assertIn("fun: [walk]\n", self.path.read_text())
        self.assertNotIn("hobbies", self.path.read_text())
        self.arrange("rename_group", "People", {"name": "Choir"}, section="Band")
        after = self.arrange("move_group", "People", {"by": 1})  # past Goals, which is always last
        self.assertEqual([g[0] for g in after], ["Fun", "Goals", "People", "Places"])
        self.arrange("move_group", "Fun", {"by": -1})  # already first
        after = self.arrange("nest_group", "Fun", {"into": "Places"})
        self.assertEqual(after[-1], ["Places", "home", "Fun/walk", "Fun/chess"])
        self.assertEqual(self.diary.read(DAY)["activities"]["places"], ["walk"])
        after = self.arrange("nest_group", "People", {"into": ""}, section="Choir")
        self.assertEqual(after[1:3], [["People", "alex"], ["Choir", "sam", "kim"]])
        self.assertEqual(self.diary.read(DAY)["activities"], {"choir": ["sam"], "places": ["walk"]})
        self.assertTrue(self.diary.activities_path.read_text().startswith("# mine\n\n## Goals\n- read\n\n## People\n"))
        for op, group, item in (("rename_group", "Goals", {"name": "x"}), ("rename_group", "Choir", {"name": "people"}),
                                ("rename_group", "Choir", {"name": "Rating"}), ("rename_group", "Choir", {"name": " "}),
                                ("nest_group", "Places", {"into": "People"}), ("nest_group", "Choir", {"into": "Goals"})):
            before = self.diary.activities_path.read_text()
            with self.assertRaises(ValueError):
                self.arrange(op, group, item)
            self.assertEqual(self.diary.activities_path.read_text(), before)

    def test_entry_time(self):
        saved = self.diary.save(DAY, entry(text="hi", written="2026-12-25 22:15"), NOW)
        self.assertEqual(saved["written"], "2026-12-25 22:15")
        saved = self.diary.save(DAY, {**saved, "written": "", "text": "ho"}, NOW)
        self.assertEqual(saved["written"], "2026-12-25 22:15")
        with self.assertRaises(ValueError):
            self.diary.save(DAY, {**saved, "written": "now\nrating: 1"}, NOW)
        self.path.write_text("---\nwritten: teatime\n---\nhi\n")
        self.assertEqual(self.diary.save(DAY, self.diary.read(DAY), NOW)["written"], "teatime")


class ServerTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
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

    def test_offline(self):
        write = {"X-Aboleth": "1"}
        for path in ("/", "/app.js", "/day.js", "/merge.js"):
            self.assertEqual(self.call(path)[0], 200)
        status, headers, body = self.call("/sw.js")
        self.assertRegex(body.decode(), r'^const VERSION = "[0-9a-f]{16}";\nconst PAGE = \["/", ')
        self.assertIn("javascript", headers["Content-Type"])
        self.assertEqual(self.call("/api/offline")[0], 401)
        cookie = {"Cookie": self.call("/api/login", {"password": "secret"}, **write)[1]["Set-Cookie"].split(";")[0]}
        today = date.today()
        self.call("/api/entry", entry(day=f"{today}", text="hi", written=f"{today} 01:00"), **write, **cookie)
        self.call("/api/entry", entry(day=f"{today - timedelta(days=60)}", text="old"), **write, **cookie)
        (self.root / f"{today:%Y/%m/%d}" / "music.md").write_text("- 14:02 Song\n")
        month = json.loads(self.call("/api/offline", **cookie)[2])
        self.assertEqual(month["facts"][f"{today}"], [{"name": "music", "fields": {}, "lines": ["14:02 Song"]}])
        self.assertEqual(json.loads(self.call(f"/api/facts?day={today}", **cookie)[2]), month["facts"][f"{today}"])
        self.assertEqual(self.call(f"/api/facts?day={today}")[0], 401)
        self.assertEqual([e["text"] for e in month["entries"]], ["hi"])
        self.assertEqual(self.call("/api/slept", {"slept": True, "at": "2026-12-20 03:10"}, **write, **cookie)[0], 200)
        self.assertIn("2026-12-20 03:10", (self.root / "2026/12/20/day.md").read_text())
        self.assertEqual(self.call("/api/slept", {"slept": True, "at": "x"}, **write, **cookie)[0], 400)

    def test_page_files_are_versioned(self):
        version = re.search(r'VERSION = "(\w+)"', self.call("/worker")[2].decode())[1]
        for page in ("/", "/login"):
            wanted = re.findall(r'(?:href|src)="(/[^"]+)"', self.call(page)[2].decode())
            self.assertGreater(len(wanted), 2)
            for address in wanted:
                self.assertTrue(address.endswith(f"?v={version}"), address)
                self.assertEqual(self.call(address)[0], 200)
        self.assertIn(f'"/app.js?v={version}"', self.call("/worker")[2].decode())
        self.assertEqual(self.call("/app.js?v=old")[0], 404)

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
