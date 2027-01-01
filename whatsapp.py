"""Reads what was said on WhatsApp from the file that the linked device keeps (the whatsapp folder has that part).

The file is chats/whatsapp.db. Nothing here writes to it, and nothing here talks to WhatsApp. To link a phone from the
page, Door passes on the request to the part that does.
"""

import json
import os
import re
import socket
import sqlite3
from collections import namedtuple
from contextlib import closing
from pathlib import Path

PATIENCE = 30  # seconds to wait while something else is writing
PERSON, GROUP = "@s.whatsapp.net", "@g.us"  # how the ids end
INSTAGRAM_GROUP = "@group.instagram"  # and that of a group on Instagram, whose chats are read by the same code
UNKNOWN = "Someone"
SILENT = 3600  # seconds without a sign of life from the linked device until the page mentions it

CHUNK = 2000  # how many messages to read at a time

Message = namedtuple("Message", "chat at mine author text")
Said = namedtuple("Said", "id at to by mine text files")  # the same as a message in chats.py


class Door:
    """The way to the linked device's own container, a socket in a folder that only the two share (whatsapp/door.go)."""

    def __init__(self, folder=None):
        self.path = Path(folder or os.environ.get("ABOLETH_DOOR") or Path(__file__).parent / "whatsapp" / "door") / "whatsapp.sock"

    def say(self, word):
        """What it answers to "look", "link" or "stop": {state, problem, code, messages}. None if it isn't running."""
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as line:
                line.settimeout(5)
                line.connect(str(self.path))
                line.sendall(word.encode() + b"\n")
                with line.makefile("rb") as answer:
                    return json.loads(answer.read())
        except (OSError, ValueError):
            return None


class WhatsApp:
    FILE = "whatsapp.db"

    def __init__(self, folder=None):
        self.path = Path(folder or os.environ.get("ABOLETH_CHATS") or Path(__file__).parent / "chats") / self.FILE

    def _rows(self, sql, values=()):
        if not self.path.is_file():
            return []
        with closing(sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True, timeout=PATIENCE)) as db:
            try:
                return db.execute(sql, values).fetchall()
            except sqlite3.OperationalError as error:
                if "no such table" in str(error):  # made a moment ago, and still empty
                    return []
                raise

    def _note(self, name):
        found = self._rows("SELECT value FROM notes WHERE name = ?", (name,))
        return found[0][0] if found else ""

    @property
    def problem(self):
        """Why the linked device stopped, in words, or "" if it didn't."""
        return self._note("problem")

    @property
    def seen(self):
        """When the linked device was last known to be connected, or None."""
        return float(self._note("seen") or 0) or None

    def state(self, now):
        """("on", "off", "starting" or "problem", what's wrong)"""
        if not self.path.is_file():
            return "off", ""
        if self.problem:
            return "problem", self.problem
        if self.seen and now - self.seen > SILENT:
            return "problem", "the part that's linked to your phone isn't connected"
        return ("on" if self.seen else "starting"), ""

    def count(self):
        """(messages, those of them that are their own, when the oldest and newest were)"""
        found = self._rows("SELECT count(*), coalesce(sum(mine), 0), min(at), max(at) FROM messages")
        return found[0] if found else (0, 0, None, None)

    def names(self):
        """{id: name} for every person and group with a name."""
        return dict(self._rows("SELECT id, name FROM names"))

    @property
    def renamed(self):
        """Changes when a name does."""
        return self._note("renamed")

    @property
    def cleared(self):
        """Changes when messages were taken out."""
        return self._note("cleared")

    def news(self, after):
        """(the number of the newest message, when the oldest one with a number above `after` was)"""
        found = self._rows("SELECT (SELECT max(rowid) FROM messages), min(at) FROM messages WHERE rowid > ?", (after,))
        newest, oldest = found[0] if found else (None, None)
        return newest or 0, oldest

    def sent(self, since=0):
        """[(when, chat)] for their own messages, oldest first."""
        return self._rows("SELECT at, chat FROM messages WHERE mine AND at >= ? ORDER BY at, rowid", (since,))

    def people(self):
        """[{id, name, also, messages, wrote}] for everyone with a name or a chat: how much was sent to them, and whether there's a chat."""
        names, sent = self.names(), dict(self._rows("SELECT chat, sum(mine) FROM messages GROUP BY chat"))
        return [{"id": who, "name": person(names, who), "also": [person({}, who)] if who in names and who.endswith(PERSON) else [],
                 "messages": sent.get(who) or 0, "wrote": who in sent} for who in names.keys() | sent.keys() if kind(who) == "Friend" and not who.endswith("@member.instagram")]

    def between(self, chat):
        """(how many messages from them, how many from others, the first time, the last) in one chat, or None if there are none."""
        mine, n, first, last = (self._rows("SELECT coalesce(sum(mine), 0), count(*), min(at), max(at) FROM messages WHERE chat = ?", (chat,))
                                or [(0, 0, None, None)])[0]
        return (mine, n - mine, first, last) if n else None

    def latest(self, chat, skip, most):
        """The last messages in one chat but for the newest `skip`, oldest first."""
        return [Message(*row) for row in reversed(self._rows(
            "SELECT chat, at, mine, author, text FROM messages WHERE chat = ? ORDER BY at DESC, rowid DESC LIMIT ? OFFSET ?", (chat, most, skip)))]

    def met(self):
        """Everyone who wrote something, and every chat. Not everyone in the phone's list of contacts."""
        return sorted({who for row in self._rows("SELECT DISTINCT chat, author FROM messages") for who in row if who})

    @property
    def me(self):
        """Nobody's id: their own messages are marked, and have no author."""
        return None

    @property
    def done(self):
        """The time up to which everything is here. What was sent while it wasn't connected comes when it is again."""
        return self.seen or 0

    def messages(self, start, end, to=None, words=(), newest=False, after=None):
        """The messages between two times, as Chats.messages() gives them. `to` is ("Friend" or "Group", id)."""
        words = [word.casefold() for word in words if word]
        low, high = after or (start, -1), (end, -1)
        where, order = "(at, rowid) > (?, ?) AND (at, rowid) < (?, ?)" + (" AND chat = ?" if to else ""), "DESC" if newest else "ASC"
        while True:
            rows = self._rows(f"SELECT at, rowid, chat, mine, author, text FROM messages WHERE {where} "
                              f"ORDER BY at {order}, rowid {order} LIMIT {CHUNK}", (*low, *high, *(to[1:] if to else ())))
            for at, number, chat, mine, author, text in rows:
                if not words or any(word in text.casefold() for word in words):
                    yield Said((at, number), at, [kind(chat), chat], author, bool(mine), text, [])
            if len(rows) < CHUNK:
                return
            low, high = (low, rows[-1][:2]) if newest else (rows[-1][:2], high)

    def talk(self, start, end, chats, skip=0, most=-1):
        """What everyone said in some chats between two times, oldest first."""
        marks = ", ".join("?" * len(chats))
        return [Message(*row) for row in self._rows(
            f"SELECT chat, at, mine, author, text FROM messages WHERE at >= ? AND at < ? AND chat IN ({marks}) "
            "ORDER BY at, rowid LIMIT ? OFFSET ?", (start, end, *chats, most, skip))]


def kind(who):
    return "Group" if who.endswith((GROUP, INSTAGRAM_GROUP)) else "Friend"


def person(names, who):
    """What to call someone: by their number if they have no name, since that's what WhatsApp shows."""
    return names.get(who) or (f"+{who.removesuffix(PERSON)}" if re.fullmatch(rf"\d+{PERSON}", who or "") else UNKNOWN)


def title(names, chat):
    """What a chat is called in whatsapp.md or instagram.md."""
    return names.get(chat) or ("Group chat" if kind(chat) == "Group" else person(names, chat))


def mentions(names, text):
    """With names for the numbers of people who are mentioned, where there's one."""
    return re.sub(r"(?<![\w.])@(\d{6,})\b", lambda match: f"@{names.get(match[1] + PERSON, match[1])}", text)
