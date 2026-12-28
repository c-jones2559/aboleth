import json
import os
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
from ask import ALLOWANCE, AT_ONCE, ROUNDS, Asker, Helper, Stopped, Wrong, pattern, snippet, tidy_lookup  # noqa: E402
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
        self.rounds = []
        self.reply = {"step": "answer", "answer": "You did."}
        self.sent, self.shapes = [], []

    def ask(self, instructions, material, shape):
        self.sent.append(material)
        self.shapes.append(shape)
        if self.rounds and "lookups" in shape["properties"]:
            return {"step": "look", "lookups": self.rounds.pop(0)}, "made-up", {"tokens": 10}
        return self.reply, "made-up", {"tokens": 10}

    def put(self, day, name, text):
        folder = self.root / day.replace("-", "/")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}.md").write_text(text)

    def log(self, day, text, rating=6, extra=""):
        self.put(day, "entry", f"---\nday: {day}\nrating: {rating}\n{extra}---\n\n{text}\n")

    def answer(self, *rounds, question="When?", earlier=(), **more):
        self.rounds, self.sent, self.shapes = list(rounds), [], []
        return Asker(self.diary, Stats(self.diary), self.ask, threading.Lock()).answer(question, list(earlier), TODAY, **more)

    def look(self, what, **asked):
        """What Claude is shown for one lookup."""
        self.answer([{"what": what, **asked}])
        return self.sent[1].split("You asked for: ")[1].split("\n", 1)[1].rsplit("\n\nThe question:", 1)[0]

    def test_looking_twice_and_answering(self):
        self.log("2021-05-01", "Sent the form off to the university.")
        self.log("2021-09-18", "Moved in to halls today. " + "Unpacked. " * 60 + "Met Lex on the stairs.", extra="people: [Lex]\n")
        self.log("2022-01-05", "Rained all day.")
        self.reply = {"step": "answer", "days": ["2021-09-18", "2022-01-05", "rubbish"],
                      "answer": 'On 18 September 2021 you "moved in to halls" and "loved it".'}
        steps = []
        found = self.answer([{"what": "search", "words": ["moved in", "halls", "university"], "order": "earliest"}],
                            [{"what": "days", "dates": ["2021-09-18"]}], note=lambda **state: steps.append(state))
        self.assertEqual(found["days"], ["2021-09-18"])  # not one that Claude never saw
        self.assertEqual((found["read"], found["seen"], found["tokens"], found["asks"]), (["2021-09-18"], 2, 30, False))
        self.assertIn('"moved in to halls" and loved it.', found["answer"])
        self.assertNotIn("halls", self.sent[0])  # nothing goes before it's asked for
        self.assertIn('"halls" in entries: 1 day, first Saturday 18 September 2021', self.sent[1])
        self.assertIn("- 2021-05-01 Sat, rated 6: Sent the form", self.sent[1])
        self.assertNotIn("on the stairs", self.sent[1])  # a search shows a few words
        self.assertIn("on the stairs", self.sent[2])
        self.assertNotIn("Rained", self.sent[2])
        self.assertEqual(found["steps"], ["Searched your entries for “moved in”, “halls”, “university”", "Read 18 September 2021"])
        self.assertEqual(steps[0], {"state": "looking", "steps": found["steps"][:1]})

    def test_any_source(self):
        self.log("2025-06-01", "Swam with Sam.")
        self.put("2025-06-01", "spending", "---\nspent: £4.50\n---\n\n- 12:31 £4.50 Some Cafe (eating out)\n")
        self.put("2025-06-01", "sleep", "---\nslept: 7h 10m\n---\n")
        self.put("2025-06-01", "heart", "---\naverage: 70\n---\n\n- 09:00 64\n")
        self.assertIn('"some cafe" in spending: 1 day, £4.50 in total', self.look("search", words=["some cafe"], sources=["spending"]))
        day = self.look("days", dates=["2025-06-01"])
        self.assertIn("Swam", day)
        self.assertNotIn("7h", day)
        self.assertIn("slept 7h 10m", self.look("days", **{"from": "2025-06-01", "to": "2025-06-01", "sources": ["all"]}))
        self.assertIn("09:00 64", self.look("list", sources=["heart"]))
        self.assertNotIn("Swam", self.look("list", sources=["sleep", "spending"]))
        totals = self.look("totals", sources=["sleep", "spending"], by="month")
        self.assertIn("June 2025: 1 days written, 3 words; average rating 6.00 (from 1 days); average sleep 7h 10m (from 1 days); spent £4.50", totals)

    def test_notes_on_what_was_collected(self):
        self.put("2025-06-01", "spending", "---\nspent: £4.50\n---\n\n- 12:31 £4.50 Some Cafe (eating out)\n")
        self.put("2025-06-01", "discord", "---\nmessages: 2\n---\n\n- 12:31 robin: 2 messages\n")
        self.diary.annotate(date(2025, 6, 1), "spending", "12:31 £4.50 Some Cafe (eating out)", "", "farewell cake")
        self.diary.annotate(date(2025, 6, 1), "discord", "12:31 robin: 2 messages", "", "farewell cousin")
        self.assertIn('"farewell" in entries: 1 day', self.look("search", words=["farewell"]))
        for asked in ({}, {"sources": ["spending", "discord"]}):
            day = self.look("days", dates=["2025-06-01"], **asked)
            self.assertEqual(day.count("farewell cake"), 1)
            self.assertNotIn("cousin", day)

    def test_counting_names_and_time(self):
        for day in ("2024-02-01", "2025-02-01", "2025-02-02"):
            self.log(day, "Out.", 8, "people: [Lex]\n")
        self.log("2025-03-01", "Rang alex.")
        found = self.look("search", names=["alex"])
        self.assertIn('"alex" logged: 3 days, first Thursday 1 February 2024, last Sunday 2 February 2025; '
                      'by year 2024: 1, 2025: 2; average rating on those days 8', found)
        self.assertIn("Rang alex.", found)
        found = self.look("search", names=["alex"], **{"from": "2025-01-01", "to": "2025-02-28"})
        self.assertIn('"alex" logged: 2 days', found)
        self.assertNotIn("Rang", found)

    def test_pages_and_best_days(self):
        for n in range(100):
            self.log(f"{date(2024, 1, 1) + timedelta(days=n)}", "Walked the dog.", n % 10)
        first = self.look("search", words=["dog"], order="earliest")
        self.assertIn("Days 1 to 40 of 100, earliest first:\n- 2024-01-01", first)
        self.assertIn("Days 81 to 100 of 100", self.look("search", words=["dog"], order="earliest", page=3))
        self.assertIn("No more days", self.look("search", words=["dog"], page=4))
        self.assertIn("\n- 2024-01-10 Wed, rated 9", self.look("search", order="best_rated"))
        self.assertIn("didn't fit", self.look("days", **{"from": "2024-01-01", "to": "2024-03-01"}))

    def test_worked_out_things(self):
        for n in range(120):
            swam = n % 3 == 0
            self.log(f"{TODAY - timedelta(days=n)}", "A day.", 8 if swam else 5 + n % 2, "activities: [swim]\n" if swam else "people: [sam]\n")
        self.assertIn("Activities: swim: rated 8 on 40 days, 5.5 without", self.look("trends"))
        one = self.look("trends", name="Swim")
        self.assertIn("Activities: swim: on 40 of 120 days", one)
        self.assertIn("clearly different", one)
        self.assertIn("isn't called that", self.look("trends", name="golf"))
        self.assertIn("Diary streak: longest run 120 days in a row, now 120; reached 14 on", self.look("achievements"))
        self.assertIn("2026-03-20 (Friday 20 March 2026)", self.look("around", dates=["2026-03-20"]))
        self.diary._write(self.diary.summary_path("month", date(2026, 2, 1)), "---\ntitle: A swimming month\n---\n\nYou swam.\n")
        self.assertIn("month/2026-02: A swimming month\nYou swam.", self.look("summaries", by="month"))

    def test_lookups_it_cant_do(self):
        self.log("2025-06-01", "Swam.")
        (self.root / ".aboleth").mkdir(exist_ok=True)
        (self.root / ".aboleth" / "keys.md").write_text("hunter2")
        for asked in ({"what": "run", "words": ["ls"]}, "ls", {}, {"what": "days", "dates": ["../../.env"]}, {"what": "days"},
                      {"what": "list", "sources": [".aboleth/keys", "../.env"]}, {"what": "around"},
                      {"what": "totals", "by": "day", "from": 7}, {"what": "search", "page": "x", "most": True, "words": 5}):
            self.answer([asked])
            self.assertNotIn("hunter2", self.sent[1])
            self.assertEqual(len(self.sent), 2)

    def test_it_has_to_stop_somewhere(self):
        self.log("2025-06-01", "Swam.")
        forever = [[{"what": "search", "words": ["swam"]}]] * 50
        self.answer(*forever)
        self.assertEqual(len(self.sent), ROUNDS)
        self.assertIn("Answer now", self.sent[-1])
        self.assertNotIn("lookups", self.shapes[-1]["properties"])
        for n in range(60):
            self.log(f"{date(2024, 1, 1) + timedelta(days=n)}", "Words. " * 1500)
        self.answer(*[[{"what": "days", "from": f"{date(2024, 1, 1) + timedelta(days=5 * n)}", "to": "2024-04-01"}] * 2 for n in range(8)])
        self.assertLessEqual(sum(map(len, self.sent)), ALLOWANCE * 1.02)
        self.assertLess(len(self.sent), ROUNDS)
        self.answer([{"what": "achievements"}] * 50)
        self.assertEqual(self.sent[1].count("You asked for"), AT_ONCE)
        with self.assertRaises(Stopped):
            self.answer(*forever, stopped=lambda: len(self.sent) > 2)
        self.assertEqual(len(self.sent), 3)

    def test_asking_back_and_following_on(self):
        self.log("2025-06-01", "Swam.")
        (self.root / "timeline.md").write_text("- 2023-09 to now: Doing: university\n")
        self.reply = {"step": "ask_back", "answer": "Do you mean halls or the flat?"}
        found = self.answer(question="And after that?", earlier=[("Where did I live?", "In a flat.")])
        self.assertTrue(found["asks"])
        self.assertIn("They asked before: Where did I live?\nThe answer was: In a flat.", self.sent[0])
        self.assertIn("2023-09 to now: Doing: university", self.sent[0])
        self.reply = {"step": "answer", "answer": " "}
        with self.assertRaises(Trouble):
            self.answer()

    def test_small_things(self):
        self.assertTrue(pattern("move").search("We moved, at last"))
        self.assertFalse(pattern("uni").search("Unicorns united"))
        self.assertTrue(pattern("moved in").search("MOVED\nin!"))
        self.assertIsNone(pattern("?"))
        asked = tidy_lookup({"what": "search", "words": ["a  b", "", 3], "from": "2025-03-02", "to": "2025-01-01", "order": "x", "sources": ["sleep", "keys"]})
        self.assertEqual((asked["words"], asked["from"], asked["order"], asked["kinds"]), (["a b", "3"], date(2025, 1, 1), "any", ["sleep"]))
        with self.assertRaises(Wrong):
            tidy_lookup({"what": "search", "from": "2025-02-30"})
        short = snippet("Nothing much. " * 400 + "Found the key. " + "Nothing more. " * 400, [pattern("key")])
        self.assertIn("Found the key.", short)
        self.assertLess(len(short), 320)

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
            return {"heard": [instructions, material, shape]}, model, {"tokens": 5}

        self.door(ask)
        self.assertEqual(stat.S_IMODE(os.stat(self.link).st_mode), 0o600)
        self.assertTrue(helper.ready())
        self.assertEqual(helper("do", "é" * 100_000, {"a": 1}), ({"heard": ["do", "é" * 100_000, {"a": 1}]}, "sonnet", {"tokens": 5}))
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
        look = [[{"what": "search", "words": ["halls"]}], [{"what": "days", "dates": ["2021-09-18"]}]]
        self.rounds = list(look)
        hold, error = threading.Event(), []

        def ask(instructions, material, shape, model, patience):
            hold.wait(5)
            if error:
                raise error[0]
            return self.ask(instructions, material, shape)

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
                if state["state"] in ("done", "declined", "failed", "stopped"):
                    return state
                time.sleep(0.02)

        question = {"question": "When did I move?", "earlier": []}
        self.assertFalse(call("/api/ask")["ready"])
        self.assertIn("isn't set up", call("/api/ask", question)["error"])
        self.door(ask)
        self.assertTrue(call("/api/ask")["ready"])
        job = call("/api/ask", question)["id"]
        self.assertEqual(call(f"/api/ask?id={job}"), {"state": "looking", "steps": []})
        self.assertIn("still working", call("/api/ask", question)["error"])
        self.assertEqual(call("/api/entry?day=2021-09-18")["text"], "Moved in to halls.")  # the rest isn't held up
        hold.set()
        self.assertEqual((finished(job)["answer"], finished(job)["read"]), ("You did.", ["2021-09-18"]))
        hold.clear()
        self.rounds = look * 3
        job = call("/api/ask", question)["id"]
        call("/api/ask", {"stop": job})
        hold.set()
        self.assertEqual(finished(job)["state"], "stopped")
        error.append(Declined())
        self.assertEqual(finished(call("/api/ask", question)["id"])["state"], "declined")
        self.assertEqual(call("/api/ask?id=gone"), {"state": "lost"})


if __name__ == "__main__":
    unittest.main()
