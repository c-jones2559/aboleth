import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from datetime import date, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))
import summarise  # noqa: E402
from ask import Asker, Stopped, Wrong, instructions_for, shape_for, tidy_earlier, tidy_lookup  # noqa: E402
from collect import Collector  # noqa: E402
from server import make_handler  # noqa: E402
from settings import SEEN, USUAL, Settings, for_claude  # noqa: E402
from stats import Stats  # noqa: E402
from store import Diary  # noqa: E402
from summarise import Summariser, read_usage  # noqa: E402

TODAY = date(2026, 3, 20)
DAY = date(2026, 3, 18)
# What each switch keeps back, as words that are only in the made-up files below.
MARKS = {"spending": ["Marrow Cafe", "eating out", "£7"], "health": ["7h 11m", "9,321", "9321", "Fell Run", "83 bpm", "83"],
         "discord": ["Robin", "Friend-", "41 messages", "Discord messages"], "whatsapp": ["whatsapp", "WhatsApp", "52 messages"], "instagram": ["instagram", "Instagram", "63 messages"],
         "notes": ["lunch with nobody", "a wet one", "slept badly"]}


class SettingsTest(unittest.TestCase):
    """Everything here is made up."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "diary"
        self.diary = Diary(self.root)
        self.settings = Settings(self.diary)
        self.put("entry", "---\nday: 2026-03-18\nrating: 6\n---\n\nPlain words.\n")
        self.put("spending", "---\nspent_gbp: 7.00\n---\n\n- 12:31 £7.00 Marrow Cafe (eating out)\n")
        self.put("sleep", "---\nslept: 7h 11m\n---\n\n- 23:00 to 06:11, 7h 11m\n")
        self.put("health", "---\nsteps: 9321\nresting_heart_rate: 83\n---\n\n- 15:00 Fell Run (1h 10m)\n")
        self.put("heart", "---\naverage: 83\n---\n\n- 10:00 83 bpm\n")
        self.put("discord", "---\nmessages: 41\n---\n\n- 12:31 to 14:02 Robin: 41 messages\n")
        self.put("whatsapp", "---\nmessages: 52\n---\n\n- 12:31 to 14:02 Alexis: 52 messages\n")
        self.put("instagram", "---\nmessages: 63\n---\n\n- 12:31 to 14:02 Al: 63 messages\n")
        self.put("weather", "---\nweather: rain\n---\n")
        self.put("music", "---\nplays: 1\n---\n\n- 14:02 One by Al\n")
        for source, item, text in (("spending", "12:31 £7.00 Marrow Cafe (eating out)", "lunch with nobody"),
                                   ("sleep", "slept", "slept badly"), ("music", "14:02 One by Al", "a wet one")):
            self.diary.annotate(DAY, source, item, "", text)

    def put(self, name, text, day=DAY):
        folder = self.diary.folder(day)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}.md").write_text(text)

    def switch(self, *names, on=False):
        self.settings.change({"claude": dict.fromkeys(names, on)})

    # the file

    def test_everything_starts_as_it_was(self):
        self.assertEqual(self.settings.read(), USUAL)
        self.assertFalse(self.settings.path.exists())

    def test_changing_one_leaves_the_rest(self):
        self.switch("spending")
        found = self.settings.change({"summaries": {"old": 50}})
        self.assertEqual((found["claude"]["spending"], found["claude"]["health"], found["summaries"]), (False, True, {"on": True, "old": 50}))
        for wrong in ({"claude": {"spending": "no"}}, {"claude": {"keys": True}}, {"summaries": {"old": -1}}, {"summaries": {"old": True}},
                      {"page": {"hidden": ["entry"]}}, {"else": {}}, [], {"page": None}):
            with self.assertRaises(ValueError):
                self.settings.change(wrong)
        self.assertEqual(self.settings.read(), found)

    def test_a_broken_file_shares_nothing(self):
        self.switch("spending")
        for text in ("{", "[]", '{"claude": "x", "summaries": 3}', '{"claude": {"spending": 1, "health": null, "discord": "", "notes": 0}, "summaries": {"on": 1}}'):
            self.settings.path.write_text(text)
            found = self.settings.read()
            self.assertEqual(found["claude"], dict.fromkeys(SEEN, False), text)
            self.assertFalse(found["summaries"]["on"])

    # what's sent

    def check(self, name, sent):
        for mark in MARKS[name]:
            self.assertNotIn(mark, sent, name)

    def test_summaries_leave_out_what_is_off(self):
        def material(*off):
            diary, _ = for_claude(self.diary, None, off)
            summariser = Summariser(diary)
            return summariser.day_material(DAY, TODAY) + summariser.period_material("week", DAY, TODAY)

        full = material()
        for mark in ("Marrow Cafe", "eating out", "7h 11m", "Fell Run", "Friend-" if "Friend-" in full else "41", "52 messages", "a wet one", "lunch with nobody"):
            self.assertIn(mark, full)
        for name in SEEN:
            sent = material(name)
            self.check(name, sent)
            self.assertIn("Plain words.", sent)
        self.assertNotIn("lunch with nobody", material("spending"))  # nor a note on it
        self.assertIn("a wet one", material("spending"))

    def test_ask_leaves_out_what_is_off(self):
        everything = [{"what": "days", "dates": [str(DAY)], "sources": ["all"]}, {"what": "list", "sources": ["all"]},
                      {"what": "totals", "sources": ["all"], "by": "day"}, {"what": "around", "dates": [str(DAY)]},
                      {"what": "search", "words": ["Marrow", "Fell", "Robin", "lunch", "badly", "wet"], "sources": ["all"]},
                      {"what": "achievements"}]

        def ask(instructions, material, shape):
            sent.append(material)
            told.append((instructions, json.dumps(shape)))
            if "lookups" in shape["properties"] and len(sent) == 1:
                return {"step": "look", "lookups": everything}, "", {}
            return {"step": "answer", "answer": "Yes."}, "", {}

        def words(sent):  # what Claude asked for comes back in its own words
            return "\n".join(line for line in sent[-1].split("\n") if not line.startswith(("You asked for:", '"')))

        stats = Stats(self.diary)
        sent, told = [], []
        Asker(self.diary, stats, ask, threading.Lock()).answer("How?", [], TODAY)
        for mark in ("Marrow Cafe", "Fell Run", "41", "a wet one"):
            self.assertIn(mark, words(sent))
        for name in SEEN:
            for other in SEEN:
                self.switch(other, on=other != name)
            sent, told = [], []
            found = Asker(self.diary, stats, ask, threading.Lock()).answer("How?", [], TODAY)
            self.check(name, words(sent))
            self.assertIn("Plain words.", sent[-1])
            self.assertIn("switched off in Settings", told[0][0])
            self.assertEqual(found["kept_back"], [name])
        self.assertIn("Marrow Cafe", json.dumps(self.diary.facts(DAY)))  # the page still has it all
        self.assertIn("shops", stats.day(DAY))

    def test_ask_is_only_told_of_what_is_on(self):
        self.assertNotIn("switched off", instructions_for())
        self.assertNotIn("{", instructions_for())
        shape = json.dumps(shape_for(kept_back=["discord", "whatsapp", "instagram", "health"]))
        for word in ('"chats"', '"discord"', '"sleep"', '"heart"'):
            self.assertNotIn(word, shape)
        self.assertIn('"spending"', shape)
        with self.assertRaises(Wrong):
            tidy_lookup({"what": "chats", "words": ["hi"]}, ["discord", "whatsapp", "instagram"])
        self.assertEqual(tidy_lookup({"what": "chats", "words": ["hi"]}, ["discord"])["apps"], ["whatsapp", "instagram"])
        self.assertIn("what was said on WhatsApp and Instagram, ", instructions_for(["discord"]))
        self.assertEqual(tidy_lookup({"what": "list", "sources": ["spending", "music"]}, ["spending"])["kinds"], ["music"])

    def test_earlier_answers_from_before_a_switch_are_not_sent(self):
        earlier = [{"question": "a", "answer": "b"}, {"question": "c", "answer": "d", "kept_back": ["spending"]}]
        self.assertEqual(len(tidy_earlier(earlier)), 2)
        self.assertEqual(tidy_earlier(earlier, {"spending"}), [("c", "d")])
        self.assertEqual(tidy_earlier(earlier, {"spending", "health"}), [])

    def test_switching_off_during_a_question_stops_it(self):
        def ask(*_):
            self.switch("health")
            return {"step": "look", "lookups": [{"what": "around", "dates": [str(DAY)]}]}, "", {}

        with self.assertRaises(Stopped):
            Asker(self.diary, Stats(self.diary), ask, threading.Lock()).answer("How?", [], TODAY)

    # the nightly run

    def run_night(self, *options, ask=None):
        asked = []

        def claude(instructions, material, shape, model, *_):
            asked.append(material)
            if ask:
                ask()
            fields = {key: "x" for key in shape["properties"]}
            if "chapters" in fields:
                fields["chapters"] = [{"heading": "x", "text": "x"}]
            return fields, "made-up", {"tokens": 10}

        used = iter([{"five_hour": 10.0, "seven_day": 4.0}, {"five_hour": 12.5, "seven_day": 4.2}])
        with mock.patch.object(sys, "argv", ["summarise.py", "--diary", str(self.root), *options]), \
                mock.patch("summarise.ask_claude", claude), mock.patch("summarise.plan_used", lambda: next(used)), \
                mock.patch.dict(os.environ, {"ABOLETH_CHATS": str(self.root.parent / "chats")}), mock.patch("builtins.print"):
            summarise.main()
        return asked

    def runs(self):
        return json.loads((self.root / ".aboleth" / "summary_runs.json").read_text())

    def test_the_number_of_old_days(self):
        for n in range(4):
            self.put("entry", "---\nrating: 5\n---\n\nOld.\n", date(2020, 1, 1) + timedelta(days=400 * n))
        self.settings.change({"summaries": {"old": 1}})
        self.run_night("--old", "200")
        written = len(list(self.root.glob("*/*/*/summary.md")))
        self.assertEqual(self.runs()["old"], 200)  # what crontab says, for the page
        self.assertEqual(self.runs()["runs"][0]["used"], {"five_hour": 2.5, "seven_day": 0.2})
        self.assertLess(written, 5)

    def test_off_means_off(self):
        self.settings.change({"summaries": {"on": False}})
        self.assertEqual(self.run_night("--old", "200") + self.run_night("--days", str(DAY)), [])

    def test_a_switch_flipped_during_the_night_stops_the_run(self):
        for n in range(4):
            self.put("entry", "---\nrating: 5\n---\n\nOld.\n", date(2020, 1, 1) + timedelta(days=n))
        self.assertEqual(len(self.run_night("--old", "200", ask=lambda: self.switch("spending"))), 1)
        asked = self.run_night("--old", "200")  # and the next run goes on without it
        self.assertGreater(len(asked), 1)
        self.assertNotIn("Marrow Cafe", "".join(asked))

    def test_reading_the_plan(self):
        reply = {"type": "control_response", "response": {"response": {"rate_limits": {
            "five_hour": {"utilization": 17, "utilization_precise": 16.8}, "seven_day": {"utilization": 3}}}}}
        self.assertEqual(read_usage('{"type":"other"}\nrubbish\n' + json.dumps(reply)), {"five_hour": 16.8, "seven_day": 3.0})
        reply["response"]["response"]["rate_limits"] = None
        self.assertEqual(read_usage(json.dumps(reply)), {})

    # the page

    def test_connections_never_show_keys(self):
        secret = "s3cret-token-value"
        collector = Collector(self.diary, {"STEAM_KEY": secret, "STEAM_ID": "1", "GITHUB_TOKEN": secret, "ABOLETH_PHONE_KEY": "p" * 30,
                                           "ABOLETH_CHATS": str(self.root.parent / "chats"), "ABOLETH_KEYS": str(self.root.parent / "keys")})
        collector.said = {"Steam": "working", "GitHub": f"not working: KeyError: {secret}"}
        collector._note_working(collector.said)
        rows = {row["name"]: row for row in Collector.connections(collector)}
        self.assertNotIn(secret, json.dumps(rows))
        self.assertEqual((rows["Steam"]["state"], rows["GitHub"]["state"], rows["Discord"]["state"], rows["iPhone"]["state"]),
                         ("on", "problem", "off", "starting"))
        self.assertAlmostEqual(rows["Steam"]["at"], time.time(), delta=5)
        self.assertIsNone(rows["GitHub"]["at"])

    def test_over_the_web(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.diary, "secret"))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor())

        def call(path, body=None):
            data = None if body is None else json.dumps(body).encode()
            return opener.open(urllib.request.Request(f"http://127.0.0.1:{server.server_port}{path}", data, {"X-Aboleth": "1"}))

        for path, body in (("/api/settings", None), ("/api/download", None), ("/api/settings", {"change": {}})):
            with self.assertRaises(urllib.error.HTTPError) as refused:
                call(path, body)
            self.assertEqual(refused.exception.code, 401)
        call("/api/login", {"password": "secret"})
        call("/api/settings", {"change": {"page": {"hidden": ["spending"]}}})
        (self.root / ".aboleth" / "last-backup").touch()
        page = json.load(call("/api/settings"))
        self.assertEqual((page["settings"]["page"]["hidden"], page["ask"]), (["spending"], False))
        self.assertAlmostEqual(page["backup"], time.time(), delta=5)
        self.assertEqual(json.load(call("/api/offline?tz=UTC"))["settings"], page["settings"])

        (self.root / "link").symlink_to("/etc/hostname")
        reply = call("/api/download")
        self.assertIn(".zip", reply.headers["Content-Disposition"])
        with zipfile.ZipFile(io.BytesIO(reply.read())) as pack:
            names = pack.namelist()
            self.assertEqual(pack.read("diary/2026/03/18/entry.md"), (self.diary.folder(DAY) / "entry.md").read_bytes())
        self.assertIn("diary/activities.md", names)
        self.assertFalse([name for name in names if "/." in name or name.endswith("link")])


if __name__ == "__main__":
    unittest.main()
