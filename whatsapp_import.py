#!/usr/bin/env python3
"""Adds older WhatsApp messages from an iPhone backup to the ones from the linked device.

    python3 whatsapp_import.py import/ChatStorage.sqlite --look   # says what it would add, and adds nothing
    python3 whatsapp_import.py import/ChatStorage.sqlite

Run it on the server, in aboleth's folder. The README says how to get that one file out of a backup. It only adds what
isn't there yet, so nothing that's saved changes, and running it twice adds nothing. It doesn't talk to WhatsApp.
"""

import argparse
import hashlib
import re
import sqlite3
import sys
import time
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from whatsapp import GROUP, PATIENCE, PERSON, WhatsApp

APPLE = 978307200  # Apple's clocks count seconds from the start of 2001
HIDDEN = "@lid"  # how the ids end that don't have someone's number in them
# What the file is called on the phone, and in a backup, which goes by a hash of where it was.
NAMES = ("ChatStorage.sqlite", "7c7fba66680ef796b916b067077cc246adacf01d")
# Messages that are set to disappear are gone after 90 days at most. aboleth doesn't keep their words, and can't tell them
# apart in this file, so the last months are left to the linked device.
DISAPPEARING = 90 * 86400
EXPORTED = "export "  # how the ids start of messages that came from an exported chat (whatsapp_exports.py)
# WhatsApp's numbers for kinds of message. Ones that aren't known are kept if there are words with them.
NOTICES = (6, 10, 14, 66)  # someone joined, a security notice, a message that was deleted, a vote in a poll
KINDS = {1: "photo", 2: "video", 3: "voice message", 4: "contact", 5: "location", 8: "file", 11: "GIF", 15: "sticker", 46: "poll"}
CAPTIONED = (1, 2, 8, 11)
NEEDED = {"ZWACHATSESSION": {"ZCONTACTJID", "ZPARTNERNAME"}, "ZWAGROUPMEMBER": {"ZMEMBERJID"}, "ZWAMEDIAITEM": {"ZMESSAGE", "ZTITLE"},
          "ZWAMESSAGE": {"ZCHATSESSION", "ZGROUPMEMBER", "ZISFROMME", "ZMESSAGEDATE", "ZMESSAGETYPE", "ZSTANZAID", "ZTEXT"}}


def find(path):
    """The file with the messages: what was given, or where it is in a folder or a whole backup."""
    places = [path] if path.is_file() else [path / NAMES[0], path / NAMES[1], path / NAMES[1][:2] / NAMES[1]]
    found = next((place for place in places if place.is_file()), None)
    if not found:
        raise ValueError(f"there's no {NAMES[0]} or {NAMES[1]} in {path}")
    return found


def opened(path):
    with path.open("rb") as file:
        if file.read(16) != b"SQLite format 3\0":
            raise ValueError(f"{path.name} can't be read. If the backup is encrypted, make one that isn't")
    db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)  # so nothing is written next to it
    db.row_factory = sqlite3.Row
    db.text_factory = lambda text: text.decode("utf-8", "replace")
    return db


def columns(db, table):
    return {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}


def tidy(name):
    """A name on one line, or "" if it's only a phone number."""
    name = " ".join(re.sub(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", str(name or "")).split())
    return "" if re.fullmatch(r"[+\d\s().-]*", name) else name


def words(kind, text, title):
    """What to save of a message, the way the linked device does, or "" if it's only a notice."""
    text, title = (text or "").strip(), (title or "").strip()
    if kind in NOTICES:
        return ""
    if kind not in KINDS:
        return text
    return f"[{KINDS[kind]}] {text or (title if kind in CAPTIONED else '')}".rstrip()


def read(path):
    """([(chat, id, at, mine, author, text)], {id: name}) from the phone's file, oldest first."""
    rows, names = [], {}
    with closing(opened(path)) as db:
        if any(not wanted <= columns(db, table) for table, wanted in NEEDED.items()):
            raise ValueError(f"{path.name} isn't laid out the way aboleth knows")
        # The name in their address book, and then the one that people gave themselves.
        found = [*db.execute("SELECT ZCONTACTJID AS id, ZPARTNERNAME AS name FROM ZWACHATSESSION")]
        if {"ZJID", "ZPUSHNAME"} <= columns(db, "ZWAPROFILEPUSHNAME"):
            found += db.execute("SELECT ZJID AS id, ZPUSHNAME AS name FROM ZWAPROFILEPUSHNAME")
        for row in found:
            if row["id"] and tidy(row["name"]):
                names.setdefault(row["id"], tidy(row["name"]))
        for row in db.execute("""
                SELECT c.ZCONTACTJID AS chat, m.ZSTANZAID AS id, m.ZMESSAGEDATE AS at, m.ZISFROMME AS mine, g.ZMEMBERJID AS author,
                       m.ZMESSAGETYPE AS kind, m.ZTEXT AS text, t.title
                FROM ZWAMESSAGE m JOIN ZWACHATSESSION c ON m.ZCHATSESSION = c.Z_PK LEFT JOIN ZWAGROUPMEMBER g ON m.ZGROUPMEMBER = g.Z_PK
                LEFT JOIN (SELECT ZMESSAGE, min(ZTITLE) AS title FROM ZWAMEDIAITEM GROUP BY ZMESSAGE) t ON t.ZMESSAGE = m.Z_PK
                ORDER BY m.ZMESSAGEDATE, m.Z_PK"""):
            chat, text, at = row["chat"] or "", words(row["kind"], row["text"], row["title"]), (row["at"] or 0) + APPLE
            if not chat.endswith((PERSON, HIDDEN, GROUP)) or not text or at <= APPLE:
                continue
            number = row["id"] or "backup " + hashlib.sha256(f"{at} {row['mine']} {text}".encode()).hexdigest()[:20]
            author = "" if row["mine"] else (row["author"] or "") if chat.endswith(GROUP) else chat
            rows.append((chat, number, at, int(bool(row["mine"])), author, text))
    return rows, names


def missing(rows, db):
    """(the rows that aren't in aboleth's file yet, {an id without a number: the one with it}, how many were too new to say)"""
    saved, exported = {}, {}
    for chat, number, author, at, mine, text in db.execute("SELECT chat, id, author, at, mine, text FROM messages"):
        saved.setdefault(number, {})[chat] = author
        if number.startswith(EXPORTED):  # that has an id of its own, so go by when it was
            exported.setdefault((chat, int(at // 60), mine), []).append((int(at), text))
    # Someone can go by two ids. Messages that are in both files say which ones belong together.
    same, new = {}, []
    for chat, number, _, _, author, _ in rows:
        there = saved.get(number, {})
        if chat.endswith(HIDDEN) and len(there) == 1 and next(iter(there)).endswith(PERSON):
            same[chat] = next(iter(there))
        if author.endswith(HIDDEN) and there.get(chat, "").endswith(PERSON):
            same[author] = there[chat]
    until = max((row[2] for row in rows), default=0) - DISAPPEARING
    recent, had = 0, set()
    for chat, number, at, mine, author, text in rows:
        there, chat = saved.get(number, {}), same.get(chat, chat)
        others = HIDDEN if chat.endswith(PERSON) else PERSON if chat.endswith(HIDDEN) else None
        if (chat, number) in had or chat in there or (others and any(known.endswith(others) for known in there)):
            continue
        if at > until:
            recent += 1
            continue
        # An export has whole seconds, or only minutes, and can be a second late.
        near = [(there, one) for when in dict.fromkeys((int(at // 60), int((at + 1) // 60))) for there in [exported.get((chat, when, mine), [])] for one in there]
        if match := next((pair for pair in near if pair[1][0] - int(at) in (0, 1)), None) or next((pair for pair in near if pair[1][1] == text), None):
            match[0].remove(match[1])
            continue
        had.add((chat, number))
        new.append((chat, number, at, mine, same.get(author, author), text))
    return new, same, recent


def add(path, rows, names, look=False):
    """Save what's missing, all of it or nothing. Returns (the rows it added, how many recent ones it left out)."""
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode={'ro' if look else 'rw'}", uri=True, timeout=PATIENCE)) as db, db:
        if not look:
            db.execute("BEGIN IMMEDIATE")  # the linked device waits until this is done
        new, same, recent = missing(rows, db)
        if look:
            return new, recent
        db.executemany("INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?)", new)
        met = {who for row in new for who in (row[0], row[4]) if who}
        called = {same.get(who, who): name for who, name in reversed(names.items())}
        named = db.executemany("INSERT OR IGNORE INTO names VALUES (?, ?)", [(who, called[who]) for who in met if who in called]).rowcount
        if named > 0:
            db.execute("INSERT OR REPLACE INTO notes VALUES ('renamed', ?)", (str(time.time_ns()),))
        return new, recent


def main():
    parser = argparse.ArgumentParser(description="Add older WhatsApp messages from an iPhone backup.")
    parser.add_argument("backup", type=Path, help="ChatStorage.sqlite, or the folder it's in")
    parser.add_argument("--look", action="store_true", help="say what it would add, and add nothing")
    parser.add_argument("--chats", type=Path, help="the folder with whatsapp.db, if it isn't aboleth's own")
    wanted = parser.parse_args()
    saved = WhatsApp(wanted.chats).path
    try:
        if not saved.is_file():
            raise ValueError("link WhatsApp first, as the README says")
        rows, names = read(find(wanted.backup))
        if not rows:
            raise ValueError("there are no messages in that file")
        new, recent = add(saved, rows, names, wanted.look)
    except (OSError, ValueError, sqlite3.Error) as error:
        sys.exit(f"Nothing was added: {error}")

    def day(at):
        return datetime.fromtimestamp(at, timezone.utc).date()

    print(f"The backup has {len(rows):,} messages, from {day(rows[0][2])} to {day(rows[-1][2])}.")
    print(f"{len(new):,} {'would be' if wanted.look else 'were'} added, in {len({row[0] for row in new}):,} chats.")
    for year, n in sorted(Counter(day(row[2]).year for row in new).items()):
        print(f"  {year}: {n:,}")
    if recent:
        print(f"{recent:,} from the last 90 days aren't saved and were left out, because some of them may be set to disappear.")
    if new and not wanted.look:
        print("They show up in the diary within about ten minutes. You can delete the file from the backup now.")


if __name__ == "__main__":
    main()
