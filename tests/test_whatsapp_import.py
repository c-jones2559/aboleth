import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from collect import Collector  # noqa: E402
from store import Diary  # noqa: E402
from whatsapp_import import APPLE, NAMES, add, find, read  # noqa: E402

# Everything here is made up. The numbers are ones that Ofcom keeps for drama.
ROBIN, ALEX, CLUB = "447700900002@s.whatsapp.net", "447700900003@s.whatsapp.net", "12036300001@g.us"
ROBIN_HIDDEN, ALEX_HIDDEN, NOBODY = "111111111111111@lid", "222222222222222@lid", "333333333333333@lid"
TABLES = (ROOT / "whatsapp/saved.go").read_text().split("const tables = `")[1].split("`")[0]
# The parts of WhatsApp's own file that are read.
PHONE = """
    CREATE TABLE ZWACHATSESSION (Z_PK INTEGER PRIMARY KEY, ZCONTACTJID TEXT, ZPARTNERNAME TEXT);
    CREATE TABLE ZWAGROUPMEMBER (Z_PK INTEGER PRIMARY KEY, ZMEMBERJID TEXT);
    CREATE TABLE ZWAMEDIAITEM (Z_PK INTEGER PRIMARY KEY, ZMESSAGE INTEGER, ZTITLE TEXT);
    CREATE TABLE ZWAPROFILEPUSHNAME (Z_PK INTEGER PRIMARY KEY, ZJID TEXT, ZPUSHNAME TEXT);
    CREATE TABLE ZWAMESSAGE (Z_PK INTEGER PRIMARY KEY, ZCHATSESSION INTEGER, ZGROUPMEMBER INTEGER, ZISFROMME INTEGER,
        ZMESSAGEDATE REAL, ZMESSAGETYPE INTEGER, ZSTANZAID TEXT, ZTEXT TEXT);"""


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=ZoneInfo("Europe/London")).timestamp()


class ImportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.saved, self.phone = self.folder / "whatsapp.db", self.folder / NAMES[0]
        with closing(sqlite3.connect(self.saved)) as db, db:
            db.executescript(TABLES)
            db.executemany("INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?)", [
                (ROBIN, "R1", at("2024-03-01T12:00"), 0, ROBIN, "what it says now"),
                (CLUB, "C1", at("2024-03-01T13:00"), 0, ALEX, "hi"),
                (NOBODY, "N1", at("2024-03-01T14:00"), 0, NOBODY, "hello")])
            db.execute("INSERT INTO names VALUES (?, 'Robin')", (ROBIN,))

    def backup(self, *messages):
        """Messages are (id, chat, when, who wrote it in a group or None, whether it's their own, kind, text)."""
        chats = [ROBIN_HIDDEN, CLUB, NOBODY, "status@broadcast", ALEX]
        people = [ALEX_HIDDEN]
        with closing(sqlite3.connect(self.phone)) as db, db:
            db.executescript(PHONE)
            db.executemany("INSERT INTO ZWACHATSESSION VALUES (?, ?, ?)", [(n, chat, name) for n, (chat, name) in enumerate(
                zip(chats, ["Rob from the phone", "Book Club", "+44 7700 900004", "", "\u200eAlex  Reed"]))])
            db.executemany("INSERT INTO ZWAGROUPMEMBER VALUES (?, ?)", enumerate(people))
            for n, (number, chat, when, who, mine, kind, text) in enumerate(messages):
                db.execute("INSERT INTO ZWAMESSAGE VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                           (n, chats.index(chat), people.index(who) if who else None, mine, at(when) - APPLE, kind, number, text))
            db.execute("INSERT INTO ZWAMEDIAITEM VALUES (1, 1, 'the harbour')")
            db.execute("INSERT INTO ZWAPROFILEPUSHNAME VALUES (1, ?, 'alexr')", (ALEX_HIDDEN,))

    def usual(self):
        self.backup(("A1", ROBIN_HIDDEN, "2021-05-04T12:00", None, 1, 0, "first"), ("A2", ROBIN_HIDDEN, "2021-05-04T12:01", None, 0, 1, None),
                    ("A3", CLUB, "2022-05-04T12:00", ALEX_HIDDEN, 0, 7, "https://example.com"), ("A4", CLUB, "2022-05-04T12:01", None, 0, 6, "a notice"),
                    ("A5", "status@broadcast", "2022-05-04T12:02", None, 0, 0, "a status"), ("A6", ALEX, "2022-05-05T12:02", None, 0, 14, None),
                    (None, ALEX, "2022-05-06T12:02", None, 1, 0, "without an id"),
                    ("R1", ROBIN_HIDDEN, "2024-03-01T12:00", None, 0, 0, "what it said before"), ("C1", CLUB, "2024-03-01T13:00", ALEX_HIDDEN, 0, 0, "hi"),
                    ("N1", NOBODY, "2024-03-01T14:00", None, 0, 0, "hello"), ("Z1", ALEX, "2026-06-01T14:00", None, 0, 0, "may disappear"),
                    ("Z2", ALEX, "2026-07-01T14:00", None, 0, 0, "may disappear"))

    def rows(self, sql="SELECT chat, id, mine, author, text FROM messages ORDER BY rowid"):
        with closing(sqlite3.connect(self.saved)) as db:
            return db.execute(sql).fetchall()

    def test_only_what_is_missing_is_added(self):
        self.usual()
        before = self.rows()
        found = read(find(self.folder))
        self.assertEqual([len(found[0]), len(add(self.saved, *found, look=True)[0])], [9, 4])
        self.assertEqual(self.rows(), before)
        new, recent = add(self.saved, *found)
        self.assertEqual((len(new), recent), (4, 2))
        after = self.rows()
        self.assertEqual(after[:3], before)
        self.assertEqual([(chat, mine, author, text) for chat, _, mine, author, text in after[3:]], [
            (ROBIN, 1, "", "first"), (ROBIN, 0, ROBIN, "[photo] the harbour"), (CLUB, 0, ALEX, "https://example.com"), (ALEX, 1, "", "without an id")])
        self.assertEqual(dict(self.rows("SELECT * FROM names")), {ROBIN: "Robin", CLUB: "Book Club", ALEX: "Alex Reed"})
        self.assertEqual(add(self.saved, *read(self.phone))[0], [])
        self.assertEqual(self.rows(), after)

    def test_the_diary_gets_the_old_days(self):
        collector = Collector(Diary(self.folder / "diary"), {"ABOLETH_TZ": "Europe/London", "ABOLETH_CHATS": str(self.folder)})
        collector.run()
        page = self.folder / "diary/2021/05/04/whatsapp.md"
        self.assertFalse(page.exists())
        self.usual()
        add(self.saved, *read(self.phone))
        collector.run()
        self.assertIn("- 12:00 Robin: 1 message", page.read_text())
        self.assertEqual(len(collector.saved_talk("whatsapp", date(2021, 5, 4), "Robin")["messages"]), 2)

    def test_from_a_whole_backup_and_what_it_says(self):
        self.usual()
        inside = self.folder / "backup" / NAMES[1][:2]
        inside.mkdir(parents=True)
        self.phone.rename(inside / NAMES[1])

        def run(path, *more):
            return subprocess.run([sys.executable, ROOT / "whatsapp_import.py", path, "--chats", self.folder, *more], capture_output=True, text=True)

        found = run(self.folder / "backup", "--look")
        self.assertIn("4 would be added, in 3 chats.\n  2021: 2\n  2022: 2\n", found.stdout)
        self.assertEqual(len(self.rows()), 3)
        self.assertIn("4 were added", run(inside / NAMES[1]).stdout)
        for text in ("first", "Robin", "Alex", "4477", "harbour"):
            self.assertNotIn(text, found.stdout)
        (self.folder / "locked").write_bytes(b"something else entirely")
        self.assertIn("encrypted", run(self.folder / "locked").stderr)
        self.assertIn("isn't laid out", run(self.saved).stderr)
        self.assertIn("there's no ChatStorage.sqlite", run(self.folder / "diary").stderr)
        self.assertEqual(len(self.rows()), 7)


if __name__ == "__main__":
    unittest.main()
