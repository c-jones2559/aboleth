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
from chats import Chats  # noqa: E402
from collect import TALK, Collector  # noqa: E402
from discord_history import id_at  # noqa: E402
from server import make_handler  # noqa: E402
from settings import for_claude  # noqa: E402
from standins import StandIns  # noqa: E402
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
        found = self.collector.saved_talk("whatsapp", date(2026, 7, 15), "Book Club")
        self.assertEqual([(m["at"], m["who"], m["mine"], m["text"]) for m in found["messages"]],
                         [("12:31", "", True, "hello"), ("12:32", "Robin", False, "hi"), ("12:33", "Someone", False, "hey")])
        self.assertIsNone(found["more"])
        with self.assertRaises(ValueError):
            self.collector.saved_talk("whatsapp", date(2026, 7, 15), "Robin")  # nothing was written to them
        self.save(*[("2026-07-15T13:00", CLUB, None, f"{n}") for n in range(TALK)])
        found = self.collector.saved_talk("whatsapp", date(2026, 7, 15), "Book Club")
        rest = self.collector.saved_talk("whatsapp", date(2026, 7, 15), "Book Club", found["more"])
        self.assertEqual((len(found["messages"]), [m["text"] for m in rest["messages"]], rest["more"]), (TALK, ["197", "198", "199"], None))

    def test_names_from_contacts(self):
        other = "447700900004@s.whatsapp.net"
        self.save(("2026-07-15T12:31", ROBIN, None, "hello"), ("2026-07-15T13:00", other, None, "hi"), ("2026-07-15T14:00", CLUB, ROBIN, "hey"),
                  ("2026-07-15T14:01", CLUB, None, "yo"), names={ROBIN: "pixelfox", other: "Robin", CLUB: "Book Club"})
        self.collector.run()
        before = (self.root / "2026/07/15/whatsapp.md").stat().st_mtime_ns
        self.assertEqual([(a["id"], a["name"], a["also"], a["messages"]) for a in self.collector.accounts()["whatsapp"]],
                         [(ROBIN, "pixelfox", ["+447700900002"], 1), (other, "Robin", ["+447700900004"], 1)])
        found = self.collector.saved_talk("whatsapp", date(2026, 7, 15), "pixelfox")
        self.assertEqual(found["account"], {"kind": "whatsapp", "id": ROBIN, "linked": False})
        self.collector.contacts.save("", "Robin", "", {"whatsapp": [{"id": ROBIN, "name": "pixelfox"}]})
        self.assertEqual(len(self.collector.saved_talk("whatsapp", date(2026, 7, 15), "pixelfox")["messages"]), 1)  # the page has the old name still
        self.collector.rename_chats()
        self.assertIn("- 12:31 Robin: 1 message\n- 13:00 Robin (+447700900004): 1 message", self.page(15))
        self.assertLess((self.root / "2026/07/15/whatsapp.md").stat().st_mtime_ns - before, 10**7)  # so no summary is written again
        self.assertTrue(self.collector.saved_talk("whatsapp", date(2026, 7, 15), "Robin")["account"]["linked"])
        club = self.collector.saved_talk("whatsapp", date(2026, 7, 15), "Book Club")
        self.assertEqual((club["messages"][0]["who"], club["account"]), ("Robin", None))

    def test_someones_own_page(self):
        self.save(("2026-07-15T12:31", ROBIN, None, "hello"), ("2026-07-16T02:00", ROBIN, ROBIN, "hi"), ("2026-07-18T14:02", CLUB, ROBIN, "all"),
                  names={ROBIN: "Robin"})
        self.assertEqual(self.collector.about_account("whatsapp", ROBIN), {
            "name": "Robin", "also": ["+447700900002"], "mine": 1, "theirs": 1, "first": "2026-07-15", "last": "2026-07-15"})
        self.assertEqual(self.collector.about_account("whatsapp", ALEX), {"name": "+447700900003", "also": []})

    def test_the_latest_messages(self):
        self.save(*((f"2026-07-15T12:{n:02}", ROBIN, ROBIN if n % 2 else None, f"{n}") for n in range(25)), ("2026-07-16T12:00", CLUB, None, "no"),
                  names={ROBIN: "Robin"})
        first = self.collector.latest("whatsapp", ROBIN)
        self.assertEqual([m["text"] for m in first["messages"]], [f"{n}" for n in range(5, 25)])
        self.assertEqual((first["messages"][0]["who"], first["messages"][0]["day"], first["messages"][1]["mine"]), ("Robin", "2026-07-15", True))
        then = self.collector.latest("whatsapp", ROBIN, first["more"])
        self.assertEqual(([m["text"] for m in then["messages"]], then["more"]), (["0", "1", "2", "3", "4"], None))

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

    def entry(self):
        (self.root / "2026/07/15/entry.md").write_text("---\nday: 2026-07-15\n---\n\nPlain words.\n")

    def ask(self, off=(), **asked):
        whole = self.collector.diary
        look = Lookups(whole, Stats(whole), {}, date(2026, 7, 20), Chats(self.file.parent), self.collector, off, self.collector.whatsapp)
        found = look.run(tidy_lookup(asked, off))
        self.assertNotRegex(found, r"\d{8}")  # no whole phone number, whatever was asked
        return found

    def test_ask_gets_it_with_names_and_no_numbers(self):
        other = "447700910003@s.whatsapp.net"  # ends like Alex's
        self.save(("2026-07-15T12:31", ROBIN, None, "sesame for @447700900003"), ("2026-07-15T12:32", ROBIN, ROBIN, "ok"),
                  ("2026-07-15T13:00", CLUB, ALEX, "sesame?"), ("2026-07-15T13:01", other, None, "I'm with +447700900003"),
                  names={ROBIN: "Robin", CLUB: "Book Club"})
        self.collector.chats.ready("1")
        self.collector.chats.add([(id_at(at("2026-07-15T12:31") + 30), "Friend", "2", "2", "sesame too", "[]")])
        self.collector.contacts.save("", "", "Robin", {"whatsapp": [{"id": ROBIN, "name": "Robin"}], "discord": [{"id": "2", "name": "pixelfox"}]})
        self.collector._save_discord([("discord message", "9", at("2026-07-15T12:31"), at("2026-07-15T12:31"), {"to": ["Friend", "2"]})], {},
                                     [("Friend", "2", "pixelfox", None)])
        self.collector.run()
        self.entry()
        self.collector.diary.annotate(date(2026, 7, 15), "whatsapp", "13:01 +447700910003: 1 message", "", "about the cake")
        # Both apps in the order it was said, and one person in both.
        found = self.ask(what="chats", names=["Robin"])
        self.assertIn("[2026-07-15 Wed, Robin on WhatsApp]\n12:31 You: sesame for @number ending 00003\n"
                      "[2026-07-15 Wed, Robin on Discord]\n12:31 Robin: sesame too\n"
                      "[2026-07-15 Wed, Robin on WhatsApp]\n12:32 Robin: ok", found)
        self.assertIn("Sent by: Robin 2, You 1", found)
        found = self.ask(what="chats", words=["sesame"], sources=["whatsapp"], order="latest")
        self.assertIn("2 messages, from", found)
        self.assertIn("Page 1, latest first:\n[2026-07-15 Wed, Book Club on WhatsApp]\n13:00 number ending 00003: sesame?", found)
        self.assertIn("13:01 You: I'm with number ending 00003", self.ask(what="chats", names=["number ending 10003"]))
        day = {"from": "2026-07-15", "to": "2026-07-15", "sources": ["all"]}
        self.assertIn("2 WhatsApp messages, most to ", self.ask(what="totals", **day))
        self.assertIn('"ending 10003" in WhatsApp messages: 1 day, 1 messages', self.ask(what="search", words=["ending 10003"], **day))
        found = self.ask(what="days", **day)
        self.assertIn("- 13:01 number ending 10003: 1 message", found)
        self.assertIn("about the cake", found)

        # Switched off, there's nothing of it, and Discord is still there.
        found = self.ask(["whatsapp"], what="days", **day) + self.ask(["whatsapp"], what="chats", words=["sesame"])
        self.assertIn("sesame too", found)
        for word in ("WhatsApp", "whatsapp", "cake", "ending", "sesame for"):
            self.assertNotIn(word, found)

    def summarise(self, day=15, off=(), **options):
        """What's sent for a day, and the points on the page."""
        sent = []

        def ask(instructions, material, shape, model):
            sent.append(f"{instructions}\n{material}")
            answer = {key: "" for key in shape["properties"]}
            return {**answer, "title": "A day", "text": "You did things.", **({"whatsapp": "You told Friend-1 about sesame."} if "whatsapp" in answer else {})}, "made-up", {}

        diary, _ = for_claude(self.collector.diary, None, off)
        Summariser(diary, ask, say=lambda *_: None, calendar=self.collector, whatsapp=self.collector.whatsapp, **options).night(date(2026, 7, 20))
        found = diary.summary("day", date(2026, 7, day))
        return "\n".join(sent), found and found["points"]

    def chat(self):
        self.save(("2026-07-15T12:31", ROBIN, None, "the sesame is for Alex, not @447700900003"), ("2026-07-15T12:32", ROBIN, ROBIN, "ok"),
                  ("2026-07-15T12:33", ROBIN, None, "[photo]"), ("2026-07-15T13:00", CLUB, ALEX, "hi Robin, I'm on +447700900004"),
                  ("2026-07-15T13:01", CLUB, None, "see you there"), ("2026-07-15T13:02", "447700900004@s.whatsapp.net", None, "hello"),
                  ("2026-07-15T13:03", ALEX, ALEX, "nobody answered"),
                  names={ROBIN: "Robin", ALEX: "Alex Reed", CLUB: "Book Club"}, seen=f"{at('2026-07-20T11:00')}")
        self.collector.run()
        self.entry()

    def test_summaries_get_it_without_names_or_numbers(self):
        self.chat()
        self.collector.diary.annotate(date(2026, 7, 15), "whatsapp", "12:31 to 12:33 Robin: 2 messages", "", "about the cake")
        sent, points = self.summarise()
        self.assertIn("From WhatsApp chats:", sent)
        self.assertIn("You: the sesame is for Friend-", sent)
        self.assertIn("whatsapp: messages 4", sent)
        self.assertIn('The "whatsapp" field is one short sentence', sent)
        for secret in ("Robin", "Alex", "Reed", "Book Club", "4477", "g.us", "cake", "[photo]", "nobody answered", "Discord"):
            self.assertNotIn(secret, sent)
        self.assertIn("WhatsApp", dict(points))
        self.assertEqual(self.summarise()[0], "")  # it's done

    def test_the_switch(self):
        self.chat()
        diary, stats = for_claude(self.collector.diary, None, ("whatsapp",))
        self.assertNotIn("whatsapp", collected(diary, stats, date(2026, 7, 15)))
        self.assertNotIn("whatsapp", stats.day(date(2026, 7, 15)))

    def test_it_waits_until_the_day_has_all_come_in(self):
        self.chat()
        self.save(seen=f"{at('2026-07-15T20:00')}")
        self.assertNotIn("sesame", self.summarise()[0])
        self.save(seen=f"{at('2026-07-20T11:00')}")
        self.assertIn("sesame", self.summarise()[0])
        self.assertEqual(self.summarise()[0], "")

    def test_old_days_are_written_again_for_it(self):
        folder = self.root / "2026/07/02"
        folder.mkdir(parents=True)
        (folder / "entry.md").write_text("---\nday: 2026-07-02\n---\n\nAn old day.\n")
        summariser = Summariser(self.collector.diary, lambda *_: ({"title": "a", "text": "b"}, "made-up", {}), say=lambda *_: None)
        summariser.write("day", date(2026, 7, 2), date(2026, 7, 20))
        self.save(("2026-07-02T12:31", ROBIN, None, "sesame"), names={ROBIN: "Robin"}, seen=f"{at('2026-07-20T11:00')}")
        self.collector.run()
        later = Summariser(self.collector.diary, None, calendar=self.collector, whatsapp=self.collector.whatsapp)
        self.assertEqual(later.new_data(date(2026, 7, 2)), ["whatsapp"])
        self.assertTrue(later.needs("day", date(2026, 7, 2), date(2026, 7, 20)))

        # One that had WhatsApp is written again if an import brings more of it, but not for a photo.
        later.ask = lambda *_: ({"title": "a", "text": "b"}, "made-up", {})
        later.say = lambda *_: None
        later.write("day", date(2026, 7, 2), date(2026, 7, 20))
        self.assertFalse(later.needs("day", date(2026, 7, 2), date(2026, 7, 20)))
        self.save(("2026-07-02T12:10", ALEX, None, "older"), names={ALEX: "Alex"}, seen=f"{at('2026-07-20T11:00')}")
        self.collector.run()
        self.assertTrue(later.needs("day", date(2026, 7, 2), date(2026, 7, 20)))

    def test_old_days_with_only_photos_are_left_alone(self):
        folder = self.root / "2026/07/02"
        folder.mkdir(parents=True)
        (folder / "entry.md").write_text("---\nday: 2026-07-02\n---\n\nAn old day.\n")
        summariser = Summariser(self.collector.diary, lambda *_: ({"title": "a", "text": "b"}, "made-up", {}), say=lambda *_: None)
        summariser.write("day", date(2026, 7, 2), date(2026, 7, 20))
        self.save(("2026-07-02T12:31", ROBIN, None, "[photo]"), names={ROBIN: "Robin"}, seen=f"{at('2026-07-20T11:00')}")
        self.collector.run()
        later = Summariser(self.collector.diary, None, calendar=self.collector, whatsapp=self.collector.whatsapp)
        self.assertFalse(later.needs("day", date(2026, 7, 2), date(2026, 7, 20)))

    def test_one_person_on_both_apps(self):
        other = "447700900004@s.whatsapp.net"
        now = self.now - 5 * 86400
        self.collector._save_discord([("discord message", "1", now, now, {"to": ["Friend", "2"]})], None,
                                     [("Friend", "2", "pixelfox", None, None), ("Group", "9", "Chess", None, None)])
        self.save(("2026-07-15T12:31", ROBIN, None, "hello"), ("2026-07-15T12:40", other, None, "hi"), names={ROBIN: "Rob", other: "pixelfox"})
        self.collector.contacts.save("", "Robin", "", {"discord": [{"id": "2", "name": ""}], "whatsapp": [{"id": ROBIN, "name": ""}]})
        self.collector.run()
        names = StandIns(self.root)
        self.assertEqual(names.place("Friend", "2"), names.place("Friend", ROBIN))
        self.assertEqual(names.lines(["12:31 Robin: 1 message", "12:40 pixelfox: 1 message"], "whatsapp"),
                         ["12:31 Friend-1: 1 message", f"12:40 {names.place('Friend', other)}: 1 message"])
        self.assertNotEqual(names.place("Friend", other), "Friend-1")
        self.assertEqual([a["id"] for a in self.collector.accounts()["discord"]], ["2"])
        self.assertEqual(self.collector.known_chats()[1], ["9"])

    def test_someone_who_never_got_a_reply_can_be_linked(self):
        other = "447700900004@s.whatsapp.net"
        self.save(("2026-07-15T12:00", ROBIN, ROBIN, "hello?"), ("2026-07-15T12:30", ALEX, None, "hi"), names={other: "Only in the phone"})
        self.assertEqual([(a["id"], a["messages"], a["wrote"]) for a in self.collector.accounts()["whatsapp"]],
                         [(ALEX, 1, True), (ROBIN, 0, True), (other, 0, False)])

    def test_going_through_the_messages(self):
        self.save(*((f"2026-07-15T12:{n:02}", CLUB, None if n % 2 else ROBIN, f"Number {n}") for n in range(9)), ("2026-07-15T11:00", ALEX, None, "late to come in"))
        with mock.patch("whatsapp.CHUNK", 2):
            def texts(**how):
                return [m.text for m in self.collector.whatsapp.messages(at("2026-07-15T10:00"), at("2026-07-15T12:08"), **how)]

            self.assertEqual(texts(), ["late to come in", *(f"Number {n}" for n in range(8))])
            self.assertEqual(texts(newest=True), texts()[::-1])
            self.assertEqual(texts(words=["number 3", "LATE"]), ["late to come in", "Number 3"])
            self.assertEqual(texts(to=("Friend", ALEX)), ["late to come in"])
        first = next(self.collector.whatsapp.messages(0, self.now, ("Group", CLUB)))
        self.assertEqual((first.to, first.by, first.mine, first.files), (["Group", CLUB], ROBIN, False, []))

    def test_numbers_and_trends(self):
        self.chat()
        stats = Stats(self.collector.diary)
        self.assertEqual(stats.overview("week", date(2026, 7, 15), date(2026, 7, 20))["whatsapp"],
                         {"total": 4, "top": [["Robin", 2], ["Book Club", 1], ["+447700900004", 1]]})


if __name__ == "__main__":
    unittest.main()
