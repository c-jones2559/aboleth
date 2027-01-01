"""Keeps what was said on Discord, in one SQLite file apart from the diary.

The file is chats/discord.db. Only the user aboleth runs as can read it. Nothing is ever taken out of it, so a message
that's deleted on Discord later is still here. People's names aren't in it: the collector has those.
"""

import json
import os
import re
import sqlite3
from collections import namedtuple
from contextlib import closing, suppress
from pathlib import Path

from discord_history import CALL, SPOKEN, id_at, sent, web

FILE = "discord.db"
PATIENCE = 30  # seconds to wait while something else is writing
CHUNK = 1000  # messages to read at a time, so that a slow reader doesn't hold up the writing
LAST = 1 << 63  # above any id
TABLES = """
    CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, kind TEXT, place TEXT, author TEXT, text TEXT, files TEXT);
    CREATE INDEX IF NOT EXISTS by_place ON messages (kind, place, id);
    CREATE TABLE IF NOT EXISTS reading (place TEXT PRIMARY KEY, newest INTEGER, until REAL, shut INTEGER);
    CREATE TABLE IF NOT EXISTS notes (name TEXT PRIMARY KEY, value TEXT);
"""

# `to` is where it was written, as [kind of place, id], and `by` is the id of who wrote it.
Message = namedtuple("Message", "id at to by mine text files")


def _plain(text):
    """Custom emoji as :name:. Mentions stay as Discord's codes."""
    return re.sub(r"<a?:(\w+):\d+>", r":\1:", str(text or ""))


def _words(message):
    parts = [_plain(message.get("content")), *(f"[sticker: {s.get('name', '')}]" for s in message.get("sticker_items") or [])]
    for copy in message.get("message_snapshots") or []:
        parts.append(f"[forwarded] {_words(copy.get('message') or {})}".rstrip())
    return "\n".join(part for part in parts if part.strip())


def from_discord(message, to):
    """What to save of a message as Discord sends it, or None if it's only a notice."""
    kind = message["type"]
    text = _words(message) if kind in SPOKEN else "[call]" if kind == CALL else ""
    copies = [copy.get("message") or {} for copy in message.get("message_snapshots") or []]
    files = [{"name": " ".join(str(f.get("filename") or "file").split()), "url": f["url"]}
             for part in (message, *copies) for f in part.get("attachments") or [] if web(f.get("url"))]
    if kind not in (*SPOKEN, CALL) or not (text or files):
        return None
    return int(message["id"]), *to, message["author"]["id"], text, json.dumps(files, ensure_ascii=False)


def from_package(number, text, links, to, me):
    """The same for one of someone's own messages in their data package, where files are links in one string."""
    files = [{"name": url.partition("?")[0].rpartition("/")[2] or "file", "url": url} for url in links.split() if web(url)]
    return (number, *to, me, _plain(text), json.dumps(files, ensure_ascii=False)) if text or files else None


def readable(text, name):
    """Mentions as names. `name` is asked with a kind and an id."""
    text = re.sub(r"<@!?(\d+)>", lambda match: f"@{name('Friend', match[1])}", text)
    text = re.sub(r"<#(\d+)>", lambda match: f"#{name('Channel', match[1])}", text)
    return re.sub(r"<@&\d+>", "@role", text)


class Chats:
    def __init__(self, folder=None):
        self.path = Path(folder or os.environ.get("ABOLETH_CHATS") or Path(__file__).parent / "chats") / FILE

    # writing

    def _write(self):
        with suppress(PermissionError):  # when the folder is someone else's. The file is still private
            self.path.parent.chmod(0o700)
        os.close(os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600))  # so it's private from the start
        db = sqlite3.connect(self.path, timeout=PATIENCE)
        db.executescript(TABLES)
        return db

    def ready(self, me):
        """Whether it can be written to, which fails if not, and whose chats these are."""
        with closing(self._write()) as db, db:
            db.execute("INSERT OR REPLACE INTO notes VALUES ('me', ?)", (json.dumps(me),))

    def add(self, rows, place=None, newest=0, until=None, shut=0, replace=True):
        """Save messages, and with a `place` how far it has been read, in one go."""
        with closing(self._write()) as db, db:
            db.executemany(f"INSERT OR {'REPLACE' if replace else 'IGNORE'} INTO messages VALUES (?, ?, ?, ?, ?, ?)",
                           [row for row in rows if row])
            if place:
                db.execute("INSERT INTO reading VALUES (?1, ?2, ?3, ?4) ON CONFLICT (place) DO UPDATE SET "
                           "newest = max(newest, ?2), until = coalesce(?3, until), shut = ?4", (place, newest, until, shut))

    def add_page(self, messages, *args, **more):
        """The same for [(a message as Discord sends it, where it was written)]."""
        self.add([from_discord(message, to) for message, to in messages], *args, **more)

    def finished(self, moment):
        with closing(self._write()) as db, db:
            db.execute("INSERT OR REPLACE INTO notes VALUES ('done', ?)", (json.dumps(moment),))

    def set_pause(self, until, pace):
        with closing(self._write()) as db, db:
            db.execute("INSERT OR REPLACE INTO notes VALUES ('pause', ?)", (json.dumps([until, pace]),))

    # reading, which never makes the file

    def _rows(self, sql, values=(), words=()):
        if not self.path.is_file():
            return []
        with closing(sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True, timeout=PATIENCE)) as db:
            if words:
                looked_for = [word.casefold() for word in words]
                db.create_function("said", 1, lambda text: any(word in text.casefold() for word in looked_for))
            try:
                return db.execute(sql, values).fetchall()
            except sqlite3.OperationalError as error:
                if "no such table" in str(error):  # made a moment ago, and still empty
                    return []
                raise

    def _note(self, name, default):
        found = self._rows("SELECT value FROM notes WHERE name = ?", (name,))
        return json.loads(found[0][0]) if found else default

    @property
    def me(self):
        return self._note("me", None)

    @property
    def done(self):
        """When everything was last read to the end."""
        return self._note("done", 0)

    def pause(self):
        """(when Discord can be asked again, how many seconds to leave between requests)"""
        return self._note("pause", [0, 0])

    def reading(self, place):
        """(the newest id read, the time up to which it's complete, whether it's shut) for a chat or server."""
        found = self._rows("SELECT newest, coalesce(until, 0), shut FROM reading WHERE place = ?", (place,))
        return found[0] if found else (0, 0, 0)

    def between(self, to):
        """(how many messages from them, how many from others, the first time, the last) in one place, or None if there are none."""
        found = self._rows("SELECT coalesce(sum(author = ?), 0), count(*), min(id), max(id) FROM messages WHERE kind = ? AND place = ? "
                           "AND text <> '[call]'", (self.me, *to))
        mine, n, first, last = found[0] if found else (0, 0, None, None)
        return (mine, n - mine, sent(first), sent(last)) if n else None

    def latest(self, to, skip, most):
        """The last messages in one place but for the newest `skip`, oldest first."""
        rows = self._rows("SELECT id, author, text, files FROM messages WHERE kind = ? AND place = ? ORDER BY id DESC LIMIT ? OFFSET ?",
                          (*to, most, skip))
        me = self.me
        return [Message(n, sent(n), list(to), author, author == me, text, json.loads(files)) for n, author, text, files in reversed(rows)]

    def count(self):
        found = self._rows("SELECT count(*) FROM messages")
        return found[0][0] if found else 0

    def messages(self, start, end, to=None, words=(), newest=False, after=0):
        """The messages between two times, oldest first unless `newest`. Any one of the words has to be in it."""
        low, high, me = max(id_at(start) - 1, after), id_at(end), self.me
        words = [word for word in words if word]
        where = "id > ? AND id < ?" + (" AND kind = ? AND place = ?" if to else "") + (" AND said(text)" if words else "")
        while True:
            rows = self._rows(f"SELECT id, kind, place, author, text, files FROM messages WHERE {where} "
                              f"ORDER BY id {'DESC' if newest else 'ASC'} LIMIT {CHUNK}", (low, min(high, LAST - 1), *(to or ())), words)
            for number, kind, place, author, text, files in rows:
                yield Message(number, sent(number), [kind, place], author, author == me, text, json.loads(files))
            if len(rows) < CHUNK:
                return
            low, high = (low, rows[-1][0]) if newest else (rows[-1][0], high)
