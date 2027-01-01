import json
import sys
import tempfile
import threading
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from ask import Asker  # noqa: E402
from standins import FILE, STAND_IN, Names, Register, StandIns, swap  # noqa: E402
from stats import Stats  # noqa: E402
from store import Diary  # noqa: E402
from summarise import Summariser  # noqa: E402

TODAY = date(2026, 3, 20)
DAY = date(2026, 3, 11)  # in a week that's over
NAMES = ("Robin", "Alexis", "Chess Night", "Book Club", "general")
PAGE = """---
day: 2026-03-11
source: Discord
messages: 45
in_calls: 1h 20m
---

- 10:12 to 22:40 Robin: 31 messages
- 11:00 Chess Night: 3 messages
- 12:00 to 12:30 general in Book Club: 10 messages
- 13:00 Not On The List: 1 message
- 19:00 Call with Robin, Alexis (1h 20m)
"""


class StandInsTest(unittest.TestCase):
    """The people and places are made up."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.diary = Diary(self.root)
        register = Register()
        register.give("Friend", "2", "Robin")
        register.give("Group", "9", "Chess Night")
        register.give("Server", "50", "Book Club")
        register.give("Channel", "51", "general", "50")
        register.give("Friend", "3", "Alexis")
        self.save(register)
        self.sent = []

    def save(self, register):
        self.diary._write(self.root / ".aboleth" / FILE, json.dumps(register.known))

    def put(self, name, text, day=DAY):
        self.diary._write(self.root / f"{day:%Y/%m/%d}" / f"{name}.md", text)

    def test_the_same_one_every_time(self):
        self.assertEqual(StandIns(self.root).labels["discord"], {
            "Robin": "Friend-1", "Chess Night": "Group-1", "Book Club": "Server-1",
            "general in Book Club": "Channel-1 in Server-1", "Alexis": "Friend-2"})
        register = Register(json.loads((self.root / ".aboleth" / FILE).read_text()))
        register.give("Friend", "2", "robin_old", newest=False)
        self.assertFalse(register.renamed)
        register.give("Friend", "4", "# Sam")
        register.give("Friend", "2", "Robin the Great")
        self.assertTrue(register.renamed)
        self.save(register)
        labels = StandIns(self.root).labels["discord"]
        self.assertEqual((labels["Sam"], labels["Robin the Great"]), ("Friend-3", "Friend-1"))
        self.assertEqual((register.name("Channel", "51"), register.name("Friend", "99")), ("general in Book Club", "someone"))

    def test_swapping(self):
        self.assertEqual(swap("Al met Alan. al's 1, Friend-1", {"Al": "Friend-1", "1": "Group-2"}),
                         "Friend-1 met Alan. al's Group-2, Friend-1")
        stand_ins = StandIns(self.root)
        self.assertEqual(stand_ins.lines(["10:12 Robin: 1 message", "my own note about Robin"]), ["10:12 Friend-1: 1 message"])
        self.assertEqual(StandIns(self.root / "nowhere").lines(["10:12 Robin: 1 message"]), ["10:12 someone: 1 message"])

    def nothing_real_in(self, *texts):
        for text in texts:
            for name in (*NAMES, "Not On The List"):
                self.assertNotIn(name.casefold(), text.casefold())

    def test_summaries(self):
        self.put("entry", "---\nrating: 7\n---\n\nA quiet day.\n")
        self.put("discord", PAGE)

        def ask(instructions, material, shape, model):
            self.sent.append(material)
            fields = {key: "" for key in shape["properties"]}
            return {**fields, "title": "Friend-1 rang", "text": "Friend-1 called about Server-1. Friend-77 and Group-1 didn't."}, "made-up", {"tokens": 1}

        Summariser(self.diary, ask, say=lambda text: None).night(TODAY, old=5)
        self.assertEqual(len(self.sent), 2)  # the day, and then its week from the day's summary
        self.nothing_real_in(*self.sent)
        self.assertIn("- 10:12 to 22:40 Friend-1: 31 messages", self.sent[0])
        self.assertIn("- 19:00 Call with Friend-1, Friend-2 (1h 20m)", self.sent[0])
        self.assertIn("- 13:00 someone: 1 message", self.sent[0])
        self.assertIn("Friend-1 called about Server-1", self.sent[1])
        self.assertIn("Discord messages: Friend-1 (31), Channel-1 in Server-1 (10)", self.sent[1])
        found = self.diary.summary("day", DAY)
        self.assertEqual((found["title"], found["paragraphs"]),
                         ("Robin rang", ["Robin called about Book Club. Friend-77 and Chess Night didn't."]))

        # Without the notes on which names went in, every name is taken out.
        (self.root / ".aboleth" / "summaries.json").unlink()
        (self.root / "2026" / "weeks" / "2026-W11.md").unlink()
        self.sent.clear()
        Summariser(self.diary, ask, say=lambda text: None).night(TODAY, old=5)
        self.nothing_real_in(*self.sent)

    def test_discord_arriving_late_is_new_data(self):
        self.put("entry", "---\nrating: 7\n---\n\nA quiet day.\n", TODAY - timedelta(days=2))
        asked = []

        def ask(instructions, material, shape, model):
            asked.append(material)
            return {key: "" for key in shape["properties"]}, "made-up", {"tokens": 1}

        Summariser(self.diary, ask, say=lambda text: None).night(TODAY)
        self.put("discord", PAGE, TODAY - timedelta(days=2))
        Summariser(self.diary, ask, say=lambda text: None).night(TODAY)
        self.assertEqual(len(asked), 2)
        self.nothing_real_in(asked[1])

    def answer(self, question, reply, *rounds, earlier=()):
        self.sent.clear()
        rounds = list(rounds)

        def ask(instructions, material, shape):
            self.sent.append(material)
            if rounds:
                return {"step": "look", "lookups": [rounds.pop(0)]}, "m", {}
            return {"step": "answer", "answer": reply}, "m", {}

        return Asker(self.diary, Stats(self.diary), ask, threading.Lock()).answer(question, list(earlier), TODAY)["answer"]

    def test_ask_gets_the_real_names(self):
        self.put("entry", "---\nrating: 7\n---\n\nRang robin about chess.\n")
        self.put("discord", PAGE)
        found = self.answer("How often do I message robin?", "Robin got 31.",
                            {"what": "search", "words": ["robin"], "sources": ["discord"]},
                            {"what": "totals", "sources": ["discord"], "by": "all"},
                            {"what": "days", "dates": [f"{DAY}"], "sources": ["all"]}, earlier=[("Who most?", "Robin, in Book Club.")])
        self.assertIn("Robin, in Book Club.", self.sent[0])
        self.assertIn("How often do I message robin?", self.sent[1])
        self.assertIn('"robin" in Discord messages: 1 day, 31 messages', self.sent[1])
        self.assertIn('"robin" in Discord calls: 1 day, 1h 20m in total', self.sent[1])
        self.assertIn("45 Discord messages, most to Robin 31, general in Book Club 10", self.sent[2])
        self.assertIn("Rang robin about chess.", self.sent[3])
        self.assertIn("- 10:12 to 22:40 Robin: 31 messages", self.sent[3])
        self.assertIn("- 19:00 Call with Robin, Alexis (1h 20m)", self.sent[3])
        self.assertEqual(found, "Robin got 31.")
        for text in self.sent:
            self.assertNotRegex(text, STAND_IN)

    def test_ask_reads_trends_and_summaries_as_they_are(self):
        for n in range(60):
            day = TODAY - timedelta(days=n)
            self.put("entry", f"---\nrating: {8 if n % 3 == 0 else 5 + n % 2}\nactivities: [walk]\n---\n\nOut.\n", day)
            self.put("discord", PAGE if n % 3 == 0 else "---\nmessages: 1\n---\n\n- 11:00 Alexis: 1 message\n", day)
        self.diary._write(self.diary.summary_path("day", DAY), "---\ntitle: Robin rang\n---\n\nRobin called about Book Club.\n")
        self.answer("How was Robin?", "Fine.", {"what": "trends"}, {"what": "trends", "name": "robin"}, {"what": "summaries", "by": "day"})
        self.assertIn("Discord: Robin: rated 8 on 20 days", self.sent[1])
        self.assertIn("Discord: Robin: on 20 of 60 days", self.sent[2])
        self.assertIn("Robin rang\nRobin called about Book Club.", self.sent[3])

    def test_telling_people_apart(self):
        register = Register()
        register.give("Friend", "1", "Sam", also="sam_one")
        register.give("Friend", "2", "sam")
        register.give("Friend", "3", "You", also="yew")
        register.give("Server", "50", "Book Club")
        register.give("Channel", "51", "general", "50")
        self.save(register)
        names = Names(self.root)
        self.assertEqual([names.name(names.place("Friend", n)) for n in "1239"], ["Sam (sam_one)", "sam (Friend-2)", "You (yew)", "someone"])
        self.assertEqual(names.name(names.place("Channel", "51")), "general in Book Club")
        self.assertEqual((names.find("Sam"), names.find("sam (sam_one)")), (["Friend-1", "Friend-2"], ["Friend-1"]))
        self.assertEqual(names.find("general in Book Club"), ["Channel-1"])


if __name__ == "__main__":
    unittest.main()
