import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from whatsapp_exports import ALONE, add, exports, parse  # noqa: E402
from whatsapp_import import missing  # noqa: E402

# Everything here is made up. The numbers are ones that Ofcom keeps for drama.
ROBIN, ALEX, CLUB = "447700900002@s.whatsapp.net", "447700900003@s.whatsapp.net", "12036300001@g.us"
TABLES = (ROOT / "whatsapp/saved.go").read_text().split("const tables = `")[1].split("`")[0]
ZONE, NOW = ZoneInfo("Europe/London"), datetime(2026, 12, 1).timestamp()
MARK = "\u200e"
SAID = [(f"{n:02}/07/2024, 12:00:{n:02}", "Sam" if n % 2 else "Robin", f"message number {n}") for n in range(1, 21)]
OLD = [("04/05/2021, 09:08:07", "Robin", MARK + "Messages and calls are end-to-end encrypted."), ("04/05/2021, 09:08:07", "Robin", "hello\nyou: there"),
       ("04/05/2021, 09:08:07", "Robin", "hello\nyou: there"), ("04/05/2021, 09:09:00", "Sam", "https://example.com"),
       ("05/05/2021, 10:00:00", "Robin", MARK + "image omitted"), ("05/05/2021, 10:00:01", "Robin", "tickets.pdf • " + MARK + "1 page " + MARK + "document omitted"),
       ("05/05/2021, 10:00:02", "Robin", MARK + "This message was deleted."), ("05/05/2021, 10:00:03", "Sam", "see you @\u2068Alex\u2069 " + MARK + "<This message was edited>"),
       ("05/05/2021, 10:00:04", "Sam", MARK + "Location: https://maps.google.com/?q=1.234567,2.345678"), ("06/06/2022, 23:59:59", "Robin", "an only one")]


def page(lines):
    return "".join(f"{MARK if said.startswith(MARK) else ''}[{when}] {who}: {said}\r\n" for when, who, said in lines)


def at(when):
    return datetime.strptime(when, "%d/%m/%Y, %H:%M:%S").replace(tzinfo=ZONE).timestamp()


class ExportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.saved, self.out = self.folder / "whatsapp.db", self.folder / "out"
        self.out.mkdir()
        rows = [(ROBIN, f"R{n}", at(when), who == "Sam", "" if who == "Sam" else ROBIN, said) for n, (when, who, said) in enumerate(SAID)]
        rows.append((ROBIN, "R99", at("06/06/2022, 23:59:59"), 0, ROBIN, "an only one"))  # one from long before the rest
        rows += [(CLUB, f"C{n}", at(when), who == "Sam", "" if who == "Sam" else ALEX, said + " here") for n, (when, who, said) in enumerate(SAID)]
        with closing(sqlite3.connect(self.saved)) as db, db:
            db.executescript(TABLES)
            db.executemany("INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?)", rows)
            db.executemany("INSERT INTO names VALUES (?, ?)", [(ROBIN, "Robin Reed"), (ALEX, "alexr"), (CLUB, "Book Club")])

    def export(self, name, lines):
        with zipfile.ZipFile(self.out / f"WhatsApp Chat - {name}.zip", "w") as package:
            package.writestr("_chat.txt", page(lines))
            package.writestr("00000012-PHOTO-2021-05-05-10-00-00.jpg", b"never opened")

    def run_it(self, **options):
        return add(self.saved, exports([self.out]), ZONE, now=NOW, **options)

    def rows(self, where="id LIKE 'export %'"):
        with closing(sqlite3.connect(self.saved)) as db:
            return db.execute(f"SELECT chat, at, mine, author, text FROM messages WHERE {where} ORDER BY at, rowid").fetchall()

    def test_only_what_is_from_before_is_added(self):
        late = [("21/07/2024, 12:00:00", "Robin", "aboleth has this one in other words")]
        self.export("Robin", OLD + SAID + late)
        before = self.rows("1")
        me, said = self.run_it(look=True)
        self.assertEqual((me, len(said[0]["rows"]), self.rows("1") == before), ("Sam", 7, True))
        self.run_it()
        self.assertEqual([(mine, author, text) for _, _, mine, author, text in self.rows()], [
            (0, ROBIN, "hello\nyou: there"), (0, ROBIN, "hello\nyou: there"), (1, "", "https://example.com"), (0, ROBIN, "[photo]"),
            (0, ROBIN, "[file] tickets.pdf"), (1, "", "see you @Alex"), (1, "", "[location]")])
        self.assertEqual(self.rows()[0][:2], (ROBIN, at("04/05/2021, 09:08:07")))
        after = self.rows("1")
        self.assertEqual([len(about["rows"]) for about in self.run_it()[1]], [0])
        self.assertEqual(self.rows("1"), after)

    def test_a_group(self):
        old = [("04/05/2021, 09:00:00", "Lex", "morning"), ("04/05/2021, 09:00:01", "~\u202fJo", "hi"), ("04/05/2021, 09:00:02", "+44 7700 900009", "hey"),
               ("04/05/2021, 09:00:03", "Sam", "hello all")]
        self.export("The old name", old + [(when, "Sam" if who == "Sam" else "Lex", said + " here") for when, who, said in SAID])
        self.run_it()
        found = self.rows()
        self.assertEqual([row[3] for row in found[:1] + found[2:]], [ALEX, "447700900009@s.whatsapp.net", ""])
        self.assertTrue(found[1][3].endswith(ALONE))
        with closing(sqlite3.connect(self.saved)) as db:
            self.assertEqual(dict(db.execute("SELECT id, name FROM names"))[found[1][3]], "Jo")
            self.assertEqual(db.execute("SELECT name FROM names WHERE id = ?", (ALEX,)).fetchone(), ("alexr",))

    def test_chats_that_are_not_clear_are_left_out(self):
        self.export("Robin", OLD + SAID)
        self.export("Someone else", [("04/05/2021, 09:00:00", "Someone else", "who is this")])
        self.export("alexr", [("04/05/2021, 09:00:00", "alexr", "by name"), ("20/11/2026, 09:00:00", "alexr", "may disappear")])
        said = self.run_it()[1]
        self.assertEqual([bool(about["problem"]) for about in said], [False, True, False])
        self.assertEqual((said[2]["rows"][0][0], len(said[2]["rows"]), said[2]["recent"]), (ALEX, 1, 1))

    def late(self, lines):
        """As an export that has each time a second late."""
        return [(datetime.fromtimestamp(at(when) + 1, ZONE).strftime("%d/%m/%Y, %H:%M:%S"), who, said) for when, who, said in lines]

    def test_a_second_late(self):
        album = [("04/05/2021, 09:10:00", "Robin", MARK + "image omitted")] * 3
        self.export("Robin", OLD[:4] + album + self.late([OLD[-1], *SAID]))
        self.run_it()
        self.assertEqual([row[4] for row in self.rows()][3:], ["[photo]"] * 3)

    def test_one_message_is_enough_if_it_is_all_there_is(self):
        old = [(f"04/05/2021, 09:00:{n:02}", "Jo", f"something {n}") for n in range(30)] + [("05/05/2021, 09:00:00", "Sam", "where did we park")]
        JO = "447700900005@s.whatsapp.net"
        with closing(sqlite3.connect(self.saved)) as db, db:
            db.execute("INSERT INTO messages VALUES (?, 'J1', ?, 1, '', 'where did we park')", (JO, at("05/05/2021, 09:00:00")))
            db.execute("INSERT INTO names VALUES (?, 'Joanna')", (JO,))
        self.export("Jo", old)
        self.export("Robin", OLD + SAID)
        about = self.run_it(look=True)[1][0]
        self.assertEqual((about["problem"], len(about["rows"]), about["names"]), ("", 30, ("Jo", "Joanna")))
        with closing(sqlite3.connect(self.saved)) as db, db:
            db.execute("INSERT INTO messages VALUES (?, 'J2', ?, 1, '', 'not in the export')", (JO, at("04/05/2021, 09:00:40")))
        self.assertIn("not clear", self.run_it(look=True)[1][0]["problem"])
        self.assertEqual(len(self.run_it(look=True, chosen={1: JO})[1][0]["rows"]), 30)
        self.assertEqual(self.rows(), [])

    def test_other_ways_to_write_it(self):
        lines, seconds = parse("12/31/21, 9:05\u202fPM - Robin: hi\n1/2/22, 12:05 AM - Robin changed the subject\n1/2/22, 12:06 AM - Robin: <Media omitted>", ZONE)
        self.assertEqual(([line.text for line in lines], seconds), (["hi", "[photo or file]"], False))
        self.assertEqual(datetime.fromtimestamp(lines[0].at, ZONE).isoformat(), "2021-12-31T21:05:00+00:00")
        self.assertEqual([line.text for line in parse("[2021-07-01, 09:00:00] Robin: [not a date] x\n[2021-07-01, 09:00:01] Robin: " + MARK
                                                      + "<attached: 00000012-AUDIO-2021-07-01-09-00-01.opus>", ZONE)[0]], ["[not a date] x", "[voice message]"])

    def test_a_backup_afterwards_adds_none_of_it_again(self):
        self.export("Robin", OLD + SAID)
        self.run_it()
        phone = [(ROBIN, f"X{n}", at, mine, author, text + " (in other words)") for n, (_, at, mine, author, text) in enumerate(self.rows())]
        phone += [(ROBIN, "X98", at("04/05/2021, 09:08:09"), 0, ROBIN, "missed before"), (ROBIN, "X99", NOW, 0, ROBIN, "now")]
        with closing(sqlite3.connect(self.saved)) as db:
            self.assertEqual([row[1] for row in missing(phone, db)[0]], ["X98"])

    def test_what_it_says(self):
        self.export("Robin", OLD + SAID)

        def run(*more):
            return subprocess.run([sys.executable, ROOT / "whatsapp_exports.py", self.out, "--chats", self.folder, *more], capture_output=True, text=True)

        found = run("--look")
        self.assertIn("File 1: direct, 28 messages from 2021-05-04 to 2024-07-20, 7 to add up to 2021-05-05. Matched because 21 messages are the same.", found.stdout)
        self.assertIn("7 would be added: 7 in 2021", found.stdout)
        for secret in ("Robin", "Sam", "hello", "4477"):
            self.assertNotIn(secret, found.stdout + found.stderr)
        self.assertEqual(self.rows(), [])
        self.assertIn("Robin is Robin Reed.", run("--look", "--names").stdout)
        self.assertIn("--chat takes", run("--chat", "5=x").stderr)
        self.assertIn("7 were added", run().stdout)
        self.assertIn("0 were added: nothing", run().stdout)


if __name__ == "__main__":
    unittest.main()
