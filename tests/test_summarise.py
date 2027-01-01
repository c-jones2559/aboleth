import json
import os
import stat
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))
from chats import Chats  # noqa: E402
from collect import Collector  # noqa: E402
from discord_history import id_at  # noqa: E402
from standins import FILE, Register  # noqa: E402
from store import Diary, read_summary  # noqa: E402
from summarise import (ASKS, CHAT_LETTERS, SPANS, Declined, Limit, Summariser, Trouble, ask_claude, honest_quotes,  # noqa: E402
                       read_answer, shape_for, strange_figures)
from timeline import Timeline  # noqa: E402

TODAY = date(2026, 3, 20)  # a Friday


def answer_for(shape, text="You did things."):
    """What a well-behaved model would send back."""
    fields = {key: f"{key} here" for key in shape["properties"]}
    if "chapters" in fields:
        return {**fields, "chapters": [{"heading": "Spring", "text": text}]}
    return {**fields, "text": text}


class SummariseTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.diary = Diary(self.root)
        self.asked, self.said, self.trouble, self.models, self.material_of = [], [], {}, [], {}

    def ask(self, instructions, material, shape, model):
        if "periods" in shape["properties"]:
            return {"periods": []}, "made-up-model", {}  # the one look back for the life timeline
        first = material.split("\n")[1]
        self.asked.append(first)
        self.material = self.material_of[first] = material
        for word, error in self.trouble.items():
            if word in material:
                raise error
        self.models.append(model)
        return answer_for(shape), "made-up-model", {"tokens": 10}

    def put(self, day, name, text):
        folder = self.root / f"{day:%Y/%m/%d}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}.md").write_text(text)

    def log(self, day, text="Something.", rating=6, extra=""):
        self.put(day, "entry", f"---\nday: {day}\nupdated: x\nrating: {rating}\n{extra}---\n\n{text}\n")

    def night(self, today=TODAY, **options):
        self.asked.clear()
        Summariser(self.diary, self.ask, say=self.said.append).night(today, **options)
        return self.asked

    def test_a_day_and_back(self):
        day = TODAY - timedelta(days=1)
        self.log(day, "Swam.", extra="song: Night Song\n")
        self.put(day, "music", "---\nplays: 3\n---\n\n" + "- 14:02 One by Al\n" * 3)
        self.assertEqual(self.night(), ["Thursday 19 March 2026"])
        found = self.diary.summary("day", day)
        self.assertEqual((found["title"], found["model"], found["declined"]), ("title here", "made-up-model", False))
        self.assertEqual(found["paragraphs"], ["You did things."])
        self.assertEqual([name for name, _ in found["points"]], ["Highlight", "Low point", "Soundtrack", "Unusual"])
        self.assertIn(["Soundtrack", "Night Song; Al, 3 plays"], found["points"])
        self.assertIn("Swam.", self.material)
        self.assertNotIn("summary", [file["name"] for file in self.diary.facts(day)])
        self.assertEqual(self.night(), [])

    def test_notes_on_what_was_collected(self):
        day = TODAY - timedelta(days=1)
        self.log(day)
        self.put(day, "spending", "---\nspent_gbp: 4.50\n---\n\n- 12:31 £4.50 Some Cafe (eating out)\n")
        self.put(day, "discord", "---\nmessages: 2\n---\n\n- 12:31 robin: 2 messages\n")
        self.night()
        self.diary.annotate(day, "spending", "12:31 £4.50 Some Cafe (eating out)", "", "cake for Sam")
        self.diary.annotate(day, "discord", "12:31 robin: 2 messages", "", "that's my cousin")
        self.assertEqual(self.night(), ["Thursday 19 March 2026"])  # written again, since there's more to say
        self.assertIn('their note on "12:31 £4.50 Some Cafe (eating out)": cake for Sam', self.material)
        self.assertNotIn("cousin", self.material)

    def test_rewritten_only_when_it_should_be(self):
        near, far = TODAY - timedelta(days=2), TODAY - timedelta(days=60)
        for day in (near, far):
            self.log(day)
        self.assertEqual(len(self.night(old=5)), 2 + 2)  # and the old day's week and month
        path = self.diary.summary_path("day", far)
        for day in (near, far):  # saved again without a change, and something collected late
            self.put(day, "entry", (self.root / f"{day:%Y/%m/%d}/entry.md").read_text().replace("updated: x", "updated: y"))
            self.put(day, "sleep", "---\nslept: 7h 10m\n---\n")
        self.assertEqual(self.night(old=5), ["Wednesday 18 March 2026", "Monday 19 January 2026"])
        self.log(far, "Something else.")
        self.assertEqual(self.night(old=5), ["Monday 19 January 2026"])
        path.write_text(path.read_text() + "\nMine.\n")
        self.log(far, "Different again.")
        self.assertEqual(self.night(old=9), [  # the edited summary is left alone, and what's built on it isn't
            "The week from Monday 19 January 2026 to Sunday 25 January 2026", "January 2026"])
        self.assertIn("Mine.", path.read_text())

    def test_old_days_are_rationed_and_newest_first(self):
        days = [TODAY - timedelta(days=n) for n in range(30, 36)]
        for day in days:
            self.log(day)
        self.assertEqual(self.night(), [])
        self.assertEqual(self.night(old=2, tonight="a"), ["Wednesday 18 February 2026", "Tuesday 17 February 2026"])
        self.assertEqual(self.night(old=2, tonight="a"), [])
        self.assertEqual(len([a for a in self.night(old=2, tonight="b") if "week" not in a]), 2)

    def test_longer_ones_wait_for_their_days(self):
        first = date(2025, 12, 29)
        for n in range(7):
            self.log(first + timedelta(days=n), rating=n + 1)
        self.assertEqual(self.night(first + timedelta(days=6)), [f"{d:%A} {d.day} {d:%B %Y}" for d in
                         (first + timedelta(days=n) for n in range(6))] + ["December 2025", "2025"])
        self.assertEqual(self.models, ["sonnet"] * 6 + ["opus"] * 2)
        self.assertEqual(self.diary.summary("year", first)["paragraphs"], ["### Spring", "You did things."])
        self.assertEqual(self.night(first + timedelta(days=7))[1:],
                         ["The week from Monday 29 December 2025 to Sunday 4 January 2026"])
        self.assertTrue((self.root / "2026/weeks/2026-W01.md").is_file())
        self.assertIn("rated 7", self.material)
        self.assertIn("average rating out of 10: 4", self.material)

    def test_declined_is_not_asked_again(self):
        day = TODAY - timedelta(days=5)  # the Sunday before
        self.log(day, "Nope.")
        self.log(day - timedelta(days=1), "Fine.")
        self.trouble = {"Nope.": Declined()}
        self.assertEqual(len(self.night()), 3)  # both days, and their week
        self.assertNotIn("Nope", self.material)
        self.assertTrue(self.diary.summary("day", day)["declined"])
        self.log(day, "Nope. Still.")
        self.assertEqual(self.night(), [])

    def test_a_limit_stops_it_and_it_carries_on(self):
        for n in (1, 2, 3):
            self.log(TODAY - timedelta(days=n), f"Day {n}.")
        self.trouble = {"Day 2.": Limit("You've hit your session limit")}
        with self.assertRaises(Limit):
            self.night(tonight="a")
        self.assertEqual(len(self.asked), 2)
        self.trouble = {}
        self.assertEqual(self.night(tonight="a"), [])  # an hour later: not until tomorrow
        self.assertEqual(self.night(tonight="b"), ["Wednesday 18 March 2026", "Thursday 19 March 2026"])

    def test_trouble(self):
        for n in (1, 2, 3, 4):
            self.log(TODAY - timedelta(days=n), f"Day {n}.")
        self.trouble = {"Day": Trouble("no connection")}
        for _ in range(5):  # nothing works, so no day is to blame
            with self.assertRaises(Trouble):
                self.night()
            self.assertEqual(len(self.asked), 2)
        self.trouble = {"Day 3.": Trouble("odd")}
        self.assertEqual([len(self.night()) for _ in range(2)], [4, 1])
        for n in (5, 6, 7):  # each time something else works, it counts against the odd one
            self.log(TODAY - timedelta(days=1), f"Day 1 again {n}")
            self.night()
        self.assertEqual(self.night(), [])

    def test_what_is_unusual(self):
        start = TODAY - timedelta(days=100)
        for n in range(99):
            self.log(start + timedelta(days=n), rating=5, extra="people: [sam]\n" if n == 10 else "")
        self.log(TODAY - timedelta(days=1), rating=9, extra="people: [sam, alex]\n")
        text = Summariser(self.diary, self.ask).day_material(TODAY - timedelta(days=1), TODAY)
        self.assertIn("Rating out of 10: 9 (usually 5)", text)
        self.assertIn('first "sam" since 20 December 2025', text)
        self.assertIn('first time "alex" has been logged', text)
        self.assertIn("highest rating so far", text)

    def test_the_timeline_is_background(self):
        (self.root / "timeline.md").write_text("- 2025-09 to now: Living: a flat, Leeds\n- 2020 to 2021: Doing: old job\n")
        for n in (4, 5):
            self.log(TODAY - timedelta(days=n))
        summariser = Summariser(self.diary, self.ask)
        self.assertIn("Living: a flat, Leeds", summariser.day_material(TODAY - timedelta(days=5), TODAY))
        week = summariser.period_material("week", TODAY - timedelta(days=5), TODAY)
        self.assertIn("2025-09 to now: Living: a flat, Leeds", week)
        self.assertNotIn("old job", week)

    # the life timeline

    def change(self, what="started", kind="Living", text="flat, York", when="2026-03-18", ends=0, words="got the keys"):
        return {"what": what, "kind": kind, "text": text, "when": when, "ends": ends, "words": words}

    def learn(self, *changes, day=TODAY - timedelta(days=1), text="We moved in and got the keys."):
        """What's on the timeline after a night in which a day's entry was said to have these changes."""
        self.log(day, text)

        def ask(instructions, material, shape, model):
            self.material = material
            answer = answer_for(shape)
            if "changes" in answer:
                answer["changes"] = list(changes)
            return answer, "made-up-model", {}
        Summariser(self.diary, ask, say=self.said.append).night(TODAY)
        path = self.root / "timeline.md"
        return path.read_text().split("\n")[2:-1] if path.exists() else []

    def test_changes_go_on_the_timeline(self):
        self.assertEqual(self.learn(self.change(), self.change("milestone", text="passed a test", words="moved in")), [
            "- 2026-03-18 to now: Living: flat, York (added automatically)",
            "- 2026-03-18: Milestone: passed a test (added automatically)"])
        self.assertIn("nothing yet", self.material)
        self.assertRegex(self.said[-1], "2 changes to the life timeline$")
        self.assertNotIn("York", "".join(self.said))
        read = Timeline(self.root).read()
        self.assertEqual([(p["text"], p["auto"], p["day"]) for p in read["periods"]],
                         [("flat, York", True, "2026-03-19"), ("passed a test", True, "2026-03-19")])
        # The same day again, in other words.
        self.assertEqual(len(self.learn(self.change(text="a flat in York"), text="We got the keys at last.")), 2)
        # Its own lines can be ended.
        later = self.learn(self.change("ended", ends=1, when="2026-03-19", words="left the flat"), text="Keys back. I left the flat.")
        self.assertIn("- 2026-03-18 to 2026-03-19: Living: flat, York (added automatically)", later)

    def test_only_what_they_really_wrote_changes_the_timeline(self):
        for wrong in (self.change(words="bought a house"), self.change(words="keys"), self.change(when="2026-04-01"),
                      self.change(when="soon"), self.change(text=""), {}, "x"):
            self.assertEqual(self.learn(wrong), [])
        self.log(TODAY - timedelta(days=40), "We got the keys.")
        seen = []
        Summariser(self.diary, lambda i, m, shape, n: seen.append(shape) or (answer_for(shape), "", {}), say=self.said.append).night(TODAY, old=5)
        self.assertFalse(any("changes" in shape["properties"] for shape in seen))

    def test_their_own_lines_are_asked_about(self):
        mine = "- 2025-09 to now: Living: student house"
        (self.root / "timeline.md").write_text(f"# Life timeline\n\n{mine}\n- 2025-09 to now: Doing: a course\n")
        found = self.learn(self.change(), self.change("ended", "Doing", ends=2, words="moved in"))
        self.assertEqual(found, [mine, "- 2025-09 to now: Doing: a course", "- 2026-03-18 to now: Living: flat, York (added automatically)"])
        self.assertIn("1. since 2025-09: Living: student house", self.material)
        timeline = Timeline(self.root)
        self.assertEqual([(a["text"], a["end"]) for a in timeline.asks()], [("student house", "2026-03-18"), ("a course", "2026-03-18")])
        timeline.answer(mine, True)
        timeline.answer("- 2025-09 to now: Doing: a course", False)
        self.assertEqual((timeline.asks(), timeline.periods()[0].end), ([], "2026-03-18"))
        self.assertFalse(timeline.ended("- 2025-09 to now: Doing: a course", "2026-04-02"))
        self.assertTrue(timeline.ended("- 2025-09 to now: Doing: a course", "2026-07-02"))
        with self.assertRaises(ValueError):
            timeline.answer(mine, True)

    def test_what_they_remove_stays_away(self):
        timeline = Timeline(self.root)
        self.learn(self.change())
        timeline.remove("- 2026-03-18 to now: Living: flat, York (added automatically)")
        self.assertFalse(timeline.found("Living", "Flat, York", "2025-01"))
        self.assertFalse(timeline.found("Living", "the new flat", "2026-03"))
        self.learn(day=TODAY - timedelta(days=2))
        self.assertIn("Don't add these again:\n- 2026-03-18: Living: flat, York", self.material)

    def test_their_own_homes_win(self):
        (self.root / "timeline.md").write_text("- 2022-01 to 2023-01: Living: A\n- 2024-09 to now: Living: B\n")
        timeline = Timeline(self.root)
        self.assertFalse(timeline.found("Living", "C", "2022-06"))
        self.assertFalse(timeline.found("Living", "C", "2024-08-20"))
        self.assertTrue(timeline.found("Living", "C", "2023-04"))
        self.assertEqual([(p.text, p.end) for p in timeline.periods()], [("A", "2023-01"), ("C", "2024-09"), ("B", "now")])

    def test_looking_back_once(self):
        old, older = date(2025, 11, 5), date(2025, 10, 5)
        for day in (old, older):
            self.log(day)
        looks = []

        def ask(instructions, material, shape, model):
            if "periods" not in shape["properties"]:
                return answer_for(shape), "made-up-model", {}
            looks.append((material, model))
            return {"periods": [
                {"kind": "Doing", "text": "sixth form", "from": "2025-10", "to": "2025-11", "words": "You did things"},
                {"kind": "Milestone", "text": "a race", "from": "2025-11-05", "to": "now", "words": "You did things"},
                {"kind": "Doing", "text": "a guess", "from": "2025-10", "to": "now", "words": "never said this"}]}, "", {}
        for old_days in (1, 1, 1):
            Summariser(self.diary, ask, say=self.said.append).night(TODAY, old=old_days, tonight=f"{len(self.said)}")
        self.assertEqual(len(looks), 1)
        self.assertEqual(looks[0][1], "opus")
        self.assertLess(looks[0][0].index("October 2025"), looks[0][0].index("November 2025"))
        self.assertEqual((self.root / "timeline.md").read_text().split("\n")[2:-1], [
            "- 2025-10 to 2025-11: Doing: sixth form (added automatically)", "- 2025-11-05: Milestone: a race (added automatically)"])

    def weather(self, day, words="Rain", high=12.0, low=5.0):
        self.put(day, "weather", f"---\nday: {day}\nsource: Open-Meteo.com\nweather: {words}\nhigh_c: {high}\nlow_c: {low}\n---\n")

    def places(self, day, name="Library", km=4.0, start="09:00"):
        self.put(day, "places", f"---\nplaces: 1\ndistance_km: {km}\n---\n\n- {start} to 11:00 {name} (2h 00m)\n")

    def summariser(self):
        return Summariser(self.diary, self.ask, say=self.said.append)

    def changed(self):
        summariser = self.summariser()
        return {day: names for day in summariser.entries if (names := summariser.changed(day, TODAY))}

    def start(self):
        self.summariser()._note("mismatches", started="x")

    def test_only_real_changes_to_weather_and_places_count(self):
        days = [TODAY - timedelta(days=n) for n in range(30, 38)]
        for day in days:
            self.log(day)
            self.weather(day)
            self.places(day)
        self.night(old=20)
        self.assertEqual(self.changed(), {})
        self.weather(days[0], high=13.5)  # near enough
        self.places(days[1], km=4.6, start="09:02")
        self.put(days[2], "sleep", "---\nslept: 7h 10m\n---\n")  # changed, but isn't weather or places
        self.weather(days[3], words="Sunny")
        self.weather(days[4], low=-1.0)
        self.places(days[5], name="Museum")
        self.places(days[6], km=40.0)
        (self.root / f"{days[7]:%Y/%m/%d}/places.md").unlink()
        self.assertEqual(self.changed(), {days[3]: ["weather"], days[4]: ["weather"], days[5]: ["places"],
                                          days[6]: ["places"], days[7]: ["places"]})
        self.assertEqual(self.night(old=20), [f"{days[2]:%A} {days[2].day} {days[2]:%B %Y}"])  # the rest wait for a start

    def test_summaries_from_before_it_was_noted(self):
        same, changed, other = days = [TODAY - timedelta(days=n) for n in (30, 31, 32)]
        for day in days:
            self.log(day)
            self.weather(day)
        self.night(old=9)
        notes = self.root / ".aboleth/summaries.json"
        found = json.loads(notes.read_text())
        for note in found.values():
            for name in ("seen", "files"):
                note.pop(name, None)
        notes.write_text(json.dumps(found))
        hour_ago, hour_on = (datetime.now().timestamp() + n for n in (-3600, 3600))
        self.weather(changed, words="Sunny")
        self.put(other, "sleep", "---\nslept: 7h 10m\n---\n")
        for day, when in ((same, hour_on), (changed, hour_on), (other, hour_ago)):
            os.utime(self.root / f"{day:%Y/%m/%d}/weather.md", (when, when))
        self.assertEqual(self.changed(), {changed: ["weather"]})
        self.summariser().note_days()
        found = json.loads(notes.read_text())
        self.assertEqual([day for day in days if {"seen", "files"} <= found[f"day/{day}"].keys()], [same])
        self.assertEqual(self.changed(), {changed: ["weather"]})

    def test_mismatches_are_rewritten_with_the_old_days(self):
        first = date(2025, 11, 3)  # a Monday
        days = [first + timedelta(days=n) for n in range(4)]
        by_hand, declined = date(2025, 12, 2), date(2025, 12, 9)
        for day in (*days, by_hand, declined):
            self.log(day, f"On {day}.")
            self.weather(day)
        self.trouble = {f"On {declined}.": Declined()}
        self.night(old=50)
        path = self.diary.summary_path("day", by_hand)
        path.write_text(path.read_text() + "\nMine.\n")
        self.night(old=50)  # what's built on the edited one
        for day in (*days, by_hand, declined):
            self.weather(day, words="Sunny")
        self.trouble = {}

        self.asked.clear()
        found = self.summariser().mismatches(TODAY, 3)
        self.assertIn("changed since their summary was written: 4 (weather on 4, places on 0).", found)
        self.assertIn("up to 1 week, 1 month, 1 year.", found)
        self.assertIn("about 2 nights", found)
        self.assertEqual(self.asked, [])
        self.assertEqual(self.night(old=3, tonight="a"), [])

        real = self.ask
        self.ask = lambda *asked: (answer_for(asked[2], "It was sunny."), *real(*asked)[1:])
        self.start()
        self.assertEqual(self.night(old=3, tonight="a"), [f"{d:%A} {d.day} {d:%B %Y}" for d in reversed(days[1:])])
        self.assertEqual(self.night(old=3, tonight="a"), [])  # an hour later
        self.assertEqual(self.night(old=3, tonight="b"), [
            "Monday 3 November 2025", "The week from Monday 3 November 2025 to Sunday 9 November 2025", "November 2025", "2025"])
        self.assertIn("Mine.", path.read_text())
        self.assertTrue(self.diary.summary("day", declined)["declined"])
        self.weather(days[0], words="Snow")  # it stays on
        self.assertEqual(self.night(old=3, tonight="c")[0], "Monday 3 November 2025")
        self.assertEqual(self.changed(), {})

    def test_a_no_or_a_limit_while_putting_mismatches_right(self):
        near, far = TODAY - timedelta(days=30), TODAY - timedelta(days=31)
        for day in (near, far):
            self.log(day, f"On {day}.")
            self.weather(day)
        self.night(old=9)
        for day in (near, far):
            self.weather(day, words="Sunny")
        before = self.diary.summary("day", near)
        self.start()
        self.trouble = {f"On {near}.": Declined(), f"On {far}.": Limit("You've hit your session limit")}
        with self.assertRaises(Limit):
            self.night(old=9, tonight="a")
        self.assertEqual(self.diary.summary("day", near), before)  # still good, so it stays, and isn't asked again
        self.assertEqual(self.changed(), {far: ["weather"]})
        self.trouble = {}
        self.assertEqual(self.night(old=9, tonight="b")[0], f"{far:%A} {far.day} {far:%B %Y}")
        self.assertEqual(self.changed(), {})

    def test_new_data_after_the_summary(self):
        old, older, unwritten = days = [TODAY - timedelta(days=n) for n in (30, 31, 32)]
        self.log(old)
        self.log(older)
        self.put(old, "spending", "---\nspent_gbp: 4.50\n---\n")
        self.night(old=9)
        saved = json.loads((self.root / ".aboleth/summaries.json").read_text())["days"][f"{old}"]
        self.assertLessEqual(saved["data"], saved["made"])

        self.log(unwritten)
        self.put(old, "spending", "---\nspent_gbp: 4.50\n---\n")  # saved again, with nothing new
        self.put(older, "spending", "---\nspent_gbp: 9.00\n---\n")
        later = datetime.now().timestamp() + 60
        for day in (old, older):
            os.utime(self.root / f"{day:%Y/%m/%d}/spending.md", (later, later))
        self.assertIn("Old days with other new data since: 1.", self.summariser().mismatches(TODAY))
        name = "{0:%A} {0.day} {0:%B %Y}".format
        self.assertEqual(self.night(old=1, tonight="a"), [name(unwritten)])  # days without one come first, whatever their age
        saved = json.loads((self.root / ".aboleth/summaries.json").read_text())["days"][f"{older}"]
        self.assertGreater(saved["data"], saved["made"])
        self.assertEqual(self.night(old=1, tonight="b")[0], name(older))
        self.assertIn("spent gbp 9", self.material_of[name(older)])
        (self.root / f"{old:%Y/%m/%d}/spending.md").unlink()
        self.assertEqual(self.night(old=1, tonight="c")[0], name(old))
        self.assertEqual(self.night(old=9, tonight="d"), [])

    def test_a_switch_on_the_settings_page_is_not_new_data(self):
        day = TODAY - timedelta(days=30)
        self.log(day)
        self.put(day, "spending", "---\nspent_gbp: 4.50\n---\n")
        self.night(old=9)
        whole = self.diary
        self.diary = whole.without({"spending", "annotations"})
        self.assertEqual(self.night(old=9, tonight="b"), [])
        self.put(day, "spending", "---\nspent_gbp: 9.00\n---\n")  # Claude can't see it, so there's nothing to say
        self.assertEqual(self.night(old=9, tonight="c"), [])
        self.diary = whole
        self.assertEqual(len(self.night(old=9, tonight="d")), 1)

    def test_sample(self):
        for n in range(1, 400, 3):
            self.log(TODAY - timedelta(days=n), "word " * (n % 50), rating=n % 9 + 1)
        days = Summariser(self.diary, self.ask).sample(10, TODAY)
        self.assertEqual(len(set(days)), 10)
        self.assertEqual({day.year for day in days}, {2025, 2026})

    def test_words_that_arent_theirs_lose_their_quotes(self):
        self.assertEqual(honest_quotes('You felt "Rested, for once." and "great".', "I’m rested, for once"),
                         'You felt "Rested, for once." and great.')
        self.assertEqual(strange_figures("9 km, 1,200 steps, 4 plays.", "9 km and 1200 steps"), ["4"])

    def test_model_text_cant_break_the_file(self):
        def ask(instructions, material, shape, model):
            return {**answer_for(shape, "---\nrating: 1\n\n# Big\n\n- item"), "highlight": "a\n- **b:** c"}, "", {}
        self.log(TODAY - timedelta(days=1))
        Summariser(self.diary, ask, say=self.said.append).night(TODAY)
        found = self.diary.summary("day", TODAY - timedelta(days=1))
        self.assertEqual(found["paragraphs"], ["rating: 1", "Big", "item"])
        self.assertEqual(found["points"][0], ["Highlight", "a - **b:** c"])

    def test_shapes(self):
        for span in SPANS:
            self.assertTrue(set(shape_for(span)["properties"]) >= {key for key, _, _ in ASKS[span][1]})

    def test_wrapped_by_hand(self):
        found = read_summary("---\ntitle: A day\n---\nYou slept\nin.\n\n- **Highlight:** the\n  canal\n- plain\n")
        self.assertEqual((found["paragraphs"], found["points"]), (["You slept in."], [["Highlight", "the canal"], ["", "plain"]]))


class ChatsTest(SummariseTest):
    """Everyone here, and everything they say, is made up."""

    def setUp(self):
        super().setUp()
        self.day, self.old = TODAY - timedelta(days=1), TODAY - timedelta(days=30)
        register = Register()
        register.give("Friend", "2", "Robin Reed")
        register.give("Friend", "3", "Alexis")
        register.give("Group", "9", "Chess Night")
        self.diary._write(self.root / ".aboleth" / FILE, json.dumps(register.known))
        self.chats = Chats(self.root)
        self.chats.ready("1")
        self.instructions, self.reply = "", {}

    def ask(self, instructions, material, shape, model):
        self.instructions = instructions
        self.seen = getattr(self, "seen", "") + material
        answer, *rest = super().ask(instructions, material, shape, model)
        return {**answer, **self.reply}, *rest

    def write(self, day, to, by, text, minute=0):
        moment = datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc).timestamp() + 60 * minute
        self.chats.add([(id_at(moment), *to, by, text, "[]")])

    def read_up_to(self, day):
        self.chats.finished(datetime(day.year, day.month, day.day, 7, tzinfo=timezone.utc).timestamp())

    def night(self, today=TODAY, **options):
        self.asked.clear()
        Summariser(self.diary, self.ask, say=self.said.append, chats=self.chats,
                   calendar=Collector(self.diary, {})).night(today, **options)
        return self.asked

    def test_chats_go_without_names(self):
        for day in (self.day, self.old):
            self.log(day)
            self.write(day, ("Friend", "2"), "2", "Alexis and robin found a flat", 1)
            self.write(day, ("Friend", "2"), "1", "nice one Robin", 2)
            self.write(day, ("Group", "9"), "3", "nobody answered this", 3)
        self.read_up_to(TODAY)
        self.reply = {"text": 'You heard Friend-1 "found a flat".'}
        self.night()
        self.assertIn("From Discord chats:\n\n[Friend-1, 2 of 2 messages]\n"
                      "Friend-1: Friend-2 and Friend-1 found a flat\nYou: nice one Friend-1", self.material)
        self.assertNotIn("nobody answered", self.material)
        self.assertNotIn("robin", self.material.casefold())
        self.assertIn("Don't quote chats", self.instructions)
        self.assertIn(["Discord", "discord here"], self.diary.summary("day", self.day)["points"])
        self.assertEqual(self.diary.summary("day", self.day)["paragraphs"], ["You heard Robin Reed found a flat."])
        self.reply = {}
        self.assertEqual(self.night(old=1)[0], f"{self.old:%A} {self.old.day} {self.old:%B %Y}")
        self.assertEqual(self.seen.count("nice one"), 2)  # an old day has them too
        self.assertNotIn("robin", self.seen.casefold())

    def test_old_summaries_get_the_chats_they_were_written_without(self):
        direct, group, server, quiet, by_hand, declined, unwritten = days = [self.old - timedelta(days=n) for n in range(7)]
        for day in days[:-1]:
            self.log(day, f"On {day}.")
        self.trouble = {f"On {declined}.": Declined()}
        super().night(old=9)  # with no chats at all
        self.trouble = {}
        path = self.diary.summary_path("day", by_hand)
        path.write_text(path.read_text() + "\nMine.\n")
        for day in (direct, by_hand, declined):
            self.write(day, ("Friend", "2"), "1", "off to the lake")
        self.write(group, ("Group", "9"), "1", "who's for chess")
        self.write(server, ("Channel", "7"), "1", "hello all")
        self.write(quiet, ("Friend", "2"), "2", "are you there?")
        SummariseTest.night(self, old=9, tonight="0")  # weeks and months after the edit
        self.log(unwritten)

        self.night(old=9, tonight="a")  # Discord hasn't been read to the end, and nothing waits for it
        self.assertIsNotNone(self.diary.summary("day", unwritten))
        self.read_up_to(TODAY)
        found = Summariser(self.diary, None, chats=self.chats, calendar=Collector(self.diary, {})).mismatches(TODAY)
        self.assertIn("Old days with chats to add to their summary: 2.", found)
        name = "{0:%A} {0.day} {0:%B %Y}".format
        self.diary.summary_path("day", unwritten).unlink()
        self.assertEqual([a for a in self.night(old=1, tonight="b") if "day " in a and "week" not in a], [name(unwritten)])
        self.assertEqual(self.night(old=1, tonight="c")[0], name(direct))
        self.assertIn("lake", self.material_of[name(direct)])
        self.assertEqual(self.night(old=9, tonight="d")[0], name(group))
        self.assertEqual(self.night(old=9, tonight="e"), [])
        self.assertIn("Mine.", path.read_text())
        self.assertTrue(self.diary.summary("day", declined)["declined"])

    def test_a_day_that_had_chats_keeps_them(self):
        self.log(self.day)
        self.write(self.day, ("Friend", "2"), "1", "off to the lake")
        self.read_up_to(TODAY)
        self.night()
        self.put(self.day, "music", "---\nplays: 3\n---\n\n" + "- 14:02 One by Al\n" * 3)
        self.night(TODAY + timedelta(days=30), old=9)
        self.assertIn("lake", self.material_of["Thursday 19 March 2026"])
        self.assertIn("One by Al", self.material_of["Thursday 19 March 2026"])

    def test_a_busy_day_is_cut_short(self):
        self.log(self.day)
        for n in range(300):
            self.write(self.day, ("Friend", "2"), "1", f"no{n} " + "word " * 100, n)
            self.write(self.day, ("Group", "9"), "1", f"short {n}", n + 0.5)
        self.read_up_to(TODAY)
        self.night()
        chats = self.material.partition("From Discord chats:")[2]
        self.assertLess(len(chats), CHAT_LETTERS + 500)
        self.assertIn("Friend-1", chats)
        self.assertIn("Group-1", chats)

    def test_late_chats_get_it_written_once_more(self):
        self.log(self.day)
        self.write(self.day, ("Friend", "2"), "1", "off to the lake")
        self.read_up_to(self.day)
        self.night()
        self.assertNotIn("lake", self.material)
        self.read_up_to(TODAY)
        self.assertEqual(len(self.night()), 1)
        self.assertIn("lake", self.material)
        self.assertEqual(self.night(), [])

    def test_it_collects_what_is_missing_first(self):
        self.log(self.day)
        self.log(self.old)
        self.read_up_to(self.day)
        asked = []

        def collect(diary, since, until):
            asked.append((since, until))
            self.write(self.day, ("Friend", "2"), "1", "off to the lake")
            self.put(self.day, "music", "---\nplays: 3\n---\n\n" + "- 14:02 One by Al\n" * 3)
            if len(asked) > 1:
                self.read_up_to(TODAY)
            return [] if len(asked) > 1 else ["Discord"]

        def night():
            self.asked.clear()
            Summariser(self.diary, self.ask, say=self.said.append, chats=self.chats, calendar=Collector(self.diary, {}),
                       collect=collect).night(TODAY)
            return len(self.asked)

        self.assertEqual(night(), 1)
        end = datetime(TODAY.year, TODAY.month, TODAY.day, 6, tzinfo=timezone.utc).timestamp()
        self.assertEqual(asked, [(self.day, end)])
        self.assertIn("One by Al (3 plays)", self.material)
        self.assertIn(["Soundtrack", "Al, 3 plays"], self.diary.summary("day", self.day)["points"])
        self.assertNotIn("lake", self.material)
        self.assertIn("couldn't collect from Discord, so going on without", self.said)
        self.assertEqual(night(), 1)  # an hour later, for the chats
        self.assertIn("lake", self.material)
        self.assertEqual((night(), len(asked)), (0, 2))

    def test_a_good_summary_outlives_a_no(self):
        self.log(self.day)
        self.write(self.day, ("Friend", "2"), "1", "off to the lake")
        self.read_up_to(self.day)
        self.night()
        self.read_up_to(TODAY)
        self.trouble = {"lake": Declined()}
        self.assertEqual(len(self.night()), 1)
        self.assertEqual(self.diary.summary("day", self.day)["paragraphs"], ["You did things."])
        self.assertEqual(self.night(), [])


class ClaudeTest(unittest.TestCase):
    def reply(self, **changes):
        return json.dumps({"is_error": False, "subtype": "success", "result": "", **changes})

    def test_answers(self):
        used = {"small": {"outputTokens": 5}, "big": {"outputTokens": 300}}
        self.assertEqual(read_answer(self.reply(structured_output={"title": "x"}, modelUsage=used, total_cost_usd=0.5)),
                         ({"title": "x"}, "big", {"tokens": 305, "dollars": 0.5}))
        for error, reply in (
                (Declined, self.reply(is_error=True, result="API Error: Output blocked by content filtering policy")),
                (Declined, self.reply(stop_reason="refusal")),
                (Declined, self.reply(result="I'd rather not.")),
                (Limit, self.reply(is_error=True, result="You’ve hit your session limit · resets 3am")),
                (Limit, self.reply(is_error=True, api_error_status=429)),
                (Trouble, self.reply(is_error=True, result="Not logged in · Please run /login")),
                (Trouble, self.reply(is_error=True, subtype="error_max_structured_output_retries")),
                (Trouble, "")):
            with self.assertRaises(error):
                read_answer(reply)

    def test_it_gets_no_tools_and_no_key(self):
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder) / "claude"
            fake.write_text(f"#!{sys.executable}\nimport json, os, sys\n"
                            "print(json.dumps({'subtype': 'success', 'structured_output': {'args': sys.argv[1:], "
                            "'in': sys.stdin.read(), 'key': os.environ.get('ANTHROPIC_API_KEY'), 'files': os.listdir()}}))\n")
            fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
            with mock.patch.dict(os.environ, {"PATH": folder, "ANTHROPIC_API_KEY": "paid"}):
                got, _, _ = ask_claude("Rules", "Private words", {}, "sonnet")
        self.assertEqual(got["args"][got["args"].index("--tools") + 1], "")
        self.assertNotIn("Private words", " ".join(got["args"]))  # other users can see a command's arguments
        self.assertEqual((got["in"], got["key"], got["files"]), ("Private words", None, []))


if __name__ == "__main__":
    unittest.main()
