import contextlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from datetime import date, datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent.parent))

import instagram  # noqa: E402
from ask import Lookups, tidy_lookup  # noqa: E402
from collect import Collector  # noqa: E402
from instagram import Instagram, add, exports, my_name, words  # noqa: E402
from settings import Settings, for_claude  # noqa: E402
from stats import Stats  # noqa: E402
from store import Diary  # noqa: E402
from summarise import Summariser  # noqa: E402

# Everything here is made up.
ME, ROBIN, SAM = "Me Example", "Robin Ünal", "Sam Example"


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=ZoneInfo("Europe/London")).timestamp()


def broken(value):
    """Text the way Instagram's exports have it."""
    if isinstance(value, str):
        return value.encode().decode("latin-1")
    if isinstance(value, list):
        return [broken(item) for item in value]
    return {key: broken(item) for key, item in value.items()} if isinstance(value, dict) else value


def said(when, who, content=None, **more):
    return {"sender_name": who, "timestamp_ms": int(at(when) * 1000), **({} if content is None else {"content": content}),
            "is_geoblocked_for_viewer": False, **more}


def chat(title, *messages, people=None, **more):
    """Messages are given oldest first, and an export has the newest first."""
    return {"participants": [{"name": name} for name in people or (title, ME)], "messages": list(reversed(messages)), "title": title, **more}


class InstagramTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.root = self.folder / "diary"
        self.now = at("2026-07-20T12:00")
        for name in ("collect.time.time", "instagram.time.time"):
            clock = mock.patch(name, lambda: self.now)
            clock.start()
            self.addCleanup(clock.stop)
        self.collector = Collector(Diary(self.root), {"ABOLETH_TZ": "Europe/London", "ABOLETH_CHATS": temp.name})
        self.path = self.folder / "instagram.db"

    def export(self, chats, name="export.zip", made=(2026, 7, 18, 9, 0, 0)):
        """`chats` is {a chat's folder: what's in it, or the parts of it with the newest first}."""
        file = self.folder / "import" / name
        file.parent.mkdir(exist_ok=True)
        with zipfile.ZipFile(file, "w") as package:
            package.writestr("personal_information/personal_information.json", "not even JSON")
            for folder, parts in chats.items():
                for n, part in enumerate(parts if isinstance(parts, list) else [parts], 1):
                    package.writestr(zipfile.ZipInfo(f"your_instagram_activity/messages/{folder}/message_{n}.json", made), json.dumps(broken(part)))
        return file

    def add(self, chats, look=False, **more):
        return add(self.path, exports([self.export(chats, **more)]), look=look)

    def usual(self):
        return {
            "inbox/robin_111": chat(ROBIN, said("2026-07-15T12:31", ME, "sesame 🎉"), said("2026-07-15T12:32", ROBIN, "ok, it’s on"),
                                    said("2026-07-15T12:33", ME, "see you there")),
            "inbox/samexample_222": chat(SAM, said("2026-07-15T13:00", SAM, "hello"), said("2026-07-16T13:00", ME, "hi")),
            "message_requests/club_333": chat("Book Club", said("2026-07-15T14:00", SAM, "join us"), people=(ROBIN, SAM, ME), joinable_mode={}),
        }

    def saved(self):
        return [(m.to[1], m.mine, m.text) for m in Instagram(self.folder).messages(0, self.now)]

    def test_adding_an_export(self):
        self.add(self.usual(), look=True)
        self.assertFalse(self.path.exists())
        self.add(self.usual())
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.saved(), [
            ("111@instagram", True, "sesame 🎉"), ("111@instagram", False, "ok, it’s on"), ("111@instagram", True, "see you there"),
            ("222@instagram", False, "hello"), ("333@group.instagram", False, "join us"), ("222@instagram", True, "hi")])
        store = Instagram(self.folder)
        self.assertEqual(store.names()["111@instagram"], ROBIN)
        self.assertEqual(store.done, datetime.fromisoformat("2026-07-18T09:00+00:00").timestamp())
        before, renamed = self.saved(), store.renamed
        self.assertEqual(sum(len(rows) for *_, rows in self.add(self.usual())[0]), 0)
        self.assertEqual((self.saved(), store.renamed), (before, renamed))

    def test_a_newer_export_adds_only_what_is_new(self):
        chats = self.usual()
        self.add(chats)
        moved = chats.pop("message_requests/club_333")
        moved["participants"] = [{"name": SAM}, {"name": ME}]  # most people left, and it isn't a request any more
        del moved["joinable_mode"]
        moved["messages"].insert(0, said("2026-07-17T09:00", ME, "just us"))
        robin = chats["inbox/robin_111"]
        robin["title"] = robin["participants"][0]["name"] = "Instagram user"
        later = {"participants": robin["participants"], "title": robin["title"], "messages": [said("2026-07-17T10:00", ME, "gone?")]}
        new = self.add({**chats, "inbox/club_333": moved, "inbox/robin_111": [later, robin]}, name="newer.zip")[0]
        self.assertEqual({who: [row[5] for row in rows] for who, _, rows in new if rows}, {"333@group.instagram": ["just us"], "111@instagram": ["gone?"]})
        self.assertEqual(Instagram(self.folder).names()["111@instagram"], ROBIN)  # from before the account was gone

    def test_people_with_the_same_name_stay_apart(self):
        gone = "Instagram user"
        self.add({"inbox/a_10001": chat(gone, said("2026-07-15T12:00", ME, "a")), "inbox/b_10002": chat(gone, said("2026-07-15T12:01", ME, "b")),
                  "inbox/c_10003": chat(SAM, said("2026-07-15T12:02", ME, "c")), "inbox/d_10004": chat(SAM, said("2026-07-15T12:03", ME, "d"))})
        self.collector.run()
        page = (self.root / "2026/07/15/instagram.md").read_text()
        self.assertEqual(page.split("---\n\n")[1], "- 12:00 Instagram user 0001: 1 message\n- 12:01 Instagram user 0002: 1 message\n"
                                                   "- 12:02 Sam Example (0003): 1 message\n- 12:03 Sam Example (0004): 1 message\n")

    def test_what_counts_as_a_message(self):
        link = "https://www.instagram.com/reel/abc/"
        for content, more, found in (
                ("hello", {}, "hello"),
                ("Reacted ❤️ to your message ", {}, ""), ("Liked a message", {}, ""), ("Liked your hat", {}, "Liked your hat"),
                (None, {}, ""), ("Sam Example named the group Book Club.", {}, ""), ("Sam Example left the group.", {}, ""),
                ("A contact added you and Robin Ünal to the group.", {}, ""), ("A contact added Robin Ünal and Alex to the group.", {}, ""),
                ("A contact of the club left early", {}, "A contact of the club left early"),
                ("You left the group early, what happened", {}, "You left the group early, what happened"),
                ("Sam Example sent an attachment.", {}, "[attachment]"),
                ("Sam Example sent an attachment.", {"share": {"link": link, "share_text": "A [nice] cake", "original_content_owner": "cakes"}},
                 f"[reel from cakes: A nice cake] {link}"),
                ("look", {"share": {"link": "https://example.com/p"}}, "[shared link] https://example.com/p\nlook"),
                ("no", {"share": {"link": "javascript:alert(1)"}}, "[shared post]\nno"),
                (None, {"photos": [{}, {}], "videos": []}, "[2 photos]"), (None, {"audio_files": [{}]}, "[voice message]"),
                ("Sam Example started an audio call", {"call_duration": 60}, "")):
            self.assertEqual(words(broken(said("2026-07-15T12:00", SAM, content, **more)))[0], found)

    def test_notices_that_were_saved_are_taken_out(self):
        chats = self.usual()
        chats["message_requests/club_333"]["messages"].insert(0, said("2026-07-15T14:05", SAM, "A contact added you to the group."))
        chats["inbox/robin_111"]["messages"].insert(0, said("2026-07-16T12:00", ME, "You named the group Chess."))
        with mock.patch("instagram._DONE", "nothing"):
            self.assertEqual(len([row for *_, rows in self.add(chats)[0] for row in rows]), 8)
        self.collector.run()
        page = self.root / "2026/07/16/instagram.md"
        self.assertIn("messages: 2", page.read_text())
        before = self.saved()
        self.assertEqual(self.add(chats, look=True)[2], 2)
        self.assertEqual(self.saved(), before)
        self.assertEqual(self.add(chats)[2], 2)
        self.assertEqual(self.saved(), [row for row in before if "group" not in row[2]])
        self.assertEqual(self.add(chats)[2], 0)
        self.collector.run()
        self.assertIn("messages: 1", page.read_text())

    def test_who_is_me(self):
        package = exports([self.export({"inbox/a_1": chat(SAM, said("2026-07-15T12:00", ME, "a"))})])
        with self.assertRaisesRegex(ValueError, "--me"):
            my_name(package[0][1])
        self.assertEqual(len(add(self.path, package, ME)[0][0][2]), 1)

    def test_the_command(self):
        self.export(self.usual())
        with zipfile.ZipFile(self.folder / "import/something else.zip", "w") as other:
            other.writestr("messages/c1/messages.json", "[]")

        def run(*more):
            with mock.patch("sys.argv", ["instagram.py", f"{self.folder / 'import'}", "--chats", f"{self.folder}", *more]), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                instagram.main()
            return out.getvalue()

        self.assertIn("6 messages would be added: 6 in 2026", run("--look"))
        self.assertFalse(self.path.exists())
        said = run()
        self.assertIn("6 messages were added", said)
        self.assertNotIn("Robin", said)
        self.assertIn("0 messages would be added: nothing new", run("--look"))
        self.assertIn(ROBIN, run("--look", "--names"))

    def test_on_the_pages(self):
        self.add(self.usual())
        self.collector.run()
        self.assertEqual((self.root / "2026/07/15/instagram.md").read_text(),
                         "---\nday: 2026-07-15\nsource: Instagram\nmessages: 2\n---\n\n- 12:31 to 12:33 Robin Ünal: 2 messages\n")
        self.assertEqual(self.collector.connected()["instagram"], "on")
        self.assertIn("3 messages from you, 6 from everyone", self.collector.check()["Instagram"])
        found = self.collector.saved_talk("instagram", date(2026, 7, 15), ROBIN)
        self.assertEqual([m["who"] for m in found["messages"]], ["", ROBIN, ""])
        self.assertEqual(found["account"], {"kind": "instagram", "id": "111@instagram", "linked": False})
        self.assertEqual([(a["id"], a["messages"]) for a in self.collector.accounts()["instagram"]], [("111@instagram", 2), ("222@instagram", 1)])
        self.assertEqual(self.collector.latest("instagram", "222@instagram")["messages"][0]["text"], "hello")
        self.assertEqual(Stats(self.collector.diary).overview("week", date(2026, 7, 15), date(2026, 7, 20))["instagram"],
                         {"total": 3, "top": [[ROBIN, 2], [SAM, 1]]})
        self.collector.contacts.save("", "Rob", "", {"instagram": [{"id": "111@instagram", "name": ROBIN}]})
        self.collector.rename_chats()
        self.assertIn("Rob: 2 messages", (self.root / "2026/07/15/instagram.md").read_text())
        self.assertEqual(self.collector.about_account("instagram", "111@instagram")["mine"], 2)

    def test_what_claude_gets(self):
        chats = self.usual()
        chats["inbox/samexample_222"]["messages"].insert(1, said("2026-07-15T13:10", ME, None, share={"link": "https://www.instagram.com/p/x/", "share_text": "unsaid"}))
        self.add(chats)
        self.collector.run()
        (self.root / "2026/07/15/entry.md").write_text("---\nday: 2026-07-15\n---\n\nPlain words.\n")
        diary, sent = self.collector.diary, []

        def look(off=(), **asked):
            return Lookups(diary, Stats(diary), {}, date(2026, 7, 20), None, self.collector, off, None, self.collector.instagram).run(tidy_lookup(asked, off))

        self.assertIn(f"[2026-07-15 Wed, {ROBIN} on Instagram]\n12:31 You: sesame", look(what="chats", words=["sesame"]))
        day = {"from": "2026-07-15", "to": "2026-07-15", "sources": ["all"]}
        self.assertIn("3 Instagram messages, most to Robin", look(what="totals", **day))
        self.assertNotIn("nstagram", look(["instagram"], what="days", **day) + look(["instagram"], what="totals", **day))

        def ask(instructions, material, shape, model):
            sent.append(f"{instructions}\n{material}")
            return {**{key: "" for key in shape["properties"]}, "title": "A day", "text": "You did things."}, "made-up", {}

        for_claude(diary, None, ())
        Summariser(diary, ask, say=lambda *_: None, calendar=self.collector, instagram=self.collector.instagram).night(date(2026, 7, 20))
        sent = "\n".join(sent)
        self.assertIn("From Instagram chats:", sent)
        self.assertRegex(sent, r"You: sesame")
        for secret in ("Robin", "Sam Example", "unsaid", "@instagram"):
            self.assertNotIn(secret, sent)

    def test_the_switch_starts_as_the_one_for_whatsapp(self):
        settings = Settings(self.collector.diary)
        self.assertTrue(settings.read()["claude"]["instagram"])
        self.collector.diary._write(settings.path, '{"claude": {"discord": false}}')
        self.assertFalse(settings.read()["claude"]["instagram"])
        self.assertTrue(settings.change({"claude": {"instagram": True}})["claude"]["instagram"])


if __name__ == "__main__":
    unittest.main()
