import json
import os
import stat
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))
from store import Diary, read_summary  # noqa: E402
from summarise import (ASKS, SPANS, Declined, Limit, Summariser, Trouble, ask_claude, honest_quotes,  # noqa: E402
                       read_answer, shape_for, strange_figures)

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
        self.asked, self.said, self.trouble, self.models = [], [], {}, []

    def ask(self, instructions, material, shape, model):
        first = material.split("\n")[1]
        self.asked.append(first)
        self.material = material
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
        self.assertEqual(self.night(old=5), ["Wednesday 18 March 2026"])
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
