#!/usr/bin/env python3
"""Reads what was said on Instagram, and adds it from the export that Instagram makes of your messages.

    python3 instagram.py import --look   # says what it would add, and adds nothing
    python3 instagram.py import

Run it on the server, in aboleth's folder. It takes the zip, or a folder with it in, and only opens the messages in it: an
export can have far more. They go in chats/instagram.db, apart from the diary. Only what isn't there yet is added, so a
newer export can be added later, and running it twice adds nothing. Nothing here talks to Instagram.
"""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import zipfile
from collections import Counter, namedtuple
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from whatsapp import INSTAGRAM_GROUP, PATIENCE, UNKNOWN, WhatsApp

PERSON = "@instagram"  # how the ids end of direct chats. An export has no ids for people, so a direct chat's number is the person's
MEMBER = "@member.instagram"  # and of people in a group, who are only known by their name there
DELETED = "instagram user"  # what everyone is called whose account is gone
CAPTION = 200  # letters of what's under a post that was shared
# The same as in whatsapp/saved.go, so that it's read the same way.
TABLES = """
    CREATE TABLE IF NOT EXISTS messages (chat TEXT, id TEXT, at REAL, mine INTEGER, author TEXT, text TEXT, PRIMARY KEY (chat, id));
    CREATE INDEX IF NOT EXISTS by_time ON messages (at);
    CREATE TABLE IF NOT EXISTS names (id TEXT PRIMARY KEY, name TEXT);
    CREATE TABLE IF NOT EXISTS notes (name TEXT PRIMARY KEY, value TEXT);
"""

_FILE = re.compile(r"(?:.*/)?messages/[^/]+/([^/]*?_?(\d+))/message_(\d+)\.json")
# What Instagram writes itself, as if it was a message.
_REACTED = re.compile(r"(?:Reacted .{1,40} to your|Liked (?:a|your)) (?:message|story|note|photo|video|post)\.?")
_ATTACHED = re.compile(r".{1,100} sent an attachment\.")
_DONE = (r"(?:(?:created|left|joined) the (?:group|chat|call)\.?|named the group\b.*|(?:added|removed) .+ (?:to|from) the (?:group|chat)\.?|"
         r"(?:changed|set|cleared|removed) (?:the|your|their|his|her|\S+) (?:theme|group photo|group name|nickname|quick reaction|emoji)\b.*|"
         r"set .{1,100} nickname to .*|joined using .*|(?:un)?pinned a message\.?|turned (?:on|off) .*|"
         r"(?:started|missed) an? (?:audio|video|voice) (?:call|chat)\.?|made .+ an admin\.?)")
_CALL = re.compile(r"(?:(?:Audio|Video|Voice) (?:call|chat) ended|Missed (?:audio|video|voice) (?:call|chat))\.?")

Chat = namedtuple("Chat", "id name group messages out")  # messages are (id, when, whether it's their own, who wrote it, text). `out` is the ids left out


class Instagram(WhatsApp):
    """Its file is laid out as WhatsApp's is, and has only what was in the exports."""

    FILE = "instagram.db"

    def state(self, now):
        return ("on" if self.path.is_file() else "off"), ""


def mended(text):
    """Text from an export, which has every letter but the plainest ones wrong: each byte of it became a letter."""
    try:
        return str(text or "").encode("latin-1").decode("utf-8")
    except UnicodeError:
        return str(text or "")


def one_line(text):
    return " ".join(mended(text).split())


def shared(share):
    """A post or a link that was sent, such as "[reel from some_page: what's under it] https://…"."""
    link = str(share.get("link") or "")
    link = link if re.fullmatch(r"https?://\S+", link) else ""
    what = next((name for part, name in (("/reel", "reel"), ("/p/", "post"), ("/tv/", "post"), ("/stories/", "story")) if part in link), None)
    what = what or ("shared link" if link else "shared post")
    owner, caption = (re.sub(r"[\[\]]", "", one_line(share.get(key))) for key in ("original_content_owner", "share_text"))
    caption = f"{caption[:CAPTION].rstrip()}…" if len(caption) > CAPTION else caption
    about = f"[{what}{f' from {owner}' if owner else ''}{f': {caption}' if caption else ''}]"
    return f"{about} {link}".rstrip()


def words(message):
    """(what to save of a message, or "" if there's nothing said in it; what it was instead)"""
    text, sender = mended(message.get("content")).strip(), one_line(message.get("sender_name"))
    if "call_duration" in message or _CALL.fullmatch(text):
        return "", "calls"
    if _REACTED.fullmatch(text):
        return "", "reactions"
    if re.fullmatch(rf"(?:You|A contact|{re.escape(sender)}) {_DONE}", text, re.S):
        return "", "notices"
    parts = []
    for key, one, many in (("photos", "photo", "photos"), ("videos", "video", "videos"), ("audio_files", "voice message", "voice messages"),
                           ("files", "file", "files"), ("gifs", "GIF", "GIFs")):
        if n := len(message.get(key) or ()):
            parts.append(f"[{one}]" if n == 1 else f"[{n} {many}]")
    if message.get("sticker"):
        parts.append("[sticker]")
    if isinstance(message.get("share"), dict) and message["share"]:
        parts.append(shared(message["share"]))
    if _ATTACHED.fullmatch(text) or re.fullmatch(rf"(?:You|{re.escape(sender)}) shared an? (?:post|reel|story|link|profile)\.?", text):  # which doesn't say what it was
        text = "" if parts else "[attachment]"
    found = "\n".join(filter(None, [*parts, text]))
    return found, "" if found else "empty ones"


def exports(paths):
    """[(when it was made, {(chat's folder, its number): [the files of a chat, newest messages first]})] for every export in these files and folders."""
    found = []
    zips = sorted({file for path in paths for file in ([path] if path.is_file() else path.rglob("*.zip"))})
    for file in zips:
        chats, made = {}, 0
        with zipfile.ZipFile(file) as package:
            for entry in package.infolist():
                match = _FILE.fullmatch(entry.filename)
                if match and not entry.filename.startswith(("your_facebook_activity/", "__MACOSX/")):
                    chats.setdefault(match[2], []).append((int(match[3]), package.read(entry)))
                    made = max(made, datetime(*entry.date_time, tzinfo=timezone.utc).timestamp())
            if not chats and any(re.search(r"messages/.+/message_\d+\.html$", name) for name in package.namelist()):
                raise ValueError("there's an export with web pages in it. Make one with JSON as its format")
        if chats:
            found.append((made, {number: [json.loads(data) for _, data in sorted(files, key=lambda f: f[0])] for number, files in chats.items()}))
    return found


def my_name(chats):
    """Their own name in an export, which is the only one that's in every chat."""
    everyone = [{one_line(p.get("name")) for file in files for p in file.get("participants") or ()} for files in chats.values()]
    names = set.intersection(*everyone) if everyone else set()
    if len(names) != 1:
        raise ValueError("it's not clear which messages are your own. Give the name you have in the export with --me")
    return names.pop()


def read(chats, me=None):
    """([a Chat for each], how many of each kind of thing were left out) for one export."""
    me = one_line(me) if me else my_name(chats)
    found, left_out = [], Counter()
    for number, files in chats.items():
        people = {one_line(p.get("name")) for file in files for p in file.get("participants") or ()} - {me}
        group = len(people) > 1 or any("joinable_mode" in file for file in files)
        chat = number + (INSTAGRAM_GROUP if group else PERSON)
        name = one_line(files[0].get("title")) or next(iter(people), "")
        rows, out, same = [], set(), Counter()
        for message in reversed([message for file in files for message in file.get("messages") or ()]):
            at, sender = message.get("timestamp_ms"), one_line(message.get("sender_name"))
            if type(at) is not int or at <= 0:
                left_out["ones without a time"] += 1
                continue
            same[at] += 1  # counted for everything, so that it's the same whatever is left out
            text, instead = words(message)
            if not text:
                left_out[instead] += 1
                out.add(f"{at}-{same[at]}")
                continue
            author = "" if sender == me else member(number, sender) if group else chat
            rows.append(((f"{at}-{same[at]}", at / 1000, int(sender == me), author, text), sender))
        found.append(Chat(chat, name, {author: sender for (_, _, _, author, _), sender in rows if author} if group else {},
                          [row for row, _ in rows], out))
    return found, left_out


def member(number, name):
    """The id of someone in a group. The same name in two groups could be two people, so each has their own."""
    return hashlib.sha256(f"{number} {name.casefold()}".encode()).hexdigest()[:16] + MEMBER


def add(path, packages, me=None, look=False, now=None):
    """Save what's missing from some exports, all of it or nothing. Returns ([(the chat, its name, its new rows)], what was left out,
    how many saved ones it took out, because they turn out not to be messages)."""
    now = now or time.time()
    if look and not path.is_file():
        place = ":memory:"
    else:
        place = f"{path.resolve().as_uri()}?mode={'ro' if look else 'rwc'}"
        if not look:
            os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))  # so it's private from the start
    added, left_out, wrong = {}, Counter(), set()
    with closing(sqlite3.connect(place, uri=True, timeout=PATIENCE, isolation_level=None)) as db:
        if not look or place == ":memory:":
            db.executescript(TABLES)
        db.execute("BEGIN" if look else "BEGIN IMMEDIATE")
        try:
            had = set(db.execute("SELECT chat, id FROM messages"))
            before = dict(db.execute("SELECT id, name FROM names"))
            names, done = dict(before), float((db.execute("SELECT value FROM notes WHERE name = 'seen'").fetchone() or [0])[0])
            kinds = {who.partition("@")[0]: who for who, in db.execute("SELECT DISTINCT chat FROM messages")}
            for made, chats in sorted(packages, key=lambda package: package[0]):
                found, out = read(chats, me)
                left_out += out
                newest = max((row[1] for chat in found for row in chat.messages), default=0)
                done = max(done, newest, made if made <= now else 0)
                for chat in found:
                    number = chat.id.partition("@")[0]
                    who = kinds.setdefault(number, chat.id)  # a group that everyone left is still a group
                    rows = [(who, key, at, mine, author and (who if author == chat.id else author), text)
                            for key, at, mine, author, text in chat.messages if (who, key) not in had]
                    wrong |= {(who, key) for key in chat.out} & had  # saved before it was known not to be a message
                    had.update(row[:2] for row in rows)
                    added.setdefault(who, []).extend(rows)
                    gone = chat.name.casefold() == DELETED
                    if chat.name and not (gone and who in names):  # the name from when there still was one
                        # Without the number, everyone whose account is gone would be one person.
                        names[who] = f"{chat.name} {number[-4:]}" if gone else chat.name
                    names.update(chat.group)
            # People write under any name they like, so two of them can have the same. A chat has to have its own.
            plain = {who: re.sub(rf" \({who.partition('@')[0][-4:]}\)$", "", name) for who, name in names.items() if not who.endswith(MEMBER)}
            shares = Counter((who.endswith(PERSON), name.casefold()) for who, name in plain.items())
            for who, name in plain.items():
                names[who] = f"{name} ({who.partition('@')[0][-4:]})" if shares[who.endswith(PERSON), name.casefold()] > 1 else name
            if not look:
                db.executemany("INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?)", [row for rows in added.values() for row in rows])
                db.executemany("DELETE FROM messages WHERE chat = ? AND id = ?", wrong)  # after adding, so that no row's number is used twice
                db.executemany("INSERT OR REPLACE INTO names VALUES (?, ?)", names.items())
                db.execute("INSERT OR REPLACE INTO notes VALUES ('seen', ?)", (str(done),))
                if wrong:
                    db.execute("INSERT OR REPLACE INTO notes VALUES ('cleared', ?)", (str(time.time_ns()),))
                if names != before:
                    db.execute("INSERT OR REPLACE INTO notes VALUES ('renamed', ?)", (str(time.time_ns()),))
            db.execute("ROLLBACK" if look else "COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
    return [(who, names.get(who, UNKNOWN), rows) for who, rows in added.items()], left_out, len(wrong)


def main():
    parser = argparse.ArgumentParser(description="Add Instagram messages from an export.")
    parser.add_argument("files", type=Path, nargs="+", help="exports from Instagram as zip files, or folders with them in")
    parser.add_argument("--look", action="store_true", help="say what it would add, and add nothing")
    parser.add_argument("--names", action="store_true", help="show the names of the chats too")
    parser.add_argument("--me", help="your own name in the export, if it can't be worked out")
    parser.add_argument("--zone", default=os.environ.get("ABOLETH_TZ") or "Europe/London", help="the time zone to count days in")
    parser.add_argument("--chats", type=Path, help="the folder for instagram.db, if it isn't aboleth's own")
    wanted = parser.parse_args()
    zone = ZoneInfo(wanted.zone)
    try:
        packages = exports(wanted.files)
        if not packages:
            raise ValueError("there's no export from Instagram there with messages in it")
        chats, left_out, wrong = add(Instagram(wanted.chats).path, packages, wanted.me, wanted.look)
    except (OSError, ValueError, KeyError, sqlite3.Error, zipfile.BadZipFile) as error:
        sys.exit(f"Nothing was added: {error}")

    verb = "would be" if wanted.look else "were"
    for n, (who, name, rows) in enumerate(sorted(chats, key=lambda chat: -len(chat[2])), 1):
        days = [datetime.fromtimestamp(at, zone).date() for at in sorted(row[2] for row in rows)]
        print(f"Chat {n}: {'group' if who.endswith(INSTAGRAM_GROUP) else 'direct'}, {len(rows):,} to add, {sum(row[3] for row in rows):,} of them yours"
              + (f", from {days[0]} to {days[-1]}" if days else "") + (f": {name}" if wanted.names else ""))
    new = [row for _, _, rows in chats for row in rows]
    years = Counter(datetime.fromtimestamp(row[2], zone).year for row in new)
    print(f"{len(new):,} messages {verb} added: " + (", ".join(f"{n:,} in {year}" for year, n in sorted(years.items())) or "nothing new"))
    if left_out:
        print("Not messages, so left out: " + ", ".join(f"{n:,} {what}" for what, n in left_out.most_common()))
    if wrong:
        print(f"Saved before, but not messages: {wrong:,}, which {verb} taken out")
    if new and not wanted.look:
        print("They show up in the diary within about ten minutes.")


if __name__ == "__main__":
    main()
