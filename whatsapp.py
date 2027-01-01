"""Reads what was said on WhatsApp from the file that the linked device keeps (the whatsapp folder has that part).

The file is chats/whatsapp.db. Nothing here writes to it, and nothing here talks to WhatsApp.
"""

import os
import re
import sqlite3
from collections import namedtuple
from contextlib import closing
from pathlib import Path

FILE = "whatsapp.db"
PATIENCE = 30  # seconds to wait while something else is writing
PERSON, GROUP = "@s.whatsapp.net", "@g.us"  # how the ids end
UNKNOWN = "Someone"
SILENT = 3600  # seconds without a sign of life from the linked device until the page mentions it

Message = namedtuple("Message", "chat at mine author text")


class WhatsApp:
    def __init__(self, folder=None):
        self.path = Path(folder or os.environ.get("ABOLETH_CHATS") or Path(__file__).parent / "chats") / FILE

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

    def news(self, after):
        """(the number of the newest message, when the oldest one with a number above `after` was)"""
        found = self._rows("SELECT (SELECT max(rowid) FROM messages), min(at) FROM messages WHERE rowid > ?", (after,))
        newest, oldest = found[0] if found else (None, None)
        return newest or 0, oldest

    def sent(self, since=0):
        """[(when, chat)] for their own messages, oldest first."""
        return self._rows("SELECT at, chat FROM messages WHERE mine AND at >= ? ORDER BY at, rowid", (since,))

    def people(self):
        """[{id, name, also, messages}] for everyone with a name or a chat, with how much was sent to them."""
        names, sent = self.names(), dict(self._rows("SELECT chat, sum(mine) FROM messages GROUP BY chat"))
        return [{"id": who, "name": person(names, who), "also": [person({}, who)] if who in names and who.endswith(PERSON) else [],
                 "messages": sent.get(who) or 0} for who in names.keys() | sent.keys() if not who.endswith(GROUP)]

    def between(self, chat):
        """(how many messages from them, how many from others, the first time, the last) in one chat, or None if there are none."""
        mine, n, first, last = (self._rows("SELECT coalesce(sum(mine), 0), count(*), min(at), max(at) FROM messages WHERE chat = ?", (chat,))
                                or [(0, 0, None, None)])[0]
        return (mine, n - mine, first, last) if n else None

    def messages(self, start, end, chats, skip=0, most=-1):
        """What everyone said in some chats between two times, oldest first."""
        marks = ", ".join("?" * len(chats))
        return [Message(*row) for row in self._rows(
            f"SELECT chat, at, mine, author, text FROM messages WHERE at >= ? AND at < ? AND chat IN ({marks}) "
            "ORDER BY at, rowid LIMIT ? OFFSET ?", (start, end, *chats, most, skip))]


def person(names, who):
    """What to call someone: by their number if they have no name, since that's what WhatsApp shows."""
    return names.get(who) or (f"+{who.removesuffix(PERSON)}" if re.fullmatch(rf"\d+{PERSON}", who or "") else UNKNOWN)


def title(names, chat):
    """What a chat is called in whatsapp.md."""
    return names.get(chat) or ("Group chat" if chat.endswith(GROUP) else person(names, chat))
