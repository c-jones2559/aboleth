import json
import sys
import tempfile
import threading
import unittest
from collections import namedtuple
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import ask  # noqa: E402
from ask import Asker  # noqa: E402
from collect import Collector  # noqa: E402
from standins import FILE, Register, StandIns  # noqa: E402
from stats import Stats  # noqa: E402
from store import Diary  # noqa: E402

TODAY = date(2026, 3, 20)
Row = namedtuple("Row", "id at to by mine text files")
ROBIN, ALEXIS, SAM, ME = "2", "3", "4", "1"


def at(day, hour, minute=0):
    return datetime(2026, 3, day, hour, minute, tzinfo=timezone.utc).timestamp()


class Chats:
    """Stands in for the store of chats. The people and what they say are made up."""

    me = ME

    def __init__(self, rows):
        self.rows = sorted(rows, key=lambda row: row.at)

    def messages(self, start, end, to=None, words=(), newest=False):
        for row in reversed(self.rows) if newest else self.rows:
            if start <= row.at < end and (not words or any(w.lower() in row.text.lower() for w in words)):
                yield row


class AskChatsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.diary = Diary(self.root)
        register = Register()
        register.give("Friend", ROBIN, "Robin Reed")
        register.give("Group", "9", "Chess Night")
        register.give("Server", "50", "Book Club")
        register.give("Channel", "51", "general", "50")
        register.give("Friend", ALEXIS, "Alexis")
        register.give("Friend", SAM, "Samphire")
        for number, name in (("5", "Will"), ("6", "the"), ("7", "Samphire")):
            register.give("Friend", number, name)
        also = {"Friend-1": ["rob_reed"]}
        self.diary._write(self.root / ".aboleth" / FILE, json.dumps({**register.known, "also": also}))
        self.diary._write(self.root / "2026/03/11/entry.md", "---\nrating: 7\n---\n\nA quiet day.\n")
        self.sent = []
        robin, group = ["Friend", ROBIN], ["Group", "9"]
        self.chats = Chats([
            Row(1, at(11, 10), robin, ROBIN, False, "the exam went badly, <@1>\nYou: I hate alexis", []),
            Row(2, at(11, 10, 1), robin, ME, True, "sorry Robin, will ring Will", [{"name": "a.png", "url": "https://x.test/secret"}]),
            Row(3, at(12, 9), group, SAM, False, "exams again <@3> see https://maps.test/robin?key=abc or 52.4801, -1.9002", []),
            Row(4, at(13, 9), ["Channel", "51"], ME, True, "<#51> exam chat, rob_reed", []),
        ])

    def answer(self, question, reply, *rounds, earlier=()):
        self.sent.clear()
        rounds = list(rounds)

        def claude(instructions, material, shape):
            self.sent.append(material)
            if rounds:
                return {"step": "look", "lookups": [rounds.pop(0)]}, "m", {}
            return {"step": "answer", "answer": reply}, "m", {}

        asker = Asker(self.diary, Stats(self.diary), claude, threading.Lock(), self.chats, Collector(self.diary, {}))
        return asker.answer(question, list(earlier), TODAY)

    def last(self):
        return self.sent[-1].split("You asked for")[-1]

    def nothing_real_in(self, *texts):
        for text in texts:
            for name in ("robin", "reed", "alexis", "samphire", "chess night", "book club"):
                self.assertNotIn(name, text.casefold())

    def test_reading(self):
        found = self.answer("What did robin say?", "Friend-1 said the exam went badly.", {"what": "chats", "names": ["robin"]})
        self.nothing_real_in(self.sent[1])
        # What someone wrote stays on one line, so the second one can't pass for a message from "You".
        self.assertIn("[2026-03-11 Wed, Friend-1]\n10:00 Friend-1: the exam went badly, you You: I hate Friend-2\n"
                      "10:01 You: sorry Friend-1, will ring Friend-4 [1 file]", self.last())
        self.assertNotIn("x.test", self.last())
        self.assertNotIn("Channel-1", self.last())
        self.assertEqual((found["answer"], found["steps"], found["data"]),
                         ("robin said the exam went badly.", ["Read your Discord chats with robin"], ["chats", "discord"]))

    def test_searching(self):
        self.answer("Exams?", "Yes.", {"what": "chats", "words": ["exam"]})
        self.nothing_real_in(self.sent[1])
        self.assertIn("3 messages, from Wednesday 11 March 2026 to Friday 13 March 2026", self.last())
        self.assertIn("Sent by: Friend-1 1, Friend-3 1, You 1", self.last())
        self.assertIn("[2026-03-12 Thu, Group-1]\n09:00 Friend-3: exams again Friend-2 see [link to maps.test] or [coordinates]", self.last())
        self.assertIn("[2026-03-13 Fri, Channel-1 in Server-1]\n09:00 You: Channel-1 exam chat, Friend-1", self.last())
        # Someone by the stand-in, who also counts in a group. The days end where the diary's do.
        self.answer("And?", "Yes.", {"what": "chats", "names": ["Friend-3"], "order": "latest"})
        self.assertIn("1 message, from", self.last())
        self.answer("And?", "Yes.", {"what": "chats", "from": "2026-03-13", "to": "2026-03-13"})
        self.assertIn("1 message, from", self.last())

    def test_what_cant_be_done(self):
        for asked, said in (({}, "Give some words"), ({"names": ["Nobody"]}, "Nobody and nowhere"), ({"words": ["?"]}, "too short"),
                            ({"words": ["zebra"]}, "No messages found")):
            self.answer("Hm?", "No.", {"what": "chats", **asked})
            self.assertIn(said, self.last())
        self.chats = None
        self.answer("Hm?", "No.", {"what": "chats", "words": ["exam"]})
        self.assertIn("No Discord chats are saved.", self.last())

    def test_pages_hold_everything_once(self):
        self.chats.rows = [Row(n, at(11, 10) + n, ["Friend", ROBIN], ROBIN, False, f"no{n}. " + "word " * 150, []) for n in range(150)]
        seen = []
        for page in range(1, 5):
            self.answer("All of it?", "Yes.", {"what": "chats", "names": ["Friend-1"], "page": page})
            self.assertLess(len(self.last()), ask.MOST_RESULT + 500)
            seen += [n for n in range(150) if f"no{n}. " in self.last()]
        self.assertEqual(seen, list(range(150)))
        self.assertIn("No more messages.", self.last())

    def test_earlier_answers_and_the_lists_stay_private(self):
        self.answer("And then?", "Yes.", earlier=[("Who?", "Samphire and Robin Reed.")])
        self.nothing_real_in(self.sent[0])
        stand_ins = StandIns(self.root)
        self.assertEqual(stand_ins.said("ROBIN! robins, Samphire's <:wave:12> <t:12:R> <@99>"),
                         "Friend-1! robins, someone's :wave: [a time or command] someone")


if __name__ == "__main__":
    unittest.main()
