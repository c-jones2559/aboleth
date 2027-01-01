import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import closing
from datetime import date, datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from ask import Lookups, tidy_lookup  # noqa: E402
from collect import Collector  # noqa: E402
from contacts import Contacts, about, parse, write  # noqa: E402
from discord_history import id_at  # noqa: E402
from server import make_handler  # noqa: E402
from standins import Register, StandIns, link  # noqa: E402
from stats import Stats  # noqa: E402
from store import Diary  # noqa: E402
from summarise import Summariser, collected  # noqa: E402

DAY = date(2026, 3, 11)
TEXT = """# Contacts

My own words.

## Robin
- person: Robin
- discord: 2 (pixelfox)
- birthday: in June

## Moss
- discord: 3
"""


def account(number, name=""):
    return {"id": number, "name": name}


class ContactsTest(unittest.TestCase):
    """Everyone here is made up."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "diary"
        self.diary = Diary(self.root)
        (self.root / "activities.md").write_text("## People\n\n- Robin (aka Rob)\n- Robyn\n\n## Games\n\n- chess\n")
        self.contacts = Contacts(self.diary)
        self.collector = Collector(self.diary, {"ABOLETH_TZ": "Europe/London", "ABOLETH_CHATS": temp.name})

    def fill(self, *messages):
        """Messages from them, as (time, kind, id), and the same ones kept with what was said."""
        register = Register()
        for number, name, also in (("2", "pixelfox", "pixel.fox"), ("3", "Mossy", "moss3"), ("4", "foxalt", "pixel2"), ("5", "Robin", "robin5")):
            register.give("Friend", number, name, also=also)
        register.give("Group", "9", "Chess Night")
        rows = []
        with closing(self.collector._open()) as db, db:
            self.collector._set_note(db, "discord names", register.known)
            for n, (when, kind, number) in enumerate(messages):
                moment = datetime.fromisoformat(when).replace(tzinfo=self.collector.zone).timestamp()
                key = id_at(moment) + n
                self.collector._add(db, "discord message", str(key), moment, moment, {"to": [kind, number]})
                rows.append((key, kind, number, "1", f"hello {n}", "[]"))
        self.collector.chats.ready("1")
        self.collector.chats.add(rows)
        self.collector.rename_chats()

    def file(self):
        return (self.diary.folder(DAY) / "discord.md").read_text()

    def test_the_file(self):
        self.assertEqual(write(*parse(TEXT)), TEXT)
        self.contacts.path.write_text(TEXT)
        self.assertEqual([(c["name"], c["person"], c["aliases"]) for c in self.contacts.read()], [("Robin", "Robin", ["Rob"]), ("Moss", "", [])])
        self.contacts.save("Moss", "Moss", "", {"discord": [account("3", "Mossy")], "whatsapp": [account("44@s.example", "M")]})
        self.assertEqual(self.contacts.path.read_text(), TEXT.replace("- discord: 3\n", "- discord: 3 (Mossy)\n- whatsapp: 44@s.example (M)\n"))
        self.assertEqual((self.contacts.name("whatsapp", "44@s.example"), self.contacts.name("discord", "99")), ("Moss", None))
        self.contacts.save("Robin", "", "Robin", {"discord": [account("2", "pixelfox")]})
        self.assertIn("- birthday: in June", self.contacts.path.read_text())
        self.contacts.remove("Moss")
        self.assertEqual([c["name"] for c in self.contacts.read()], ["Robin"])

    def test_what_isnt_allowed(self):
        self.contacts.save("", "", "Robin", {"discord": [account("2", "pixelfox")]})
        before = self.contacts.path.read_text()
        for args, words in ((("", "", "", {"discord": [account("3")]}), "Choose a person"),
                            (("", "Moss", "", {}), "at least one"),
                            (("", "Moss", "", {"discord": [account("2")]}), "already linked to Robin"),
                            (("", "robin", "", {"discord": [account("3")]}), "already a contact called Robin"),
                            (("", "Moss, Al", "", {"discord": [account("3")]}), "comma"),
                            (("", "x" * 61, "", {"discord": [account("3")]}), "too long"),
                            (("", "Moss", "", {"pigeon": [account("3")]}), "no such kind"),
                            (("", "Moss", "", {"discord": [account("3\n## Al")]}), "right shape"),
                            (("Gone", "Moss", "", {"discord": [account("3")]}), "has changed")):
            with self.subTest(words), self.assertRaisesRegex(ValueError, words):
                self.contacts.save(*args)
        self.assertEqual(self.contacts.path.read_text(), before)

    def test_a_renamed_person_keeps_their_contact(self):
        self.contacts.save("", "", "Robin", {"discord": [account("2")]})
        text = self.diary.activities_path.read_text()
        self.diary.activities_path.write_text(text.replace("- Robin (aka Rob)", "- Robin Hood (aka Rob, Robin)"))
        self.assertEqual(self.contacts.name("discord", "2"), "Robin Hood")

    def test_chats_get_the_name(self):
        self.fill(("2026-03-11T10:00", "Friend", "2"), ("2026-03-11T11:00", "Friend", "5"), ("2026-03-11T12:00", "Friend", "4"))
        path = self.diary.folder(DAY) / "discord.md"
        self.assertIn("- 10:00 pixelfox: 1 message", self.file())
        old = datetime(2026, 3, 12).timestamp()
        os.utime(path, (old, old))
        self.contacts.save("", "", "Robin", {"discord": [account("2")]})
        self.collector.rename_chats()
        # Someone else who's called that on Discord can't be taken for them.
        self.assertIn("- 10:00 Robin: 1 message\n- 11:00 Robin (robin5): 1 message\n- 12:00 foxalt: 1 message\n", self.file())
        self.assertLess(path.stat().st_mtime, old + 1)  # so the summary isn't written again
        self.assertNotEqual(path.stat().st_mtime, old)  # but what's remembered about the file is
        self.contacts.save("Robin", "", "Robin", {"discord": [account("2"), account("4")]})
        self.collector.rename_chats()
        self.assertIn("- 10:00 to 12:00 Robin: 2 messages\n", self.file())
        found = self.collector.conversation(DAY, "Robin")
        self.assertEqual([m["text"] for m in found["messages"]], ["hello 0", "hello 2"])
        self.assertTrue(found["account"]["linked"])
        self.assertEqual([m["text"] for m in self.collector.conversation(DAY, "Robin (robin5)")["messages"]], ["hello 1"])
        self.assertEqual([m["text"] for m in self.collector.conversation(DAY, "foxalt")["messages"]], ["hello 2"])  # a page from before
        self.contacts.remove("Robin")
        self.collector.rename_chats()
        self.assertIn("- 10:00 pixelfox: 1 message\n- 11:00 Robin: 1 message\n", self.file())

    def test_two_accounts_read_a_page_at_a_time(self):
        self.contacts.save("", "", "Robin", {"discord": [account("2"), account("4")]})
        start = datetime.fromisoformat("2026-03-11T10:00")
        self.fill(*((f"{start + timedelta(seconds=20 * n):%Y-%m-%dT%H:%M:%S}", "Friend", "4" if n % 3 else "2") for n in range(700)))
        said, after = [], 0
        while after is not None:
            page = self.collector.conversation(DAY, "Robin", after)
            said += [m["text"] for m in page["messages"]]
            after = page["more"]
        self.assertEqual(said, [f"hello {n}" for n in range(700)])

    def test_nobody_is_ever_ticked(self):
        self.diary.folder(DAY).mkdir(parents=True)
        entry = self.diary.folder(DAY) / "entry.md"
        entry.write_text("---\nday: 2026-03-11\npeople: [Robyn]\n---\n\nHi.\n")
        before = entry.read_bytes(), self.diary.activities_path.read_bytes()
        self.fill(("2026-03-11T10:00", "Friend", "2"), ("2026-03-12T10:00", "Friend", "2"))
        self.contacts.save("", "", "Robin", {"discord": [account("2")]})
        self.collector.rename_chats()
        self.assertEqual((entry.read_bytes(), self.diary.activities_path.read_bytes()), before)
        self.assertEqual(list(self.diary.catalogue("people")), ["Robyn"])

    def test_what_claude_gets(self):
        self.fill(("2026-03-11T10:00", "Friend", "2"), ("2026-03-11T12:00", "Friend", "4"))
        before = collected(self.diary, Stats(self.diary), DAY)
        self.contacts.save("", "", "Robin", {"discord": [account("2")]})
        self.collector.rename_chats()
        self.assertEqual(collected(self.diary, Stats(self.diary), DAY), before)  # which is also why no summary is out of date
        self.contacts.save("Robin", "", "Robin", {"discord": [account("2"), account("4")]})
        self.collector.rename_chats()
        names = StandIns(self.root)
        self.assertEqual((names.place("Friend", "2"), names.place("Friend", "4")), ("Friend-1", "Friend-1"))
        for real in ("Robin", "Rob", "pixelfox", "pixel.fox", "foxalt"):
            self.assertEqual(names.said(f"ask {real} first"), "ask Friend-1 first")
            self.assertEqual(names.hide(f"ask {real} first"), "ask Friend-1 first")
            self.assertEqual(names.find(real), ["Friend-1"])
        self.assertEqual(names.show("Friend-1, Friend-3", names.names), "Robin, Robin")  # the second from before they were joined
        sent = collected(self.diary, Stats(self.diary), DAY) + Summariser(self.diary, chats=self.collector.chats, calendar=self.collector).chat_material(DAY)
        self.assertIn("Friend-1: 2 messages", sent)
        self.assertEqual(sent.count("[Friend-1, 1 of 1 messages]"), 2)
        for real in ("Robin", "pixel", "fox"):
            self.assertNotIn(real, sent)
        # Ask gets the name that was chosen, for both accounts.
        look = Lookups(self.diary, Stats(self.diary), {}, DAY, self.collector.chats, self.collector, frozenset())
        for name in ("Robin", "pixelfox"):
            found = look.run(tidy_lookup({"what": "chats", "names": [name]}))
            self.assertIn("Sent by: You 2", found)
            self.assertIn(", Robin on Discord]", found)
        self.assertIn("2 Discord messages, most to Robin 2", look.run(tidy_lookup({"what": "totals", "sources": ["discord"], "by": "all"})))

    def test_linking_leaves_the_rest_as_it_was(self):
        register = Register()
        register.give("Friend", "2", "pixelfox", also="pixel.fox")
        register.give("Friend", "3", "Mossy")
        before = json.dumps(register.known)
        found = link(register.known, [{"name": "Al, B", "aliases": [], "accounts": {"discord": [account("2"), account("404")]}}])
        self.assertEqual(found["names"], {"Friend-1": "Al B", "Friend-2": "Mossy"})
        self.assertEqual(json.dumps(register.known), before)
        self.assertEqual({k: v for k, v in link(register.known, []).items() if k != "same"}, register.known)

    def test_someones_own_page(self):
        for day, people, rating in ((9, "Rob, Robyn", 8), (10, "Robin", 6), (11, "Robin, Robyn", 7), (12, "Robyn", 2), (13, "Moss", "")):
            path = self.diary.folder(date(2026, 3, day)) / "entry.md"
            self.diary._write(path, f"---\nday: 2026-03-{day:02}\nrating: {rating}\npeople: [{people}]\n---\n\nHi.\n")
        self.fill(("2026-03-11T10:00", "Friend", "2"), ("2026-03-14T02:00", "Friend", "2"), ("2026-03-12T10:00", "Friend", "5"))
        self.collector.chats.add([(id_at(datetime(2026, 3, 12, 9).timestamp()), "Friend", "2", "2", "hi", "[]")])
        stats, today = Stats(self.diary), date(2026, 3, 20)
        found = about(self.diary, stats, "Robin", today)
        self.assertEqual((found["days"], found["first"], found["latest"][0], found["rating"], found["usual"], found["others"], found["contact"]),
                         (3, "2026-03-09", ["2026-03-11", 7], 7, 5.75, [("Robyn", 2)], None))  # someone else on Discord is called Robin
        self.assertIsNone(found["calls"])
        self.contacts.save("", "", "Robin", {"discord": [account("2", "pixelfox")]})
        found = about(self.diary, stats, "Robin", today, self.collector.about_account)
        self.assertEqual(found["accounts"]["discord"], [{"id": "2", "name": "pixelfox", "also": ["pixel.fox"], "mine": 2, "theirs": 1,
                                                         "first": "2026-03-11", "last": "2026-03-13"}])
        (self.diary.folder(DAY) / "discord.md").write_text("---\nday: 2026-03-11\n---\n\n- 19:00 Call with Robin, Mossy (1h 20m)\n")
        self.assertEqual(about(self.diary, stats, "Robin", today)["calls"], {"days": 1, "minutes": 80, "last": "2026-03-11"})
        self.assertEqual(about(self.diary, stats, "Moss", today)["days"], 1)  # only ever in an entry
        self.contacts.save("", "Tea", "", {"discord": [account("3", "Mossy")]})
        self.assertEqual([about(self.diary, stats, "Tea", today)[key] for key in ("person", "days", "rating")], [False, 0, None])
        self.assertIsNone(about(self.diary, stats, "Nobody", today))

    def test_the_latest_messages(self):
        start = datetime.fromisoformat("2026-03-11T22:00")
        self.fill(*((f"{start + timedelta(minutes=10 * n):%Y-%m-%dT%H:%M:%S}", "Friend", "2") for n in range(45)), ("2026-03-14T10:00", "Friend", "3"))
        self.collector.chats.add([(id_at(datetime(2026, 3, 13).timestamp()), "Friend", "2", "2", "it's <@5>", "[]")])
        said, skip = [], 0
        while skip is not None:
            page = self.collector.latest("discord", "2", skip)
            said, skip = [m["text"] for m in page["messages"]] + said, page["more"]
        self.assertEqual(said, [f"hello {n}" for n in range(45)] + ["it's @Robin"])
        last = self.collector.latest("discord", "2")["messages"][-1]
        self.assertEqual((last["day"], last["at"], last["who"], last["mine"]), ("2026-03-13", "00:00", "pixelfox", False))
        self.assertEqual(self.collector.latest("discord", "99"), {"messages": [], "more": None})

    def test_the_page(self):
        self.fill(("2026-03-11T10:00", "Friend", "2"), ("2026-03-11T10:01", "Friend", "2"), ("2026-03-11T12:00", "Group", "9"))
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.diary, "pass", self.collector))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        address, cookie = f"http://127.0.0.1:{server.server_port}", ""

        def ask(path, body=None):
            request = urllib.request.Request(address + path, body and json.dumps(body).encode(), {"X-Aboleth": "1", "Cookie": cookie})
            with urllib.request.urlopen(request) as reply:
                return json.load(reply), reply.headers

        change = {"op": "save", "key": "", "name": "", "person": "Robin", "accounts": {"discord": [account("2", "pixelfox")]}}
        for path, body in (("/api/contacts", None), ("/api/contacts", change), ("/api/messages", {"kind": "discord", "id": "2"})):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                ask(path, body)
            self.assertEqual(caught.exception.code, 401)
        cookie = ask("/api/login", {"password": "pass"})[1]["Set-Cookie"].split(";")[0]
        self.assertEqual(len(ask("/api/messages", {"kind": "discord", "id": "2"})[0]["messages"]), 2)
        found = ask("/api/contacts")[0]
        self.assertEqual([p["name"] for p in found["people"]], ["Robin", "Robyn"])
        self.assertEqual(found["accounts"]["discord"][0], {"id": "2", "name": "pixelfox", "also": ["pixel.fox"], "messages": 2})
        self.assertEqual(found["contacts"], [])
        self.assertEqual(ask("/api/contacts", change)[0]["contacts"][0]["name"], "Robin")
        self.assertEqual(ask("/api/settings")[0]["contacts"], 1)
        with self.assertRaises(urllib.error.HTTPError) as caught:
            ask("/api/contacts", change)
        self.assertEqual(caught.exception.code, 400)
        page = ask("/api/contact", {"name": "Robin", "tz": "Europe/London"})[0]
        self.assertEqual((page["days"], page["accounts"]["discord"][0]["name"], page["accounts"]["discord"][0]["mine"]), (0, "pixelfox", 2))
        with self.assertRaises(urllib.error.HTTPError) as caught:
            ask("/api/contact", {"name": "Nobody"})
        self.assertEqual(caught.exception.code, 404)
        self.assertEqual(ask("/api/contacts", {"op": "remove", "key": "Robin"})[0]["contacts"], [])


if __name__ == "__main__":
    unittest.main()
