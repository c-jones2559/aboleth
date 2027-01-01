"""The public demo: aboleth itself, with a made-up diary, and with nothing behind it that could be reached or broken.

Nobody signs in, so anyone can write. Each visitor's changes go in a copy of the diary that only they see, and all of
it lives in memory. At RESET the server stops, Docker starts it again, and a new diary is made that ends that day."""

import hashlib
import hmac
import json
import os
import secrets
import shutil
import socket
import sys
import threading
import time
from contextlib import closing
from datetime import datetime, timedelta
from http.cookies import CookieError, SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parent.parent)]

import generate
import server
import story
from collect import Collector
from stats import Stats
from store import Diary

RESET = 5  # o'clock
REFRESH = 300  # seconds between adding what today would have collected by now
MOST = 24  # visitors with changes of their own at once. After that, whoever has been quiet longest goes back to the start
IDLE = 3 * 3600  # seconds until a quiet visitor's changes go
SECRET = hashlib.sha256(f"aboleth-demo {socket.gethostname()}".encode()).digest()  # the same after a restart, so cookies still count
CLOSED = {"/api/phone", "/api/login", "/api/link", "/api/conversation", "/api/messages", "/api/reminder/test", "/monzo", "/monzo.js", "/monzo/callback", "/api/monzo",
          "/api/monzo/connect", "/api/monzo/disconnect"}
BANNER = '<p class="notice" id="demo">This is a demo with a made-up diary. Try anything: only you see your changes, and they reset every night.</p>\n'

# (file, what's there, what the demo has instead). Each has to be found exactly once, so a change to aboleth can't slip past.
PATCHES = [
    ("index.html", "<title>Aboleth</title>", "<title>Aboleth demo</title>"),
    ("index.html", '<p id="streak" hidden>', BANNER + '<p id="streak" hidden>'),
    ("ask.js", "Ask is off. The part that talks to Claude isn't running on the server, and the README says how to start it.",
     "Ask is off in this demo. In a real diary, Claude looks things up in it and answers here, with links to the days it used."),
    ("ask.js", "spending, places, who you messaged and the rest", "spending, places and the rest"),
    ("ask.js", "• anything in your saved Discord, WhatsApp and Instagram chats it then asks to see, which includes what other people wrote to you. It decides, a few rounds at a time\n", ""),
    ("ask.js", "People, groups and servers in chats go by their real names, or the name you gave them in Contacts. "
     "Someone on WhatsApp without a name goes by the last digits of their number. "
     "In chats, links are cut down to the site, and files aren't sent. "
     "Coordinates that someone wrote in a chat are taken out when aboleth recognises them. ", ""),
    ("style.css", "#placing, #undo {", "#demo { margin: .6rem 0 0; font-size: .85rem; color: var(--soft); }\n#placing, #undo {"),
    ("settings.js", '{ name: "Claude, for Ask", state', '{ name: "Ask", state'),
    ("settings.js", '  ["discord", "Discord", "Who you messaged, calls and what was said"],\n', ""),
    ("settings.js", '  ["whatsapp", "WhatsApp", "Who you messaged and what was said"],\n', ""),
    ("settings.js", '  ["instagram", "Instagram", "Who you messaged and what was said"],\n', ""),
    ("settings.js", ', whatsapp: "WhatsApp", instagram: "Instagram", discord: "Discord",\n', ",\n"),
    ("settings.js", " Saved Discord, WhatsApp and Instagram chats aren't in it.", ""),
]


class DemoCollector(Collector):
    """Answers for the made-up sources, and is never started, so it asks nothing of anyone."""

    def __init__(self, diary, life):
        super().__init__(diary, {"ABOLETH_TZ": story.ZONE, "ABOLETH_KEYS": str(diary.root.parent / "keys"), "ABOLETH_SOURCES": "/nowhere"})
        self.life = life

    def connected(self):
        return dict.fromkeys(("sleep", "health", "heart", "calendar", "reminders", "watching", "music", "games", "github", "files", "places", "spending", "weather"), "on")

    def connections(self):
        names = ("iPhone", "Monzo", "Navidrome", "Jellyfin", "Steam", "Dawarich", "Nextcloud calendars", "Nextcloud files", "Vikunja", "GitHub", "Weather")
        return [{"name": name, "state": "on", "at": time.time() - 60 * (n * 7 % 10), "problem": ""} for n, name in enumerate(names)]

    def coming(self, today):
        days = (today + timedelta(days=n) for n in range(1, 22))
        return {day: titles for day in days if (titles := [title for *_, title in generate.events_on(day)])}

    def minute(self, day):
        return (time.time() - generate.moment(day, 0)) / 60

    def heart_graph(self, day):
        until = self.minute(day)
        return [point for point in super().heart_graph(day) if point[0] + 10 <= until]

    def map(self, first, last):
        if not 0 <= (last - first).days <= 31:
            raise ValueError("Ask for a month at most.")
        lines, stops = [], []
        for n in range((last - first).days + 1):
            d = self.life.days.get(first + timedelta(days=n))
            if not d:
                continue
            until = self.minute(d.day)
            lines += [[d.day.isoformat(), mode, [[round(lat, 5), round(lon, 5)] for lat, lon in points]] for _, arrive, mode, _, points in d.legs if arrive <= until]
            stops += [[d.day.isoformat(), name, *place, round(min(end, until) - start)] for start, end, name, place in d.stops if start < until]
        return {"lines": lines, "stops": stops}


class Space:
    """A copy of the diary, and what answers for it."""

    def __init__(self, root, life, like=None):
        self.diary, self.used = Diary(root, story.LOCATION), time.monotonic()
        if like:  # the files are the same ones, so what's been read from them still counts
            old = like.diary.root
            self.diary.kept_ticks = {root / path.relative_to(old): kept for path, kept in list(like.diary.kept_ticks.items())}
        made = []

        def stats_for(diary):
            stats = Stats(diary)
            stats.kept = dict(like.stats.kept) if like else {}
            made.append(stats)
            return stats

        server.Stats = stats_for
        self.collector = DemoCollector(self.diary, life)
        self.handler = server.make_handler(self.diary, "", self.collector)
        self.stats = made[0]


class World:
    """The diary everyone starts with, and the copies of those who changed something."""

    def __init__(self, folder):
        self.folder, self.lock, self.spaces = Path(folder), threading.RLock(), {}
        now = datetime.now(generate.TZ)
        self.life = generate.Life(now.date())
        root = self.folder / "diary"
        generate.write_diary(root, self.life, now.timestamp())
        self.base = Space(root, self.life)
        rates, steps = generate.pulse(self.life)
        with closing(self.base.collector._open()) as db, db:
            db.executemany("INSERT OR REPLACE INTO pulse VALUES (?, ?)", rates)
            db.executemany("INSERT INTO events VALUES ('step_sample', ?, ?, ?, ?)", (
                (str(int(start)), start, end, json.dumps({"source": "Watch", "qty": n})) for start, end, n in steps))
        with open(self.folder / "diary.zip", "wb") as file:
            server.zip_diary(self.base.diary, file)
        # Reads every day once, so that the first visitor doesn't wait for it.
        server.achievements(self.base.stats, now.date())
        server.trends(self.base.stats, "all", now.date())
        self.base.diary.catalogues(["people", "games"])

    def space(self, visitor, changing):
        with self.lock:
            space = self.spaces.get(visitor)
            if not space and changing:
                self.tidy(MOST - 1)
                root = self.folder / "visitors" / secrets.token_hex(8) / "diary"
                self.copy(self.base.diary.root, root)
                space = self.spaces[visitor] = Space(root, self.life, self.base)
            space = space or self.base
            space.used = time.monotonic()
            return space

    @staticmethod
    def copy(old, new):
        """The same files under other names. aboleth saves by swapping in a new file, so the old one stays as it was."""
        for folder, _, names in os.walk(old):
            there = new / Path(folder).relative_to(old)
            there.mkdir(parents=True)
            for name in names:
                os.link(os.path.join(folder, name), there / name)

    def tidy(self, most=MOST):
        with self.lock:
            for visitor, space in sorted(self.spaces.items(), key=lambda pair: pair[1].used):
                if len(self.spaces) > most or time.monotonic() - space.used > IDLE:
                    del self.spaces[visitor]
                    shutil.rmtree(space.diary.root.parent, ignore_errors=True)

    def refresh(self):
        self.tidy()
        with self.lock:
            for space in (self.base, *self.spaces.values()):
                generate.refresh_today(space.diary.root, self.life.days[self.life.today], time.time())


def sign(name):
    return hmac.new(SECRET, name.encode(), "sha256").hexdigest()[:32]


def handler_for(world):
    class Handler(world.base.handler):
        def visitor(self):
            """Who this is, from a cookie that only this server could have made, or None."""
            try:
                cookie = SimpleCookie(self.headers.get("Cookie", "")).get("aboleth-demo")
            except CookieError:
                return None
            name, _, mark = (cookie.value if cookie else "").partition(".")
            return name if name and hmac.compare_digest(mark.encode(), sign(name).encode()) else None

        def end_headers(self):
            self.send_header("X-Robots-Tag", "noindex")
            if getattr(self, "fresh", None):
                secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
                self.send_header("Set-Cookie", f"aboleth-demo={self.fresh}.{sign(self.fresh)}; Path=/; HttpOnly; SameSite=Lax{secure}")
            super().end_headers()

        def handle_safely(self, action):
            self.fresh = None  # one of these can answer more than one request
            super().handle_safely(action)

        def closed(self):
            if urlsplit(self.path).path in CLOSED:
                self.reply(404, {"error": "That's off in the demo."})
                return True

        def get(self):
            if self.closed():
                return
            visitor = self.visitor()
            if not visitor:
                self.fresh = secrets.token_hex(12)
            world.space(visitor, False).handler.get(self)

        def post(self):
            if self.closed():
                return
            visitor = self.visitor()
            path = urlsplit(self.path).path
            if path == "/api/ask":
                return self.reply(400, {"error": "Ask is off in this demo."})
            if not visitor or self.headers.get("X-Aboleth") != "1":
                self.fresh = secrets.token_hex(12)
                return self.reply(403, {"error": "Reload the page first."})
            world.space(visitor, True).handler.post(self)

        def send_diary(self):
            with open(world.folder / "diary.zip", "rb") as file:
                self.send_response(200)
                for name, value in (("Content-Type", "application/zip"), ("Content-Length", str(os.fstat(file.fileno()).st_size)),
                                    ("Content-Disposition", 'attachment; filename="demo-diary.zip"'), ("X-Content-Type-Options", "nosniff")):
                    self.send_header(name, value)
                self.end_headers()
                shutil.copyfileobj(file, self.wfile)

    return Handler


def patched_page(folder):
    """A copy of the page with the demo's changes in it."""
    shutil.copytree(server.STATIC, folder)
    for name, old, new in PATCHES:
        text = (folder / name).read_text(encoding="utf-8")
        if text.count(old) != 1:
            raise SystemExit(f"{name} has changed, so the demo's patch for {old[:50]!r} needs another look")
        (folder / name).write_text(text.replace(old, new), encoding="utf-8")
    server.STATIC = folder


def next_reset(now):
    at = now.replace(hour=RESET, minute=0, second=0, microsecond=0)
    return at if at > now else (at + timedelta(days=1))


def main():
    folder = Path(os.environ.get("DEMO_DATA") or "/data")
    for old in folder.iterdir():
        shutil.rmtree(old) if old.is_dir() else old.unlink()
    patched_page(folder / "static")
    server.MAX_BODY = 100_000
    began = time.monotonic()
    world = World(folder)
    httpd = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("DEMO_PORT") or 8721)), handler_for(world))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    print(f"The demo is up, with {len(world.life.days):,} days made in {time.monotonic() - began:.0f}s", flush=True)
    end = next_reset(datetime.now(generate.TZ))
    while datetime.now(generate.TZ) < end:
        time.sleep(min(REFRESH, max(1, (end - datetime.now(generate.TZ)).total_seconds())))
        try:
            world.refresh()
        except OSError as error:  # such as a full disk, which the next reset puts right
            print(f"Couldn't refresh: {error}", flush=True)
    print("Starting again with a new diary", flush=True)


if __name__ == "__main__":
    main()
