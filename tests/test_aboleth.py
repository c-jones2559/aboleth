import json
import os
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
from achievements import SECTION_OF, TRACKS, achievements  # noqa: E402
from server import make_handler  # noqa: E402
from stats import Stats, period  # noqa: E402
from status import Status  # noqa: E402
from store import Conflict, Diary, civil_dawn, find_line  # noqa: E402
from timeline import Timeline  # noqa: E402
from trends import trends, trends_of  # noqa: E402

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

    def test_deleted_text_is_kept_for_a_day(self):
        def write(text, by, hours):
            version = self.diary.read(DAY)["version"]
            self.diary.save(DAY, entry(version=version, text=text, by=by), NOW + timedelta(hours=hours))

        def found(by, hours):
            return [edit["text"] for edit in self.diary.edits(DAY, by, (NOW + timedelta(hours=hours)).timestamp())]

        for text in ("Went", "Went to\nthe beach 😀", "Went to", ""):
            write(text, "phone", 1)
        write("Something else", "laptop", 2)
        write("Something new", "phone", 3)
        self.assertEqual(found("laptop", 4), ["Went to\nthe beach 😀", "Something else"])
        self.assertEqual(found("phone", 4), [])
        self.assertEqual(found("", 26.5), ["Something else"])
        path = self.root / ".aboleth/edits/2026-12-25.jsonl"
        self.assertEqual(len(path.read_text().splitlines()), 6)
        with path.open("a") as file:
            file.write('{"at": 1\n')  # cut short by a crash
        write("Last", "phone", 26.5)
        self.assertEqual(found("", 26.5), ["Something else", "Something new"])
        self.assertEqual(len(path.read_text().splitlines()), 2)
        os.utime(path, (0, 0))
        self.diary.save(DAY + timedelta(days=1), entry(text="Next"), NOW)
        self.assertFalse(path.exists())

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
        self.assertEqual(self.diary.catalogue("people")["Alexandra"], {"days": 1, "last": "2026-12-25", "latest": ["2026-12-25"]})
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
        self.assertEqual(self.diary.catalogue("places"), {"chess": {"days": 1, "last": "2026-12-25", "latest": ["2026-12-25"]}})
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
        after = self.arrange("move_group", "Places", {"by": -1})
        self.assertEqual([g[0] for g in after], ["People", "Goals", "Places", "Fun"])
        self.arrange("move_group", "Places", {"by": -1})  # already first, since people come before activities
        after = self.arrange("move_group", "Places", {"by": 1})
        self.assertEqual([g[0] for g in after], ["People", "Goals", "Fun", "Places"])
        after = self.arrange("nest_group", "Fun", {"into": "Places"})
        self.assertEqual(after[-1], ["Places", "home", "Fun/walk", "Fun/chess"])
        self.assertEqual(self.diary.read(DAY)["activities"]["places"], ["walk"])
        after = self.arrange("nest_group", "People", {"into": ""}, section="Choir")
        self.assertEqual(after[:2], [["People", "alex"], ["Choir", "sam", "kim"]])
        self.assertEqual(self.diary.read(DAY)["activities"], {"choir": ["sam"], "places": ["walk"]})
        self.assertTrue(self.diary.activities_path.read_text().startswith("# mine\n\n## People\n- alex\n\n## Choir\n"))
        for op, group, item in (("rename_group", "Goals", {"name": "x"}), ("rename_group", "Choir", {"name": "people"}),
                                ("rename_group", "Choir", {"name": "Rating"}), ("rename_group", "Choir", {"name": " "}),
                                ("nest_group", "Places", {"into": "People"}),
                                ("nest_group", "People", {"into": "Choir"}), ("nest_group", "Choir", {"into": "Goals"})):
            before = self.diary.activities_path.read_text()
            with self.assertRaises(ValueError):
                self.arrange(op, group, item)
            self.assertEqual(self.diary.activities_path.read_text(), before)

    def test_what_was_picked(self):
        self.diary.activities_path.write_text("## Folk (aka People)\n- alex (aka Al)\n- kim\n\n## Games\n- chess\n")
        for day, people in (("2021/03/01", "[al, Robin]"), ("2021/03/02", "[robin, ROBIN, alex]"), ("2026/12/01", "[Kim]")):
            folder = self.root / day
            folder.mkdir(parents=True)
            (folder / "entry.md").write_text(f"---\npeople: {people}\n---\n")
        expected = {"alex": {"days": 2, "last": "2021-03-02", "latest": ["2021-03-01", "2021-03-02"]},
                    "ROBIN": {"days": 2, "last": "2021-03-02", "latest": ["2021-03-01", "2021-03-02"]},
                    "kim": {"days": 1, "last": "2026-12-01", "latest": ["2026-12-01"]}}
        self.assertEqual(self.diary.catalogues(["folk", "games"]), {"folk": expected, "games": {}})
        # Changed, new and deleted files are noticed.
        (self.root / "2021/03/02/entry.md").write_text("---\npeople: [kim]\n---\n")
        (self.root / "2026/12/01/entry.md").unlink()
        self.assertEqual(self.diary.catalogue("folk"), {
            "alex": {"days": 1, "last": "2021-03-01", "latest": ["2021-03-01"]},
            "Robin": {"days": 1, "last": "2021-03-01", "latest": ["2021-03-01"]},
            "kim": {"days": 1, "last": "2021-03-02", "latest": ["2021-03-02"]}})

    def test_memories(self):
        def log(day, **changes):
            self.diary.save(date.fromisoformat(day), entry(**changes), NOW)

        self.assertEqual(self.diary.memories(DAY), [])
        log("2021-12-25", text="one\n\ntwo " + "x" * 500, rating="8")
        log("2023-12-25", song="tune", activities={"activities": ["walk", "film"]})
        log("2024-12-25", rating="6")
        log("2024-12-24", text="the day before")
        log("2026-12-25", text="today")
        log("2027-12-25", text="later")
        (self.root / "2025/12/25").mkdir(parents=True)
        (self.root / "2025/12/25/music.md").write_text("- 14:02 Song\n")
        found = self.diary.memories(DAY)
        self.assertEqual(found[:2], [{"day": "2024-12-25", "rating": "6", "text": ""},
                                     {"day": "2023-12-25", "rating": "", "text": "walk, film"}])
        self.assertEqual(len(found), 3)
        self.assertEqual((found[2]["text"][:9], len(found[2]["text"])), ("one two x", 200))
        log("2024-02-29", text="leap")
        self.assertEqual([m["text"] for m in self.diary.memories(date(2028, 2, 29))], ["leap"])
        self.assertEqual(self.diary.memories(date(2027, 2, 28)), [])

    def test_entry_time(self):
        saved = self.diary.save(DAY, entry(text="hi", written="2026-12-25 22:15"), NOW)
        self.assertEqual(saved["written"], "2026-12-25 22:15")
        saved = self.diary.save(DAY, {**saved, "written": "", "text": "ho"}, NOW)
        self.assertEqual(saved["written"], "2026-12-25 22:15")
        with self.assertRaises(ValueError):
            self.diary.save(DAY, {**saved, "written": "now\nrating: 1"}, NOW)
        self.path.write_text("---\nwritten: teatime\n---\nhi\n")
        self.assertEqual(self.diary.save(DAY, self.diary.read(DAY), NOW)["written"], "teatime")


class FolderTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.diary = Diary(self.root)
        self.stats = Stats(self.diary)

    def put(self, day, name, text):
        folder = self.root / day.replace("-", "/")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}.md").write_text(text)

    def log(self, day, **changes):
        self.diary.save(date.fromisoformat(day), entry(**changes), NOW)


class AnnotationsTest(unittest.TestCase):
    CAFE = "12:31 £4.50 Some Cafe (eating out)"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.diary = Diary(temp.name)
        self.folder = self.diary.folder(DAY)
        self.folder.mkdir(parents=True)
        self.spend(self.CAFE, "18:02 £20.00 Big Shop (groceries)")

    def spend(self, *lines):
        (self.folder / "spending.md").write_text("---\nspent_gbp: 1\n---\n\n" + "".join(f"- {line}\n" for line in lines))

    def note(self, text, was="", item=CAFE):
        return self.diary.annotate(DAY, "spending", item, was, text)

    def texts(self):
        return [(note["line"], note["text"]) for note in self.diary.annotations(DAY)]

    def test_round_trip(self):
        tricky = "for Sam's cake\n\n- one\n## two\n> three\n---"
        self.assertEqual(self.note(tricky), [{"source": "spending", "item": self.CAFE, "line": self.CAFE, "text": tricky}])
        self.note("weekly shop", item="18:02 £20.00 Big Shop (groceries)")
        self.assertEqual(self.texts(), [(self.CAFE, tricky), ("18:02 £20.00 Big Shop (groceries)", "weekly shop")])
        self.assertEqual([file["name"] for file in self.diary.facts(DAY)], ["spending"])
        self.note("", tricky)
        self.note("", "weekly shop", "18:02 £20.00 Big Shop (groceries)")
        self.assertFalse((self.folder / "annotations.md").exists())

    def test_follows_a_line_that_changes(self):
        self.note("cake")
        tipped = "12:31 £5.50 Some Cafe (general)"
        self.spend("12:31 £80.00 Garage (transport)", tipped)
        self.assertEqual(self.texts(), [(tipped, "cake")])
        self.spend("12:31 £80.00 Garage (transport)")
        self.assertEqual(self.texts(), [(self.CAFE, "cake")])  # gone, but the note is kept
        self.assertEqual(find_line("general: 2 messages", ["general: 9 messages"]), "general: 9 messages")
        self.assertIsNone(find_line("all day: Sam's birthday", ["all day: Tom's birthday"]))

    def test_changed_in_two_places(self):
        self.note("cake")
        self.assertEqual(self.note("cake")[0]["text"], "cake")  # the answer got lost, so it was sent again
        self.assertEqual(self.note("for Sam")[0]["text"], "cake\nfor Sam")
        self.assertEqual(self.note("for Sam")[0]["text"], "cake\nfor Sam")
        self.assertEqual(self.note("", "cake")[0]["text"], "cake\nfor Sam")
        self.assertEqual(self.note("tea", "cake\nfor Sam")[0]["text"], "tea")

    def test_hand_edits_survive(self):
        path = self.folder / "annotations.md"
        path.write_text(f"---\nmood: odd\n---\n\nhello\n\n## spending\n- {self.CAFE}\n  cake\n")
        self.assertEqual(self.texts(), [(self.CAFE, "cake")])
        self.note("tea", "cake")
        self.assertEqual(path.read_text(), f"---\nmood: odd\n---\n\nhello\n\n## spending\n\n- {self.CAFE}\n  > tea\n")

    def test_refused(self):
        for bad in ({"item": "a\nb"}, {"item": " "}, {"text": "x" * 5001}, {"text": None}):
            with self.assertRaises(ValueError):
                self.note(**{"text": "x", **bad})


class StatsTest(FolderTest):
    def overview(self, span, day, today="2027-01-03"):
        return self.stats.overview(span, date.fromisoformat(day), date.fromisoformat(today))

    def test_periods(self):
        def words(span, day):
            return [d.isoformat() for d in period(span, date.fromisoformat(day))]
        self.assertEqual(words("week", "2027-01-01"), ["2026-12-28", "2027-01-03"])
        self.assertEqual(words("week", "2026-12-28"), ["2026-12-28", "2027-01-03"])
        self.assertEqual(words("month", "2028-02-10"), ["2028-02-01", "2028-02-29"])
        self.assertEqual(words("month", "2026-12-31"), ["2026-12-01", "2026-12-31"])
        self.assertEqual(words("year", "2026-05-05"), ["2026-01-01", "2026-12-31"])
        for span, day in (("decade", DAY), ("week", date.max), ("month", date.max)):
            with self.assertRaises(ValueError):
                period(span, day)

    def test_a_week_across_two_years(self):
        self.log("2026-12-27", rating="4")
        self.log("2026-12-28", rating="6", text="two words", activities={"people": ["alex"]})
        self.log("2027-01-02", rating="7.5", song="Night Song", activities={"people": ["alex", "sam"]})
        found = self.overview("week", "2027-01-01")
        self.assertEqual((found["from"], found["to"]), ("2026-12-28", "2027-01-03"))
        self.assertEqual(found["series"]["rating"], [6, None, None, None, None, 7.5, None])
        self.assertEqual((found["averages"]["rating"], found["before"]["rating"]), (6.75, 4))
        self.assertEqual((found["written"], found["days"], found["words"]), (2, 6, 2))  # today isn't written yet
        self.assertEqual([(g["key"], g["top"]) for g in found["groups"]], [("people", [["alex", 2, None], ["sam", 1, None]])])
        self.assertEqual(found["songs"], [["Night Song", 1]])

    def test_places(self):
        self.put("2026-12-28", "places", "---\nplaces: 2\ndistance_km: 4.5\n---\n\n- 06:00 to 09:00 Home (3h 00m)\n"
                 "- 10:00 to 11:10 Cafe (upstairs) (1h 10m)\n- 12:00 to 12:30 Unnamed place (30m)\n- 18:00 to 01:00 Home (7h 00m)\n")
        self.put("2026-12-29", "places", "---\nplaces: 1\n---\n\n- 06:00 to 09:00 Home (3h 00m)\n")
        found = self.overview("week", "2026-12-28")
        self.assertEqual(found["distance"], 4.5)
        self.assertEqual(found["places"]["top"], [["Home", 2], ["Cafe (upstairs)", 1]])

    def test_days_before_the_diary_dont_count_against_it(self):
        self.log("2026-12-26", rating="6")
        self.log("2026-12-27", rating="7")
        found = self.overview("year", "2026-01-01", today="2026-12-27")
        self.assertEqual((found["written"], found["days"]), (2, 2))
        self.assertEqual(len(found["series"]["rating"]), 361)
        self.assertIsNone(found["before"]["rating"])

    def test_nothing_there(self):
        for day in ("2026-12-01", "2030-01-01", "0001-01-01"):
            found = self.overview("month", day)
            self.assertEqual((found["written"], found["days"], found["averages"]["rating"]), (0, 0, None))

    def test_goals_count_carried_streaks_once(self):
        self.diary.activities_path.write_text(
            "## Goals\n- 📖 read (aka Reading) [3 days to 2026-12-23]\n- stretch\n- old (hidden)\n")
        self.log("2026-12-21", text="x")
        self.put("2026-12-23", "entry", "---\ngoals: [Reading]\n---\n")
        self.log("2026-12-24", activities={"goals": ["read"]})
        found = self.overview("week", "2026-12-24", today="2026-12-26")
        self.assertEqual(found["days"], 5)
        self.assertEqual(found["goals"], [["read", 4], ["stretch", 0]])

    def test_collected_files(self):
        self.put("2026-12-28", "sleep", "---\nslept: 7h 10m\n---\n\n- 00:40 to 08:05, 7h 10m\n")
        self.put("2026-12-29", "sleep", "---\nslept: 50m\n---\n")
        self.put("2026-12-28", "health", "---\nsteps: 8000\nresting_heart_rate: 58\n---\n\n- 14:10 Walk (52m, 4.10 km)\n")
        self.put("2026-12-28", "games", "---\nplayed: 1h 15m\n---\n\n- Portal 2 (1h 15m, between about 16:00 and 17:30)\n")
        self.put("2026-12-29", "games", "---\nplayed: 20m\n---\n\n- Portal 2 (20m, between about 16:00 and 17:30)\n")
        self.put("2026-12-28", "watching", "---\nwatched: 1h 42m\n---\n\n- 20:10 A Film (2008) (1h 42m)\n")
        self.put("2026-12-28", "music", "---\nplays: 3\n---\n\n- 14:02 Stand by Me by Ben\n- 14:05 Stand by Me by Ben\n- 15:00 One (5m) by Al\n")
        self.put("2026-12-28", "github", "---\ncommits: 1\n---\n\n- 13:02 example: Fix: the footer\n")
        self.put("2026-12-28", "files", "---\nfiles: 121\n---\n\n- 10:00 to 11:00 added 120 files in Photos\n- 12:00 changed a.md\n")
        self.put("2026-12-28", "calendar", "---\nevents: 2\n---\n\n- all day: Holiday\n- 18:00 to 19:00 Practice\n")
        found = self.overview("week", "2026-12-28")
        self.assertEqual(found["averages"], {"rating": None, "sleep": 240, "steps": 8000, "heart": 58})
        self.assertEqual(found["games"], {"total": 95, "top": [["Portal 2", 95]]})
        self.assertEqual(found["watching"], {"total": 102, "top": [["A Film (2008)", 102]]})
        self.assertEqual(found["music"], {"total": 3, "artists": [["Ben", 2], ["Al", 1]],
                                          "top": [["Stand by Me by Ben", 2], ["One (5m) by Al", 1]]})
        self.assertEqual(found["github"]["top"], [["example", 1]])
        self.assertEqual(found["workouts"]["top"], [["Walk", 1]])
        self.assertEqual((found["calendar"], found["reminders"], found["files"]), (2, 0, 121))

    def test_changes_show_up(self):
        self.put("2026-12-28", "entry", "---\nrating: 7/10\n---\n")
        self.assertIsNone(self.overview("week", "2026-12-28")["averages"]["rating"])
        self.put("2026-12-28", "entry", "---\nrating: 7\npeople: [al]\n---\n")
        self.assertEqual(self.overview("week", "2026-12-28")["averages"]["rating"], 7)
        self.diary.edit_activities("add", "People", "alex (aka Al)")  # renaming changes earlier days too
        self.assertEqual(self.overview("week", "2026-12-28")["groups"][0]["top"], [["alex", 1, None]])
        (self.root / "2026/12/28/entry.md").unlink()
        self.assertEqual(self.overview("week", "2026-12-28")["written"], 0)


class TrendsTest(unittest.TestCase):
    """Made-up diaries where we know what's linked to what."""

    LAST = date(2026, 12, 20)

    def trends(self, make_day, days=900, span="all", seed=1, thing=None, files=None):
        chance = random.Random(seed)
        with tempfile.TemporaryDirectory() as temp:
            diary = Diary(temp)
            names = sorted({f"thing {i}" for i in range(40)} | {"walk", "ill", "tea", "cake", "swim", "party"})
            diary.activities_path.write_text("## Activities\n" + "".join(f"- {n}\n" for n in names))
            for n in range(days):
                day = self.LAST - timedelta(days=days - 1 - n)
                rating, ticks, weather = make_day(chance, n)
                folder = diary.folder(day)
                folder.mkdir(parents=True)
                (folder / "entry.md").write_text(
                    f"---\nrating: {min(10, max(1, round(rating)))}\nactivities: [{', '.join(sorted(ticks))}]\n---\n")
                (folder / "weather.md").write_text(f"---\nweather: {weather[0]}\nhigh_c: {weather[1]}\n---\n")
                for name, text in (files(n) if files else {}).items():
                    (folder / f"{name}.md").write_text(text)
            if thing:
                key, name = thing if isinstance(thing, tuple) else ("activities", thing)
                return trends_of(Stats(diary), span, self.LAST, key, name)
            return trends(Stats(diary), span, self.LAST)

    @staticmethod
    def noise(chance, n):
        ticks = {f"thing {i}" for i in range(40) if chance.random() < 0.2}
        return chance.gauss(6, 1.5), ticks, (chance.choice(["clear", "heavy rain"]), chance.randint(-5, 30))

    @staticmethod
    def discord(n):
        """Someone on every third day, someone else on every fifth, from day 100 on."""
        chats = [("Friend A", 12)] * (n % 3 == 0) + [("Friend B", 3)] * (n % 5 == 0)
        if n < 100 or not chats:
            return {}
        lines = "".join(f"- 12:31 to 14:02 {name}: {sent} messages\n" for name, sent in chats)
        return {"discord": f"---\nmessages: {sum(sent for _, sent in chats)}\n---\n\n{lines}"}

    def test_how_ratings_are_spread(self):
        found = self.trends(lambda chance, n: (3 + n % 3, set(), ("clear", 10)), days=100)
        self.assertEqual(found["spread"], [(3, 34), (4, 33), (5, 33)])

    def test_each_topic_is_compared(self):
        def day(chance, n):
            rating, ticks, weather = self.noise(chance, n)
            return rating - 1.5 * (n >= 100 and n % 3 == 0), ticks, weather
        found = self.trends(day, files=lambda n: {"whatsapp": text for text in self.discord(n).values()})["topics"]
        self.assertEqual([row["name"] for row in found["whatsapp"]["worse"]], ["Friend A"])
        self.assertTrue(found["whatsapp"]["charts"]["whatsapp_messages"]["clear"])
        self.assertIsNone(found["discord"]["from"])
        found = self.trends(day, files=self.discord)["topics"]
        self.assertEqual([row["name"] for row in found["discord"]["worse"]], ["Friend A"])
        self.assertEqual(found["discord"]["better"], [])
        self.assertTrue(found["discord"]["charts"]["messages"]["clear"])
        self.assertEqual(found["discord"]["from"], str(self.LAST - timedelta(days=799)))
        self.assertIsNone(found["spending"]["from"])
        friend = self.trends(day, files=self.discord, thing=("@chats", "Friend A"))
        self.assertTrue(friend["same"]["clear"])
        # The days before Discord was collected aren't days without a message.
        self.assertLess(friend["same"]["days"] + friend["same"]["others"], 820)

    def test_a_new_source_says_how_little_there_is(self):
        found = self.trends(self.noise, files=lambda n: self.discord(n) if n > 885 else {})["topics"]["discord"]
        self.assertLess(found["rated"], 30)
        self.assertGreater(found["from"], str(self.LAST - timedelta(days=16)))
        self.assertEqual((found["better"], found["worse"]), ([], []))

    def test_real_links_are_found(self):
        def day(chance, n):
            rating, ticks, weather = self.noise(chance, n)
            for name, odds, worth in (("walk", 0.4, 1.2), ("ill", 0.08, -2.5)):
                if chance.random() < odds:
                    ticks.add(name)
                    rating += worth
            if chance.random() < 0.3:
                ticks.add("tea")
                if chance.random() < 0.7:
                    ticks.add("cake")
            if weather[0] == "clear" and chance.random() < 0.3:
                ticks.add("swim")
            return rating, ticks, weather
        found = self.trends(day)
        walk = next(row for row in found["topics"]["doing"]["better"] if row["name"] == "walk")
        self.assertAlmostEqual(walk["rated"] - walk["usual"], 1.2, delta=0.4)  # about three standard errors
        self.assertGreater(walk["days"], 300)
        self.assertEqual(found["topics"]["doing"]["worse"][0]["name"], "ill")
        self.assertEqual({found["together"][0]["a"][1], found["together"][0]["b"][1]}, {"tea", "cake"})
        self.assertIn(("clear", "swim"), [(row["sky"], row["name"]) for row in found["weather"]])

    def test_luck_is_left_out(self):
        rows = [self.trends(self.noise, seed=seed) for seed in range(3)]
        for found in rows:
            found.update({kind: [row for topic in found["topics"].values() for row in topic[kind]] for kind in ("better", "worse")})
        for kind in ("better", "worse", "after", "groups", "together", "apart", "weather"):
            self.assertLessEqual(sum(len(found[kind]) for found in rows), 1, kind)

    def test_a_better_year_doesnt_flatter_what_was_in_it(self):
        def day(chance, n):
            rating, ticks, weather = self.noise(chance, n)
            if chance.random() < (0.7 if n > 450 else 0.1):
                ticks.add("party")
            return rating + (2 if n > 450 else -1), ticks, weather
        found = self.trends(day)
        self.assertNotIn("party", [row["name"] for row in found["topics"]["doing"]["better"]])

    def test_the_day_after(self):
        state = {"party": False}

        def day(chance, n):
            rating, ticks, weather = self.noise(chance, n)
            rating -= 2 if state["party"] else 0
            state["party"] = chance.random() < 0.2
            return rating, ticks | ({"party"} if state["party"] else set()), weather
        found = self.trends(day)
        self.assertEqual([row["name"] for row in found["after"]], ["party"])
        self.assertLess(found["after"][0]["rated"], found["after"][0]["usual"])

    def test_groups(self):
        def day(chance, n):
            rating, ticks, weather = self.noise(chance, n)
            ticks |= {name for name in ("walk", "tea", "cake", "swim") if chance.random() < 0.05}
            if chance.random() < 0.15:  # four that go out together, though not all of them every time
                gang = {name for name in ("walk", "tea", "cake", "swim") if chance.random() < 0.85}
                ticks |= gang
                rating += 2 if len(gang) == 4 else 0
            return rating, ticks, weather
        found = self.trends(day)["groups"]
        self.assertEqual([{name for _, name in row["group"]} for row in found], [{"walk", "tea", "cake", "swim"}])
        self.assertGreater(found[0]["days"], 40)
        self.assertLess(found[0]["luck"], 5)
        self.assertTrue(found[0]["rating"]["clear"])
        self.assertGreater(found[0]["rating"]["rated"], found[0]["rating"]["usual"])
        self.assertEqual(len(self.trends(day, thing="tea")["groups"]), 1)
        self.assertEqual(self.trends(day, thing="thing 1")["groups"], [])

    def test_a_big_group_is_shown_whole(self):
        gang = [f"thing {i}" for i in range(8)]

        def day(chance, n):
            rating, _, weather = self.noise(chance, n)
            ticks = {f"thing {i}" for i in range(8, 40) if chance.random() < 0.2}
            ticks |= {name for name in gang if chance.random() < 0.05}
            if chance.random() < 0.2:
                ticks |= {name for name in gang if chance.random() < 0.85}
            return rating, ticks, weather
        for seed in range(3):
            found = self.trends(day, seed=seed)["groups"]
            self.assertEqual([{name for _, name in row["group"]} for row in found], [set(gang)])

    def test_things_linked_through_another_are_not_a_group(self):
        def day(chance, n):
            rating, ticks, weather = self.noise(chance, n)
            party = chance.random() < 0.3
            ticks |= {"party"} if party else set()
            ticks |= {name for name in ("tea", "cake") if chance.random() < (0.5 if party else 0.1)}
            return rating, ticks, weather
        for seed in range(3):
            found = self.trends(day, seed=seed)
            self.assertTrue(found["together"])
            self.assertEqual(found["groups"], [])

    def test_just_one_thing(self):
        def day(chance, n):
            rating, ticks, weather = self.noise(chance, n)
            weekend = (self.LAST - timedelta(days=899 - n)).weekday() >= 5
            if chance.random() < (0.8 if weekend else 0.2):
                ticks.add("walk")
                rating += 1.5
                if chance.random() < 0.6:
                    ticks.add("cake")
            if n > 890:
                ticks.add("swim")
            return rating, ticks, weather
        found = self.trends(day, thing="walk")
        self.assertTrue(found["same"]["clear"])
        self.assertAlmostEqual(found["same"]["rated"] - found["same"]["usual"], 1.5, delta=0.4)
        self.assertEqual([row["b"][1] for row in found["together"]], ["cake"])
        self.assertTrue(found["charts"]["weekday"]["clear"])
        shares = {name: part for name, _, part in found["charts"]["weekday"]["bars"]}
        self.assertGreater(shares["Sat"], 0.6)
        self.assertLess(shares["Tue"], 0.35)
        self.assertEqual(sum(n for _, n, _ in found["often"]), found["days"])
        self.assertEqual(self.trends(day, thing="cake")["together"][0]["b"][1], "walk")

        few = self.trends(day, thing="swim")
        self.assertEqual((few["days"], few["same"], few["charts"]), (9, None, {}))
        self.assertEqual(self.trends(day, thing="nothing")["days"], 0)
        self.assertEqual(self.trends(day, days=0, thing="walk")["days"], 0)

    def test_one_thing_with_no_links(self):
        looks = [self.trends(self.noise, seed=seed, thing=f"thing {seed}") for seed in range(6)]
        clear = [chart["clear"] for found in looks for chart in found["charts"].values()]
        self.assertGreater(len(clear), 20)
        self.assertLessEqual(sum(clear), 2)
        self.assertLessEqual(sum(found[when]["clear"] for found in looks for when in ("same", "after")), 1)

    def test_too_little_to_go_on(self):
        for days in (0, 1, 3, 20):
            for span in ("all", "year", "season"):
                found = self.trends(self.noise, days=days, span=span)
                self.assertEqual(found["rated"], days)
                self.assertFalse(any(t["better"] for t in found.get("topics", {}).values()) or found.get("together"))


class AchievementsTest(FolderTest):
    def test_everything_has_a_heading(self):
        self.assertEqual(sorted(SECTION_OF), sorted(TRACKS))

    def tracks(self, today):
        return {t["id"]: t for t in achievements(self.stats, date.fromisoformat(today))}

    def test_a_streak_keeps_what_it_earned(self):
        for n in (*range(1, 9), 10, 11):
            self.log(f"2026-12-{n:02}", text="two words", rating="10" if n == 4 else "5")
        streak = self.tracks("2026-12-12")["streak"]
        self.assertEqual((streak["value"], streak["now"], streak["next"]), (8, 2, 14))
        self.assertEqual(streak["reached"], [[3, "2026-12-03"], [7, "2026-12-07"]])
        self.assertEqual((streak["section"], streak["ahead"][:2]), ("Streaks", [14, 30]))
        found = self.tracks("2026-12-13")
        self.assertEqual(found["streak"]["now"], 0)
        self.assertEqual(found["written"]["reached"], [[1, "2026-12-01"], [10, "2026-12-11"]])
        self.assertEqual((found["words"]["value"], found["perfect"]["reached"]), (20, [[1, "2026-12-04"]]))
        self.log("2026-12-09", text="filled in later")
        self.assertEqual(self.tracks("2026-12-12")["streak"]["value"], 11)

    def test_a_thousand_days(self):
        first = date(2024, 1, 1)
        for n in range(1000):
            self.put((first + timedelta(days=n)).isoformat(), "entry", "hello\n")
        last = (first + timedelta(days=999)).isoformat()
        self.assertEqual(self.tracks(last)["streak"]["reached"][-1], [1000, last])

    def test_goal_streaks_match_the_log(self):
        (self.root / "activities.md").write_text(
            "## Goals\n- 📖 read [5 days to 2026-12-05]\n- run\n- old (hidden)\n")
        self.log("2026-12-05", activities={"goals": ["read"]})
        self.log("2026-12-06", activities={"goals": ["read", "run"]})
        self.log("2026-12-07", activities={"goals": ["read"]})
        found = self.tracks("2026-12-08")
        self.assertEqual(found["goal read"]["reached"], [[3, "2026-12-03"], [7, "2026-12-07"]])
        self.assertEqual(found["goal read"]["now"], self.diary.streaks(date(2026, 12, 8))["read"])
        self.assertEqual((found["goal run"]["value"], found["goal run"]["now"]), (1, 0))
        self.assertNotIn("goal old", found)

    def test_collected(self):
        self.put("2026-01-01", "games", "- Chess (40m)\n")
        self.put("2026-01-02", "games", "- Chess (30m)\n")
        self.put("2026-01-02", "health", "---\nsteps: 12000\n---\n")
        self.put("2026-01-09", "health", "---\nsteps: 90000\n---\n")
        found = self.tracks("2026-01-05")
        self.assertEqual((found["games"]["value"], found["games"]["reached"]), (1, [[1, "2026-01-02"]]))
        self.assertEqual(found["best"]["value"], 12000)
        self.assertNotIn("music", found)

    def test_nothing_there(self):
        self.assertEqual([t["value"] for t in self.tracks("2026-01-05").values()], [0])


class LifeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.diary = Diary(self.root)
        self.timeline = Timeline(self.root)
        self.path = self.root / "timeline.md"

    def write(self, day, name, text):
        self.diary.folder(day).mkdir(parents=True, exist_ok=True)
        (self.diary.folder(day) / f"{name}.md").write_text(text)

    def rows(self, day=DAY, today=date(2027, 6, 1), collector=None):
        return dict(Status(Stats(self.diary), collector).rows(day, today))

    def test_timeline_file(self):
        self.assertEqual(self.timeline.read(), {"born": "", "unread": [], "asks": [], "periods": []})
        self.timeline.add("2024-06", "now", "Living", "flat: top floor")
        self.timeline.set_born("2000-01-31")
        self.assertEqual(self.path.read_text(),
                         "# Life timeline\n\nBorn: 2000-01-31\n\n- 2024-06 to now: Living: flat: top floor\n")
        self.path.write_text(self.path.read_text() + "a note\n- 2024-13: Doing: x\n2023 to now: Doing: work\n")
        read = self.timeline.read()
        self.assertEqual(read["unread"], ["- 2024-13: Doing: x"])
        self.assertEqual([(p["from"], p["to"], p["kind"], p["text"]) for p in read["periods"]],
                         [("2023", "now", "Doing", "work"), ("2024-06", "now", "Living", "flat: top floor")])
        self.timeline.add("2025-01-05", "now", "Living", "house", ends=read["periods"][1]["line"])
        self.timeline.change("2023 to now: Doing: work", "2023", "2024", "Doing", "job")
        self.timeline.set_born("")
        self.assertEqual(self.path.read_text(), "# Life timeline\n\n\n- 2024-06 to 2025-01-05: Living: flat: top floor\n"
                         "a note\n- 2024-13: Doing: x\n- 2023 to 2024: Doing: job\n- 2025-01-05 to now: Living: house\n")
        self.timeline.remove("- 2023 to 2024: Doing: job")
        before = self.path.read_text()
        for bad in (("2024-02-30", "now", "a", "b"), ("2024", "2023", "a", "b"), ("2024", "now", "a:b", "c"),
                    ("2024", "now", "a", " "), ("", "now", "a", "b")):
            with self.assertRaises(ValueError):
                self.timeline.add(*bad)
        with self.assertRaises(ValueError):
            self.timeline.remove("a note")
        self.assertEqual(self.path.read_text(), before)

    def test_nothing_to_say(self):
        self.assertEqual(Status(Stats(self.diary)).markdown(DAY, DAY), "")

    def test_status(self):
        self.path.write_text("Born: 2000-12-26\n- 2026-09 to now: Living: flat\n- 2024 to 2026-12: Doing: course\n"
                             "- 2027-02 to now: Living: house\n- 2026-12-25: Milestone: a swim\n")
        self.diary.edit_activities("add_group", "Places")
        for n in range(-45, 20):
            day = DAY + timedelta(days=n)
            self.diary.save(day, entry(rating="8" if n > -30 else "5", activities={
                "people": ["alex"] if n % 2 else ["sam"], "places": ["park", "shop"]}), NOW)
            self.write(day, "calendar", "- 18:00 to 19:00 Practice\n" + ("- all day: Trip\n" if n in (9, 10) else ""))
            self.write(day, "games", "- Tetris (1h 0m, between about 18:00 and 19:00)\n")
            self.write(day, "music", "- 14:02 Song by Band\n")
            if n < 0:
                self.write(day, "places", "- 20:00 to 23:00 12 High Street (3h 0m)\n")
        self.assertEqual(self.rows()["That day"], "park and shop")
        self.write(DAY, "places", "- 06:00 to 10:00 12 High Street (4h 0m)\n- 10:30 to 11:00 Unnamed place (30m)\n"
                                  "- 11:30 to 12:00 Cafe (big) (30m)\n- 18:10 to 23:00 12 High Street (4h 50m)\n")
        self.write(DAY, "weather", "---\nweather: light rain\nhigh_c: 4.4\nlow_c: -1.2\n---\n")
        self.write(DAY, "sleep", "---\nslept: 6h 10m\n---\n")
        self.write(DAY, "health", "---\nsteps: 4200\n---\n")
        self.assertEqual(Status(Stats(self.diary)).markdown(DAY, date(2027, 6, 1)), """\
## Where life was
- **Age:** 25
- **Living:** flat, since September
- **Doing:** course, until December
- **Milestone:** a swim
- **That day:** Home and Cafe (big). Home by 18:10
- **Weather:** −1° to 4°, light rain
- **Around then:** mostly seeing alex and sam
- **Into:** Tetris (28 hours), Band (28 plays) in four weeks
- **Mood lately:** 8.0 average, up from 5.0 the month before
- **Body:** 6h 10m sleep, 4,200 steps
- **Next up:** Trip in 9 days; house (living) in February""")
        self.assertEqual(self.rows(DAY + timedelta(days=1))["Age"], "26, today")

    def test_days_ahead(self):
        class Collector:
            def coming(self, today):
                return {today + timedelta(days=1): ["Practice"], today + timedelta(days=3): ["Party"]}
        self.write(DAY, "calendar", "- 18:00 to 19:00 Practice\n")
        self.assertEqual(self.rows(today=DAY, collector=Collector())["Next up"], "Party in 3 days")
        self.assertEqual(self.rows(DAY + timedelta(days=2), DAY, Collector()), {"Next up": "Party tomorrow"})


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

    def test_timeline(self):
        write = {"X-Aboleth": "1"}
        self.assertEqual(self.call("/api/timeline")[0], 401)
        write["Cookie"] = self.call("/api/login", {"password": "secret"}, **write)[1]["Set-Cookie"].split(";")[0]
        period = {"op": "add", "from": "2023-09", "to": "now", "kind": "Living", "text": "flat"}
        self.assertEqual(self.call("/api/timeline", period, **write)[0], 200)
        self.assertEqual(self.call("/api/timeline", {**period, "from": "soon"}, **write)[0], 400)
        self.assertEqual(self.call("/api/timeline", {"op": "born", "born": "2000-01-31"}, **write)[0], 200)
        rows = json.loads(self.call("/api/facts?day=2024-01-30", **write)[2])[-1]["rows"]
        self.assertEqual(rows, [["Age", "23"], ["Living", "flat, since September"]])

    def test_annotations(self):
        write = {"X-Aboleth": "1"}
        note = {"day": f"{DAY}", "source": "music", "item": "14:02 Song", "was": "", "text": "on the bus"}
        self.assertEqual(self.call("/api/annotations", note, **write)[0], 401)
        write["Cookie"] = self.call("/api/login", {"password": "secret"}, **write)[1]["Set-Cookie"].split(";")[0]
        saved = json.loads(self.call("/api/annotations", note, **write)[2])
        self.assertEqual(saved, [{"source": "music", "item": "14:02 Song", "line": "14:02 Song", "text": "on the bus"}])
        files = json.loads(self.call(f"/api/facts?day={DAY}", **write)[2])
        self.assertIn({"name": ".annotations", "fields": {}, "lines": [], "annotations": saved}, files)
        self.assertEqual(self.call("/api/annotations", {**note, "item": ""}, **write)[0], 400)

    def test_offline(self):
        write = {"X-Aboleth": "1"}
        for path in ("/", "/app.js", "/day.js", "/overview.js", "/trends.js", "/merge.js"):
            self.assertEqual(self.call(path)[0], 200)
        status, headers, body = self.call("/sw.js")
        self.assertRegex(body.decode(), r'^const VERSION = "[0-9a-f]{16}";\nconst PAGE = \["/", ')
        self.assertNotIn(b"world.json", body)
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
        self.assertEqual(list(month["memories"])[:2], [f"{today - timedelta(days=1)}", f"{today}"])
        self.assertEqual(len(month["memories"]), 9)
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

    def test_page_files_are_public(self):
        """The offline script gives up on a new version if any file sends it to the sign-in page."""
        kept = json.loads(re.search(r"const PAGE = (.+);", self.call("/worker")[2].decode())[1])
        scripts = re.findall(r'<script src="([^"]+)"', self.call("/")[2].decode())
        self.assertLessEqual(set(scripts), set(kept))
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for address in kept:
            with self.subTest(address), opener.open(self.base + address) as response:
                self.assertEqual(response.url, self.base + address)  # not redirected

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
        self.assertEqual(self.call("/api/overview?span=week&day=2026-12-25")[0], 401)
        self.assertEqual(self.call("/api/overview?span=week&day=2026-12-25", **cookie)[0], 200)
        self.assertEqual(self.call("/api/trends?range=all")[0], 401)
        self.assertEqual(self.call("/api/trends?range=all", **cookie)[0], 200)
        self.assertEqual(self.call("/api/trends?range=ever", **cookie)[0], 400)
        self.assertEqual(self.call("/api/overview?span=week&day=9999-12-31", **cookie)[0], 400)
        self.assertEqual(self.call("/api/achievements")[0], 401)
        self.assertEqual(self.call("/api/achievements", **cookie)[0], 200)
        self.assertEqual(self.call("/../server.py", **cookie)[0], 404)
        self.assertEqual(self.call("/api/entry", entry(day="2026-12-25", text="hi"), **write, **cookie)[0], 200)
        self.assertEqual(self.call("/api/entry", entry(day="2026-12-25", text="x"), **write, **cookie)[0], 409)


if __name__ == "__main__":
    unittest.main()
