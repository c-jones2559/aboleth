import json
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.request
from contextlib import closing
from datetime import date, datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent.parent))

from ask import Lookups, tidy_lookup  # noqa: E402
from collect import TALK, Collector  # noqa: E402
from server import make_handler  # noqa: E402
from settings import for_claude  # noqa: E402
from stats import Stats  # noqa: E402
from store import Diary  # noqa: E402
from summarise import Summariser, collected  # noqa: E402

# Everything here is made up. The numbers are ones that Ofcom keeps for drama.
ROBIN, ALEX, CLUB = "447700900002@s.whatsapp.net", "447700900003@s.whatsapp.net", "12036300001@g.us"
# The same as in whatsapp/saved.go.
TABLES = (Path(__file__).parent.parent / "whatsapp/saved.go").read_text().split("const tables = `")[1].split("`")[0]


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=ZoneInfo("Europe/London")).timestamp()


class WhatsAppTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "diary"
        self.now = at("2026-07-20T12:00")
        clock = mock.patch("collect.time.time", lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.collector = Collector(Diary(self.root), {"ABOLETH_TZ": "Europe/London", "ABOLETH_CHATS": temp.name})
        self.file = Path(temp.name) / "whatsapp.db"
        self.ids = 0

    def save(self, *messages, names=(), **notes):
        """Messages are (when, chat, who wrote it or None for themselves, text)."""
        with closing(sqlite3.connect(self.file)) as db, db:
            db.executescript(TABLES)
            for when, chat, author, text in messages:
                self.ids += 1
                db.execute("INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?)", (chat, f"{self.ids}", at(when), author is None, author or "", text))
            if names:
                db.executemany("INSERT OR REPLACE INTO names VALUES (?, ?)", dict(names).items())
                notes["renamed"] = str(self.ids)
            db.executemany("INSERT OR REPLACE INTO notes VALUES (?, ?)", notes.items())

    def page(self, day):
        path = self.root / f"2026/07/{day}/whatsapp.md"
        return path.read_text() if path.exists() else ""

    def test_a_line_for_each_chat(self):
        self.save(("2026-07-15T12:31", ROBIN, None, "hello"), ("2026-07-15T12:32", ROBIN, ROBIN, "hi"), ("2026-07-15T14:02", ROBIN, None, "bye"),
                  ("2026-07-16T02:00", CLUB, None, "still the 15th, before dawn"), ("2026-07-16T13:00", ALEX, ALEX, "no answer"),
                  ("2026-07-17T13:00", ALEX, None, "ok"), names={ROBIN: "Robin", CLUB: "Book Club"})
        self.collector.run()
        self.assertEqual(self.page(15), "---\nday: 2026-07-15\nsource: WhatsApp\nmessages: 3\n---\n\n"
                                        "- 12:31 to 14:02 Robin: 2 messages\n- 02:00 Book Club: 1 message\n")
        self.assertEqual(self.page(16), "")
        self.assertIn("- 13:00 +447700900003: 1 message", self.page(17))

    def test_old_messages_and_new_names_change_old_days(self):
        self.save(("2026-07-18T12:00", ROBIN, None, "a"))
        self.collector.run()
        self.save(("2026-07-02T12:00", ROBIN, None, "b"))
        self.collector.run()
        self.assertIn("+447700900002: 1 message", self.page("02"))
        self.save(names={ROBIN: "Robin"})
        self.collector.run()
        self.assertIn("Robin: 1 message", self.page("02"))
        self.assertIn("Robin: 1 message", self.page(18))
        self.file.unlink()  # such as when the folder isn't there
        self.collector.run()
        self.assertIn("Robin", self.page(18))

    def test_reading_a_chat(self):
        self.save(("2026-07-15T12:31", CLUB, None, "hello"), ("2026-07-15T12:32", CLUB, ROBIN, "hi"), ("2026-07-15T12:33", CLUB, "99@lid", "hey"),
                  ("2026-07-15T12:34", ROBIN, ROBIN, "elsewhere"), ("2026-07-16T12:00", CLUB, ROBIN, "another day"),
                  names={CLUB: "Book Club", ROBIN: "Robin"})
        found = self.collector.whatsapp_talk(date(2026, 7, 15), "Book Club")
        self.assertEqual([(m["at"], m["who"], m["mine"], m["text"]) for m in found["messages"]],
                         [("12:31", "", True, "hello"), ("12:32", "Robin", False, "hi"), ("12:33", "Someone", False, "hey")])
        self.assertIsNone(found["more"])
        with self.assertRaises(ValueError):
            self.collector.whatsapp_talk(date(2026, 7, 15), "Robin")  # nothing was written to them
        self.save(*[("2026-07-15T13:00", CLUB, None, f"{n}") for n in range(TALK)])
        found = self.collector.whatsapp_talk(date(2026, 7, 15), "Book Club")
        rest = self.collector.whatsapp_talk(date(2026, 7, 15), "Book Club", found["more"])
        self.assertEqual((len(found["messages"]), [m["text"] for m in rest["messages"]], rest["more"]), (TALK, ["197", "198", "199"], None))

    def test_names_from_contacts(self):
        other = "447700900004@s.whatsapp.net"
        self.save(("2026-07-15T12:31", ROBIN, None, "hello"), ("2026-07-15T13:00", other, None, "hi"), ("2026-07-15T14:00", CLUB, ROBIN, "hey"),
                  ("2026-07-15T14:01", CLUB, None, "yo"), names={ROBIN: "pixelfox", other: "Robin", CLUB: "Book Club"})
        self.collector.run()
        before = (self.root / "2026/07/15/whatsapp.md").stat().st_mtime_ns
        self.assertEqual([(a["id"], a["name"], a["also"], a["messages"]) for a in self.collector.accounts()["whatsapp"]],
                         [(ROBIN, "pixelfox", ["+447700900002"], 1), (other, "Robin", ["+447700900004"], 1)])
        found = self.collector.whatsapp_talk(date(2026, 7, 15), "pixelfox")
        self.assertEqual(found["account"], {"kind": "whatsapp", "id": ROBIN, "linked": False})
        self.collector.contacts.save("", "Robin", "", {"whatsapp": [{"id": ROBIN, "name": "pixelfox"}]})
        self.assertEqual(len(self.collector.whatsapp_talk(date(2026, 7, 15), "pixelfox")["messages"]), 1)  # the page has the old name still
        self.collector.rename_chats()
        self.assertIn("- 12:31 Robin: 1 message\n- 13:00 Robin (+447700900004): 1 message", self.page(15))
        self.assertLess((self.root / "2026/07/15/whatsapp.md").stat().st_mtime_ns - before, 10**7)  # so no summary is written again
        self.assertTrue(self.collector.whatsapp_talk(date(2026, 7, 15), "Robin")["account"]["linked"])
        club = self.collector.whatsapp_talk(date(2026, 7, 15), "Book Club")
        self.assertEqual((club["messages"][0]["who"], club["account"]), ("Robin", None))

    def test_someones_own_page(self):
        self.save(("2026-07-15T12:31", ROBIN, None, "hello"), ("2026-07-16T02:00", ROBIN, ROBIN, "hi"), ("2026-07-18T14:02", CLUB, ROBIN, "all"),
                  names={ROBIN: "Robin"})
        self.assertEqual(self.collector.about_account("whatsapp", ROBIN), {
            "name": "Robin", "also": ["+447700900002"], "mine": 1, "theirs": 1, "first": "2026-07-15", "last": "2026-07-15"})
        self.assertEqual(self.collector.about_account("whatsapp", ALEX), {"name": "+447700900003", "also": []})

    def test_the_page_asks_for_it(self):
        self.save(("2026-07-15T12:31", ROBIN, None, "hello"), names={ROBIN: "Robin"})
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(Diary(self.root), "", self.collector))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        body = json.dumps({"day": "2026-07-15", "source": "whatsapp", "name": "Robin"}).encode()
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/api/conversation", body, {"X-Aboleth": "1"})
        with urllib.request.urlopen(request) as reply:
            self.assertEqual(json.load(reply)["messages"][0]["text"], "hello")

    def test_how_its_going(self):
        def state():
            return self.collector.connected()["whatsapp"], next(r["state"] for r in self.collector.connections() if r["name"] == "WhatsApp")
        self.assertEqual(state(), ("off", "off"))
        self.assertIn("off", self.collector.check()["WhatsApp"])
        self.save()
        self.assertEqual(state(), ("on", "starting"))
        self.save(seen=str(int(self.now) - 60))
        self.assertEqual(state(), ("on", "on"))
        self.save(seen=str(int(self.now) - 86400))
        self.assertEqual(state()[1], "problem")
        self.save(("2026-07-15T12:31", ROBIN, None, "hello"), problem="it was unlinked")
        self.assertEqual(state(), ("it was unlinked", "problem"))
        self.assertIn("1 messages from you", self.collector.check()["WhatsApp"])

    def test_claude_gets_none_of_it(self):
        self.save(("2026-07-15T12:31", ROBIN, None, "sesame"), names={ROBIN: "Robin"})
        self.collector.run()
        whole, day = self.collector.diary, date(2026, 7, 15)
        (self.root / "2026/07/15/entry.md").write_text("---\nday: 2026-07-15\n---\n\nPlain words.\n")
        whole.annotate(day, "whatsapp", "12:31 Robin: 1 message", "", "about the cake")
        diary, stats = for_claude(whole, None, ())
        self.assertIn("Robin", collected(whole, Stats(whole), day))
        sent = [collected(diary, stats, day)]
        look = Lookups(whole, Stats(whole), {}, date(2026, 7, 20))
        for asked in ({"what": "days", "from": "2026-07-15", "to": "2026-07-15", "sources": ["all"]},
                      {"what": "search", "words": ["Robin", "cake", "sesame", "Plain"], "sources": ["all"]}):
            sent.append(look.run(tidy_lookup(asked)))
        self.assertIn("Plain words", sent[1])
        prompts = []

        def ask(*args):
            prompts.append("\n".join(map(str, args)))
            raise RuntimeError("that's enough")

        with self.assertRaises(RuntimeError):
            Summariser(diary, ask, say=lambda *_: None).write("day", day, date(2026, 7, 20))
        for secret in ("Robin", "cake", "sesame"):  # the search says which words it found nothing for
            self.assertIn(f'"{secret}" in entries: never', sent[2])
        sent[2] = sent[2].split("Days 1 to 1")[1]
        for text in (*sent, *prompts):
            for secret in ("Robin", "cake", "sesame", "WhatsApp", "whatsapp", "4477"):
                self.assertNotIn(secret, text)


if __name__ == "__main__":
    unittest.main()
