import json
import os
import re
import socket
import stat
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from datetime import date, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from ask import LONG_ENTRY, MOST_DAYS, Asker, Helper, clip, pattern, spread, tidy_plan  # noqa: E402
from claude_helper import Door  # noqa: E402
from server import make_handler  # noqa: E402
from stats import Stats  # noqa: E402
from store import Diary  # noqa: E402
from summarise import Declined, Limit, Trouble  # noqa: E402

TODAY = date(2026, 3, 20)


class AskTest(unittest.TestCase):
    """The diary, the people and everything in them are made up."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "diary"
        self.link = Path(temp.name) / "link" / "claude.sock"
        self.diary = Diary(self.root)
        (self.root / "activities.md").write_text("## People\n- alex (aka Lex)\n- sam\n\n## Activities\n- swim\n\n## Goals\n- read\n")
        self.plan = {}
        self.reply = {"found": True, "answer": "You did.", "days": []}
        self.sent = []

    def ask(self, instructions, material, shape):
        self.sent.append(material)
        if "searches" in shape["properties"]:
            return {"searches": [], "names": [], "from": "", "to": "", "order": "any", "data": [], "entries": True,
                    **self.plan}, "made-up"
        return self.reply, "made-up"

    def put(self, day, name, text):
        folder = self.root / day.replace("-", "/")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}.md").write_text(text)

    def log(self, day, text, rating=6, extra=""):
        self.put(day, "entry", f"---\nday: {day}\nrating: {rating}\n{extra}---\n\n{text}\n")

    def answer(self, question="When?", earlier=(), **plan):
        self.plan, self.sent = plan, []
        return Asker(self.diary, Stats(self.diary), self.ask, threading.Lock()).answer(question, list(earlier), TODAY)

    def test_only_matching_days_are_sent(self):
        self.log("2021-05-01", "Sent the form off to the university.")
        self.log("2021-09-18", "Moved in to halls today. Met Lex on the stairs.", extra="people: [Lex]\n")
        self.log("2022-01-05", "Rained all day.")
        self.reply = {"found": True, "days": ["2021-09-18", "2022-01-05", "rubbish"],
                      "answer": 'On 18 September 2021 you "moved in to halls" and "loved it".'}
        found = self.answer(searches=["moved in", "halls", "university"], order="earliest")
        self.assertEqual(found["days"], ["2021-09-18"])  # not one that Claude never saw
        self.assertEqual((found["read"], found["matched"]), (["2021-05-01", "2021-09-18"], 2))
        self.assertIn('"moved in to halls" and loved it.', found["answer"])
        self.assertNotIn("Met Lex", self.sent[0])  # the first step gets no entries
        self.assertNotIn("Rained", self.sent[1])
        self.assertIn('"halls" in entries: 1 day, first Saturday 18 September 2021', self.sent[1])
        self.assertLess(self.sent[1].index("2021-05-01 ("), self.sent[1].index("2021-09-18 ("))

    def test_collected_data_only_goes_when_needed(self):
        self.log("2025-06-01", "Swam with Sam.")
        self.put("2025-06-01", "spending", "---\nspent: £4.50\n---\n\n- 12:31 £4.50 Some Cafe (eating out)\n")
        self.put("2025-06-01", "sleep", "---\nslept: 7h 10m\n---\n")
        self.answer(searches=["swam"])
        self.assertNotIn("Cafe", self.sent[1])
        self.assertNotIn("7h", self.sent[1])
        self.answer(searches=["some cafe"], data=["spending"])
        self.assertIn('"some cafe" in spending: 1 day, £4.50 in total', self.sent[1])
        self.assertNotIn("7h", self.sent[1])
        self.assertIn("Swam", self.sent[1])
        self.assertIn("average sleep 7h 10m", (self.answer(data=["sleep"], entries=False), self.sent[1])[1])
        self.assertNotIn("Swam", self.sent[1])

    def test_counting_names(self):
        for day in ("2024-02-01", "2025-02-01", "2025-02-02"):
            self.log(day, "Out.", 8, "people: [Lex]\n")
        self.log("2025-03-01", "Rang alex.")
        self.answer(names=["alex"])
        self.assertIn('"alex" logged: 3 days, first Thursday 1 February 2024, last Sunday 2 February 2025; '
                      'by year 2024: 1, 2025: 2; average rating on those days 8', self.sent[1])
        self.assertIn("Rang alex.", self.sent[1])
        self.answer(names=["alex"], **{"from": "2025-01-01", "to": "2025-02-28"})
        self.assertIn('"alex" logged: 2 days', self.sent[1])
        self.assertNotIn("Rang", self.sent[1])

    def test_too_many_days(self):
        for n in range(200):
            self.log(f"{date(2024, 1, 1) + timedelta(days=n)}", "Walked the dog.", n % 10)
        found = self.answer(searches=["dog"], order="earliest")
        self.assertEqual((len(found["read"]), found["matched"], found["read"][0]), (MOST_DAYS, 200, "2024-01-01"))
        self.assertIn("200 days matched, and these are 40 of them", self.sent[1])
        self.assertIn("2024-07-18", self.answer(searches=["dog"], order="latest")["read"])
        best = self.answer(order="best_rated")["read"]
        self.assertTrue(all(Stats(self.diary).day(date.fromisoformat(day))["rating"] >= 8 for day in best))

    def test_nothing_there(self):
        self.log("2025-06-01", "Swam.")
        self.reply = {"found": False, "answer": "The diary doesn't say.", "days": []}
        found = self.answer(searches=["skydive"])
        self.assertEqual((found["found"], found["read"]), (False, []))
        self.assertIn('"skydive" in entries: never', self.sent[1])
        self.assertNotIn("Swam", self.sent[1])
        self.assertIn("Swam", (self.answer(**{"from": "2025-06-01", "to": "2025-06-01"}), self.sent[1])[1])

    def test_follow_on_and_timeline(self):
        self.log("2025-06-01", "Swam.")
        (self.root / "timeline.md").write_text("- 2023-09 to now: Doing: university\n")
        self.answer("And after that?", [("Where did I live?", "In a flat.")])
        for sent in self.sent:
            self.assertIn("They asked before: Where did I live?\nThe answer was: In a flat.", sent)
            self.assertIn("2023-09 to now: Doing: university", sent)

    def test_small_things(self):
        self.assertTrue(pattern("move").search("We moved, at last"))
        self.assertFalse(pattern("uni").search("Unicorns united"))
        self.assertTrue(pattern("moved in").search("MOVED\nin!"))
        self.assertIsNone(pattern("?"))
        plan = tidy_plan({"searches": ["a  b", "", 3], "from": "2025-02-30", "to": "2025-01-01", "order": "x", "data": ["sleep", "keys"]})
        self.assertEqual((plan["searches"], plan["from"], plan["order"], plan["data"]), (["a b", "3"], None, "any", ["sleep"]))
        long = "Nothing much. " * 400 + "Found the key. " + "Nothing more. " * 400
        short = clip(long, [pattern("key")])
        self.assertIn("Found the key.", short)
        self.assertLess(len(short), LONG_ENTRY * 1.2)
        self.assertEqual(spread([1, 2, 3, 4, 5], 2), [1, 5])

    # the way to Claude and back

    def door(self, ask):
        door = Door(self.link, ask)
        threading.Thread(target=door.serve_forever, daemon=True).start()
        self.addCleanup(door.server_close)
        self.addCleanup(door.shutdown)

    def test_through_the_socket(self):
        helper = Helper(self.link)
        self.assertFalse(helper.ready())
        with self.assertRaises(Trouble):
            helper("a", "b", {})
        errors = {"no": Declined(), "limit": Limit("resets 3am"), "broken": Trouble("it broke")}

        def ask(instructions, material, shape, model, patience):
            if material in errors:
                raise errors[material]
            return {"heard": [instructions, material, shape]}, model, {}

        self.door(ask)
        self.assertEqual(stat.S_IMODE(os.stat(self.link).st_mode), 0o600)
        self.assertTrue(helper.ready())
        self.assertEqual(helper("do", "é" * 100_000, {"a": 1}), ({"heard": ["do", "é" * 100_000, {"a": 1}]}, "sonnet"))
        for material, error in errors.items():
            with self.assertRaises(type(error)):
                helper("do", material, {})
        with socket.socket(socket.AF_UNIX) as line:
            line.connect(str(self.link))
            line.sendall(b"nonsense")
            line.shutdown(socket.SHUT_WR)
            self.assertIn(b"garbled", line.recv(1000))
        self.assertTrue(helper.ready())

    def test_from_the_page(self):
        self.log("2021-09-18", "Moved in to halls.")
        self.plan = {"searches": ["halls"]}
        hold, error = threading.Event(), []

        def ask(instructions, material, shape, model, patience):
            hold.wait(5)
            if error:
                raise error[0]
            return *self.ask(instructions, material, shape), {}

        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.diary, "", None, Helper(self.link)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def call(path, body=None):
            request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}{path}", headers={"X-Aboleth": "1"},
                                             data=json.dumps(body).encode() if body else None)
            try:
                with urllib.request.urlopen(request) as response:
                    return json.load(response)
            except urllib.error.HTTPError as problem:
                with problem:
                    return json.load(problem)

        def finished(job):
            for _ in range(200):
                state = call(f"/api/ask?id={job}")
                if state["state"] in ("done", "declined", "failed"):
                    return state
                time.sleep(0.02)

        question = {"question": "When did I move?", "earlier": []}
        self.assertFalse(call("/api/ask")["ready"])
        self.assertIn("isn't set up", call("/api/ask", question)["error"])
        self.door(ask)
        self.assertTrue(call("/api/ask")["ready"])
        job = call("/api/ask", question)["id"]
        self.assertEqual(call(f"/api/ask?id={job}"), {"state": "planning"})
        self.assertIn("still working", call("/api/ask", question)["error"])
        self.assertEqual(call("/api/entry?day=2021-09-18")["text"], "Moved in to halls.")  # the rest isn't held up
        hold.set()
        self.assertEqual((finished(job)["answer"], finished(job)["read"]), ("You did.", ["2021-09-18"]))
        error.append(Declined())
        self.assertEqual(finished(call("/api/ask", question)["id"])["state"], "declined")
        self.assertEqual(call("/api/ask?id=gone"), {"state": "lost"})

    def test_the_page_says_what_is_sent(self):
        page = (Path(__file__).parent.parent / "static" / "ask.js").read_text()
        self.assertEqual(int(re.search(r"up to (\d+) days", page)[1]), MOST_DAYS)


if __name__ == "__main__":
    unittest.main()
