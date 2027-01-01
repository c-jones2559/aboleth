#!/usr/bin/env python3
"""Adds older WhatsApp messages from chats that were exported on the phone, to the ones from the linked device.

    python3 whatsapp_exports.py import --look   # says what it would add, and adds nothing
    python3 whatsapp_exports.py import

Run it on the server, in aboleth's folder. It takes the zip or text files that WhatsApp's Export Chat makes, or a folder with
them in. An export has no ids for messages or people, so each chat is matched by the messages that aboleth has from it already,
and only what's from before those is added. Running it twice adds nothing. Files are mentioned by number, in order of their names.
"""

import argparse
import hashlib
import os
import re
import sqlite3
import sys
import time
import zipfile
from bisect import bisect_right
from collections import Counter, namedtuple
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from whatsapp import GROUP, PATIENCE, PERSON, WhatsApp, kind
from whatsapp_import import DISAPPEARING, EXPORTED, HIDDEN, tidy

ALONE = "@export"  # how the id ends of someone in a group that only an export knows, by name
MATCHES = 3  # how many messages have to be the same before a file counts as being a chat
AHEAD, ENOUGH = 10, 0.7  # of how many messages in a row, and how big a part of them, aboleth needs to have from where it has a chat
LONG = 10  # letters that it needs to have when there's only one to go by
LENGTH = 4  # letters that a message needs to have before it says anything about which chat it's from

# "[01/02/2023, 12:31:05] Robin: hello" from an iPhone, and "01/02/2023, 12:31 - Robin: hello" from Android.
_START = re.compile(r"\u200e?\[?(\d{1,4})[/.-](\d{1,2})[/.-](\d{2,4}),? (\d{1,2})[:.](\d\d)(?:[:.](\d\d))?(?: ?([ap])\.?m\.?)?(?:\] | - )(.*)", re.I | re.S)
_TITLE = re.compile(r"WhatsApp Chat (?:-|with) (.+?)(?: ?\(\d+\))?(?:\.zip|\.txt)?", re.I)
_HIDDEN = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_OMITTED = re.compile(r"\u200e?(image|photo|video note|video|audio|gif|sticker|document|contact card) omitted\s*$", re.I)
_ATTACHED = re.compile(r"\u200e?<attached: (?:\d+-)?(\w*)[^>]*>\s*$", re.I)
_ON_ANDROID = re.compile(r"\u200e?(\S+\.\w{2,5}) \(file attached\)", re.I)
_EDITED = re.compile(r"\s*\u200e?<This message was edited>\s*$", re.I)
_PAGES = re.compile(r"\s*•\s*\u200e?\d+ pages?\s*$", re.I)
CALLED = {"image": "photo", "photo": "photo", "video": "video", "video note": "video message", "audio": "voice message", "gif": "GIF",
          "sticker": "sticker", "document": "file", "contact card": "contact"}
NOTICES = re.compile(r"(This message was deleted|You deleted this message|This message was deleted by admin .*|null|Waiting for this message.*|"
                     r"You (?:un)?pinned a message|Missed (?:voice|video|group).*|(?:Voice|Video) call.*)\.?", re.I)

Line = namedtuple("Line", "at author text")


def words(text):
    """What to save of a message, the way the linked device does, or "" if it's only a notice."""
    text = _EDITED.sub("", text)
    if match := _OMITTED.search(text) or _ATTACHED.search(text) or _ON_ANDROID.match(text):
        what = CALLED.get(match[1].lower(), "file")
        before = _HIDDEN.sub("", _PAGES.sub("", text[:match.start()])).strip()
        return f"[{what}] {before}".rstrip()
    plain = _HIDDEN.sub("", text).strip()
    if plain.startswith("<Media omitted>"):
        return f"[photo or file] {plain[15:].strip()}".rstrip()
    if re.match(r"(?:Live )?[Ll]ocation: https?://", plain) and "\n" not in plain:
        return "[location]"  # without the coordinates, which aboleth doesn't keep
    if plain.startswith("POLL:"):
        return f"[poll] {next(filter(None, (line.strip() for line in plain[5:].splitlines())), '')}".rstrip()
    # An iPhone puts a mark you can't see before what it says itself.
    return "" if text.lstrip(" ").startswith("\u200e") or NOTICES.fullmatch(plain) else plain


def moment(parts, order, zone):
    first, second, third, hour, minute, seconds, half = parts
    year, month, day = {"ymd": (first, second, third), "dmy": (third, second, first), "mdy": (third, first, second)}[order]
    hour = int(hour) % 12 + 12 * (half.lower() == "p") if half else int(hour)
    return datetime(int(year) + 2000 * (len(year) < 3), int(month), int(day), hour, int(minute), int(seconds or 0), tzinfo=zone).timestamp()


def parse(text, zone):
    """([a line for each message, oldest first], whether the times have seconds)"""
    found = []
    text = text.lstrip("\ufeff")
    # An iPhone ends each message with both, and has only the second one for a new line inside a message.
    for line in text.split("\r\n" if "\r\n" in text else "\n"):
        line = line.replace("\u202f", " ").replace("\xa0", " ")
        if match := _START.fullmatch(line):
            found.append([match.groups()[:7], match[8]])
        elif found:
            found[-1][1] += "\n" + line  # a message can have more than one line
    if not found:
        raise ValueError("there are no messages in it that can be read")
    dates = [parts for parts, _ in found]
    if any(len(date[0]) == 4 for date in dates):
        order = "ymd"
    else:
        order = "mdy" if any(int(date[1]) > 12 for date in dates) else "dmy"
        if order == "mdy" and any(int(date[0]) > 12 for date in dates):
            raise ValueError("its dates don't make sense")
    lines = []
    for parts, rest in found:
        author, colon, said = rest.partition(": ")
        if not colon and rest.endswith(":"):
            author, colon = rest[:-1], ":"
        if colon and "\n" not in author and (said := words(said)):  # without a name it's a notice
            lines.append(Line(moment(parts, order, zone), tidy_author(author), said))
    return sorted(lines, key=lambda line: line.at), dates[0][5] is not None


def tidy_author(name):
    return re.sub(r"^~\s*", "", " ".join(_HIDDEN.sub("", name).split()))


def by_number(name):
    """The id of someone who's shown by their number."""
    digits = re.sub(r"\D", "", name)
    return digits + PERSON if re.fullmatch(r"\+[\d\s().-]{7,}", name) and digits else None


def exports(paths):
    """[(the chat's name, what opens its text)] for every export in these files and folders. Nothing else in them is opened."""
    files = sorted({file for path in paths for file in ([path] if path.is_file() else path.rglob("*")) if file.suffix.lower() in (".zip", ".txt")})
    found = []
    for file in files:
        title = _TITLE.fullmatch(file.name)
        if file.suffix.lower() == ".zip":
            with zipfile.ZipFile(file) as package:
                inside = [name for name in package.namelist() if "__MACOSX" not in name
                          and (Path(name).name == "_chat.txt" or _TITLE.fullmatch(Path(name).name))]
            for name in inside:
                found.append((title or _TITLE.fullmatch(Path(name).name), lambda file=file, name=name: zipfile.ZipFile(file).read(name)))
        elif title or file.name == "_chat.txt":
            found.append((title or _TITLE.fullmatch(file.parent.name), file.read_bytes))
    return [(tidy_author(title[1]) if title else "", read) for title, read in found]


class Matcher:
    """Works out which chat and which people an export is about."""

    def __init__(self, db):
        self.db = db
        self.names = dict(db.execute("SELECT id, name FROM names"))
        self.by_text = {}
        for chat, at, mine, author, text in db.execute("SELECT chat, at, mine, author, text FROM messages WHERE id NOT LIKE ?", (EXPORTED + "%",)):
            if telling(text):
                self.by_text.setdefault(text, []).append((chat, at, mine, author))

    def same(self, line, slack, chat=None):
        """What aboleth has that's the same as a line, as (chat, at, mine, author). An export can be a second late."""
        return [row for row in self.by_text.get(line.text, ()) if -2 < row[1] - line.at < slack and chat in (None, row[0])]

    def chat(self, title, lines, slack):
        """(its id, or None; how many messages are the same; how that was worked out, or why it couldn't be)"""
        votes = Counter(row[0] for line in lines if telling(line.text) for row in self.same(line, slack))
        best = votes.most_common(2)
        if best and best[0][1] >= MATCHES and (len(best) == 1 or best[0][1] > 2 * best[1][1]):
            return *best[0], f"{best[0][1]:,} messages are the same"
        if len(best) == 1:
            # The phone sent a single old message of some chats. The same words at the same second aren't there by chance.
            (who, same), = best
            had = [(at, text) for text, rows in self.by_text.items() for chat, at, *_ in rows if chat == who and lines[0].at - 2 < at < lines[-1].at + slack]
            if same >= len(had) and any(len(text) >= LONG for _, text in had):
                return who, same, f"{same} of the {len(had)} that aboleth has from then {'is' if same == 1 else 'are'} the same"
        if best:
            return None, 0, "it's not clear which chat it is, with only a few messages the same"
        # Without enough to go by, the name has to be the only one like it.
        named = [who for who, name in self.names.items() if name.casefold() == title.casefold()] if title else []
        people = {line.author for line in lines}
        named = [who for who in named if len(people) <= 2 or who.endswith(GROUP)]
        how = "the name"
        if not named and (number := by_number(title)):
            named, how = [number], "the number"
        if len(named) != 1:
            return None, 0, f"it's not clear which chat it is: no messages are the same, and {len(named) or 'no'} chats have its name"
        return named[0], 0, f"only {how} is the same"

    def person(self, name, votes):
        """The id of someone who wrote in a group."""
        if votes:
            return votes.most_common(1)[0][0]
        if number := by_number(name):
            return number
        named = [who for who, called in self.names.items() if called.casefold() == name.casefold() and not who.endswith(GROUP)]
        return named[0] if len(named) == 1 else hashlib.sha256(name.casefold().encode()).hexdigest()[:16] + ALONE


def telling(text):
    """Whether a message is one of a kind enough to tell chats apart. Mentions look different in an export."""
    return len(text) >= LENGTH and not text.startswith("[") and "@" not in text


def has_from(lines, had, slack, matcher, chat):
    """The time from which aboleth has all of a chat. A few single messages can be older than that."""
    plain = [(line.at, bool(matcher.same(line, slack, chat))) for line in lines if telling(line.text)]
    for at in had:
        first = bisect_right(plain, at - slack, key=lambda row: row[0])
        ahead = [found for _, found in plain[first:first + AHEAD]]
        if not ahead or sum(ahead) >= ENOUGH * len(ahead):
            return at
    return float("inf")


def mine_by(matcher, found):
    """The name that their own messages have in the exports, by which of them aboleth knows to be theirs."""
    votes = Counter()
    for _, chat, lines, slack in found:
        if chat:
            votes.update(line.author for line in lines if telling(line.text) for row in matcher.same(line, slack, chat) if row[2])
    return votes.most_common(1)[0][0] if votes else None


def missing(db, matcher, title, chat, lines, slack, me, now):
    """([rows to add], {id: name} of people who have none, how many recent ones were left out)"""
    had = [row for row in db.execute("SELECT at, mine FROM messages WHERE chat = ? ORDER BY at", (chat,))]
    real = [at for at, in db.execute("SELECT at FROM messages WHERE chat = ? AND id NOT LIKE ? ORDER BY at", (chat, EXPORTED + "%"))]
    until = has_from(lines, real, slack, matcher, chat)
    people, votes = {}, {}
    if kind(chat) == "Group":
        for line in lines:
            if line.author != me and telling(line.text):
                for row in matcher.same(line, slack, chat):
                    if row[3]:
                        votes.setdefault(line.author, Counter())[row[3]] += 1
        people = {name: matcher.person(name, votes.get(name)) for name in {line.author for line in lines} - {me}}
    there = Counter((int(at // slack), mine) for at, mine in had)

    def taken(moment, mine):
        """Whether aboleth has a message from then and from the same side that isn't accounted for yet."""
        when = next((key for at in (moment, moment - 1) if there[key := (int(at // slack), mine)] > 0), None)
        if when:
            there[when] -= 1
        return bool(when)

    times, rows, recent = Counter(), [], 0
    for line in lines:
        mine = int(line.author == me)
        if line.at >= until + slack + 1:
            break
        if line.at > now - DISAPPEARING:
            recent += 1
            continue
        if taken(line.at, mine):
            continue
        key = f"{line.at:.0f} {mine} {line.text}"
        times[key] += 1
        number = EXPORTED + hashlib.sha256(f"{key} {times[key]}".encode()).hexdigest()[:24]
        rows.append((chat, number, line.at, mine, "" if mine else people.get(line.author, chat), line.text))
    wrote = {row[4] for row in rows}
    names = {who: name for name, who in people.items() if who in wrote and who not in matcher.names and tidy(name)}
    if kind(chat) == "Friend" and chat not in matcher.names and tidy(title):
        names[chat] = tidy(title)
    return rows, names, recent


def add(path, files, zone, me=None, look=False, now=None, chosen=None):
    """Save what's missing from [(name, what opens the text)], all or nothing. `chosen` is {which file: its chat's id}.
    Returns (their own name, [what there is to say of each])."""
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=rw", uri=True, timeout=PATIENCE, isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")  # the linked device waits until this is done
        try:
            matcher, found, said = Matcher(db), [], []
            for n, (title, read) in enumerate(files, 1):
                try:
                    lines, seconds = parse(read().decode("utf-8", "replace"), zone)
                except ValueError as error:
                    found.append((title, None, [], 1))
                    said.append({"problem": str(error)})
                    continue
                slack = 1 if seconds else 60
                chat, same, how = matcher.chat(title, lines, slack) if lines else (None, 0, "it has only notices")
                if n in (chosen or {}):
                    chat, how = chosen[n], "you said so"
                found.append((title, chat, lines, slack))
                said.append({"lines": len(lines), "same": same, "problem": "" if chat else how, "how": how,
                             "names": (title, matcher.names.get(chat, chat))})
            me = me or mine_by(matcher, found)
            if not me:
                raise ValueError("it's not clear which messages are your own. Give the name you have in the exports with --me")
            for (title, chat, lines, slack), about in zip(found, said):
                if not chat:
                    continue
                if not any(line.author == me for line in lines) and kind(chat) == "Friend" and len({line.author for line in lines}) > 1:
                    about["problem"] = "none of its messages have your name"
                    continue
                rows, names, recent = missing(db, matcher, title, chat, lines, slack, me, now or time.time())
                db.executemany("INSERT OR IGNORE INTO messages VALUES (?, ?, ?, ?, ?, ?)", rows)
                db.executemany("INSERT OR IGNORE INTO names VALUES (?, ?)", names.items())
                if names:
                    db.execute("INSERT OR REPLACE INTO notes VALUES ('renamed', ?)", (str(time.time_ns()),))
                about.update(rows=rows, recent=recent, kind=kind(chat), unknown=len({row[4] for row in rows if row[4].endswith(ALONE)}),
                             first=lines[0].at if lines else None, last=lines[-1].at if lines else None)
            db.execute("ROLLBACK" if look else "COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
    return me, said


def main():
    parser = argparse.ArgumentParser(description="Add older WhatsApp messages from exported chats.")
    parser.add_argument("files", type=Path, nargs="+", help="exported chats, or folders with them in")
    parser.add_argument("--look", action="store_true", help="say what it would add, and add nothing")
    parser.add_argument("--names", action="store_true", help="show the names of the chats too")
    parser.add_argument("--chat", action="append", default=[], metavar="FILE=ID", help="which chat a file is, such as 2=447700900002@s.whatsapp.net")
    parser.add_argument("--me", help="your own name in the exports, if it can't be worked out")
    parser.add_argument("--zone", default=os.environ.get("ABOLETH_TZ") or "Europe/London", help="the time zone that the phone was in")
    parser.add_argument("--chats", type=Path, help="the folder with whatsapp.db, if it isn't aboleth's own")
    wanted = parser.parse_args()
    saved, zone = WhatsApp(wanted.chats).path, ZoneInfo(wanted.zone)
    try:
        if not saved.is_file():
            raise ValueError("link WhatsApp first, as the README says")
        files = exports(wanted.files)
        if not files:
            raise ValueError("there are no exported chats there")
        chosen = {}
        for pair in wanted.chat:
            number, _, who = pair.partition("=")
            if not number.isdigit() or not 1 <= int(number) <= len(files) or not who.endswith((PERSON, HIDDEN, GROUP)):
                raise ValueError("--chat takes the number of a file and a chat's id, such as 2=447700900002@s.whatsapp.net")
            chosen[int(number)] = who
        _, said = add(saved, files, zone, wanted.me, wanted.look, chosen=chosen)
    except (OSError, ValueError, sqlite3.Error, zipfile.BadZipFile) as error:
        sys.exit(f"Nothing was added: {error}")

    years = Counter()
    for n, about in enumerate(said, 1):
        if about["problem"]:
            print(f"File {n}: left out, because {about['problem']}." + (f" It's called {files[n - 1][0]}." if wanted.names else ""))
            continue
        rows = about["rows"]
        years.update(datetime.fromtimestamp(row[2], zone).year for row in rows)
        first, last = (datetime.fromtimestamp(about[key], zone).date() for key in ("first", "last"))
        print(f"File {n}: {'group' if about['kind'] == 'Group' else 'direct'}, {about['lines']:,} messages from {first} to {last}, "
              f"{len(rows):,} to add"
              + (f" up to {datetime.fromtimestamp(rows[-1][2], zone).date()}" if rows else "")
              + (f", {about['unknown']} people only known by name" if about["unknown"] else "")
              + (f", {about['recent']:,} from the last 90 days left out" if about["recent"] else "") + f". Matched because {about['how']}"
              + (": {} is {}".format(*about["names"]) if wanted.names else "") + ".")
    print(f"{years.total():,} {'would be' if wanted.look else 'were'} added: " + (", ".join(f"{n:,} in {year}" for year, n in sorted(years.items())) or "nothing"))


if __name__ == "__main__":
    main()
