#!/usr/bin/env python3
"""aboleth: a small web page for writing a markdown diary. Python standard library only."""

import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
import zipfile
from datetime import date, datetime, timedelta
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from achievements import achievements
from ask import Asker, Helper
from collect import Collector, NotReady
from contacts import Contacts, about, people_in
from reminder import Reminder
from settings import Settings
from stats import Stats
from status import Status
from store import Conflict, Diary, is_list
from timeline import Timeline
from trends import trends, trends_of
from whatsapp import Door

STATIC = Path(__file__).parent / "static"
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/login": ("login.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/merge.js": ("merge.js", "text/javascript; charset=utf-8"),
    "/undo.js": ("undo.js", "text/javascript; charset=utf-8"),
    "/rules.js": ("rules.js", "text/javascript; charset=utf-8"),
    "/facts.js": ("facts.js", "text/javascript; charset=utf-8"),
    "/pixel.woff2": ("pixel.woff2", "font/woff2"),
    "/arrange.js": ("arrange.js", "text/javascript; charset=utf-8"),
    "/day.js": ("day.js", "text/javascript; charset=utf-8"),
    "/annotate.js": ("annotate.js", "text/javascript; charset=utf-8"),
    "/timeline.js": ("timeline.js", "text/javascript; charset=utf-8"),
    "/overview.js": ("overview.js", "text/javascript; charset=utf-8"),
    "/trends.js": ("trends.js", "text/javascript; charset=utf-8"),
    "/ask.js": ("ask.js", "text/javascript; charset=utf-8"),
    "/settings.js": ("settings.js", "text/javascript; charset=utf-8"),
    "/link.js": ("link.js", "text/javascript; charset=utf-8"),
    "/contacts.js": ("contacts.js", "text/javascript; charset=utf-8"),
    "/map.js": ("map.js", "text/javascript; charset=utf-8"),
    "/return.js": ("return.js", "text/javascript; charset=utf-8"),
    "/swipe.js": ("swipe.js", "text/javascript; charset=utf-8"),
    "/world.json": ("world.json", "application/json"),
    "/achievements.js": ("achievements.js", "text/javascript; charset=utf-8"),
    "/monzo": ("monzo.html", "text/html; charset=utf-8"),
    "/monzo.js": ("monzo.js", "text/javascript; charset=utf-8"),
    "/login.js": ("login.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/icon.png": ("icon.png", "image/png"),
    "/logo.svg": ("logo.svg", "image/svg+xml"),
    "/manifest.json": ("manifest.json", "application/manifest+json"),
}
PUBLIC = {"/facts.js", "/pixel.woff2", "/login", "/login.js", "/style.css", "/icon.png", "/logo.svg", "/manifest.json"}
MAX_BODY = 5_000_000
OFFLINE_DAYS = 30  # how much of the diary a phone keeps for when it has no signal
MEMORY_DAYS = 7  # how many days ahead it has "on this day" for
# The page is public so a phone can fetch a new version of it while signed out. What's written isn't.
PUBLIC |= {"/", "/app.js", "/merge.js", "/undo.js", "/rules.js", "/arrange.js", "/day.js", "/annotate.js", "/timeline.js", "/overview.js", "/trends.js", "/ask.js", "/settings.js", "/link.js", "/contacts.js", "/map.js", "/return.js", "/swipe.js", "/achievements.js",
           "/sw.js", "/worker"}
PUBLIC |= {"/monzo", "/monzo.js", "/monzo/callback"}  # Monzo's email can open in a browser that isn't signed in


def local_time(tz_name):
    """The time where the person writing is, using the timezone their browser reports."""
    try:
        return datetime.now(ZoneInfo(tz_name))
    except (KeyError, ValueError, OSError, TypeError):
        return datetime.now().astimezone()


def parse_day(text):
    day = date.fromisoformat(text)
    if day.isoformat() != text:
        raise ValueError("Dates look like 2026-12-25.")
    return day


def page_version():
    """Changes whenever any file of the page does."""
    digest = hashlib.sha256()
    for path in sorted(STATIC.iterdir()):
        digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


def page_file(path, version):
    """One file of the page. HTML asks for its other files by version, as in /app.js?v=1a2b.

    Proxies and browsers can hold on to old files whatever headers we send, so a new version
    needs new addresses, or an old script could end up in a new page."""
    name, kind = FILES[path]
    body = (STATIC / name).read_bytes()
    if name.endswith(".html"):
        body = re.sub(rb'((?:href|src)="/[\w-]+\.\w+)"', rb'\1?v=' + version.encode() + rb'"', body)
    if name.endswith(".css"):
        body = re.sub(rb'url\("(/[\w-]+\.\w+)"\)', rb'url("\1?v=' + version.encode() + rb'")', body)
    return body, kind


def worker_script(version):
    """sw.js, stamped with the version and the addresses of the files to keep."""
    page = [path if path == "/" else f"{path}?v={version}" for path in FILES
            if not path.startswith(("/login", "/monzo")) and path != "/world.json"]  # none of these work offline
    stamp = f'const VERSION = "{version}";\nconst PAGE = {json.dumps(page)};\n'
    return stamp.encode() + (STATIC / "sw.js").read_bytes()


def day_facts(diary, day, collector=None, status=()):
    """Everything in a day's folder but the entry, and where life was, which is worked out."""
    files = diary.facts(day)
    annotations = diary.annotations(day, files)
    for file in files:
        if file["name"] == "heart" and collector:  # its file only has a line for each hour
            file["points"] = collector.heart_graph(day)
    summary = diary.summary("day", day)
    if summary:
        files.append({"name": "summary", "fields": {}, "lines": [], "summary": summary})
    # Files that start with a dot are left out, so no file can have these names.
    if annotations:
        files.append({"name": ".annotations", "fields": {}, "lines": [], "annotations": annotations})
    if status:
        files.append({"name": ".status", "fields": {}, "lines": [], "rows": status})
    return files


def offline_copy(diary, moment, collector, status):
    """Everything the page needs to carry on without the server."""
    now = diary.now(moment)
    days = [date.fromisoformat(now["calendar"]) - timedelta(days=n) for n in range(OFFLINE_DAYS)]
    entries = [entry for entry in map(diary.read, days) if entry["version"]]
    groups = diary.groups()
    lists = [group for group in groups if is_list(group)]
    seen = diary.catalogues([group["key"] for group in lists])
    # From yesterday, which it still is before dawn.
    ahead = [days[0] + timedelta(days=n) for n in range(-1, MEMORY_DAYS + 1)]
    statuses = status.many(days, date.fromisoformat(now["day"]))
    return {"now": now, "groups": groups, "from": days[-1].isoformat(), "to": days[0].isoformat(),
            "streaks": diary.streaks(days[-1]), "entries": entries,
            "facts": {day.isoformat(): day_facts(diary, day, collector, statuses[day]) for day in days},
            "seen": seen,
            "added": {},  # unused, but a page kept on a device from before December 2026 breaks without it
            "memories": {day.isoformat(): diary.memories(day) for day in ahead},
            "sources": collector.connected() if collector else {}, "settings": Settings(diary).read()}


def settings_page(diary, collector, ask_ready, reminder=None, linking=None):
    """What the Settings page shows. Keys and passwords stay in .env, and nothing here says what they are."""
    folder = diary.root / ".aboleth"
    try:
        runs = json.loads((folder / "summary_runs.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        runs = None
    try:  # the backup script touches this file when it's done
        backup = (folder / "last-backup").stat().st_mtime
    except FileNotFoundError:
        backup = None
    return {"settings": Settings(diary).read(), "connections": collector.connections() if collector else [],
            "linking": linking, "ask": ask_ready, "summaries": runs, "backup": backup,
            # How many there are, or None when there's nobody to link yet.
            "contacts": len(contacts) if (contacts := Contacts(diary).read()) or (collector and collector.has_accounts()) else None,
            "reminder": {"zone": reminder.zone_name, "problem": reminder.problem} if reminder else None}


class NotAllowed(Exception):
    """The password was wrong, or was typed too long ago."""


class Linking:
    """Linking WhatsApp and Discord from the Settings page. Both need the password again, so without one there's no linking.

    The QR code only goes to whoever typed it, who gets a ticket to follow how the link is going."""

    LASTS = 900  # seconds that a ticket counts for

    def __init__(self, collector, door, right):
        self.collector, self.door, self.right = collector, door, right
        self.ticket, self.until = "", 0

    def state(self):
        """What the page may know without the password."""
        found = self.door.say("look")
        if found:
            whatsapp = {"state": found["state"], "problem": found["problem"]}
        else:  # the reader could be too old to have a door, and linked all the same
            whatsapp = {"state": "linked" if self.collector.whatsapp_state()[0] == "on" else "off", "problem": ""}
        return {"whatsapp": whatsapp, "discord": {"on": bool(self.collector.discord), "here": bool(self.collector.discord_token.read())}}

    def act(self, data):
        op = data["op"]
        if op in ("whatsapp", "discord") and not self.right(data["password"]):
            raise NotAllowed("Wrong password.")
        if op == "discord":
            return {"unsure": self.collector.link_discord(data["token"]), "linking": self.state()}
        if op == "forget discord":
            self.collector.forget_discord()
            return {"linking": self.state()}
        if op == "whatsapp":
            self.ticket, self.until = secrets.token_urlsafe(24), time.monotonic() + self.LASTS
            return {"ticket": self.ticket, **(self.door.say("link") or {"state": "off"})}
        if op in ("look", "stop"):
            if time.monotonic() > self.until or not hmac.compare_digest(str(data["ticket"]).encode(), self.ticket.encode()):
                raise NotAllowed("That took too long. Start again.")
            self.until = time.monotonic() + self.LASTS  # the history can take longer than that to arrive
            return self.door.say(op) or {"state": "off"}
        raise ValueError("Unknown change.")


def contacts_page(diary, accounts):
    """What the Contacts page shows: who's linked, everyone on the list of people and every account there is."""
    people = people_in(diary.groups())
    ticked = diary.catalogue(people["key"]) if people else {}
    names = [item["name"] for item in people["items"]] if people else []
    names = [*names, *(name for name in ticked if name not in names)]
    return {"contacts": Contacts(diary).read(), "accounts": accounts,
            "people": [{"name": name, "aliases": next((i["aliases"] for i in people["items"] if i["name"] == name), []),
                        **{key: ticked.get(name, {}).get(key, empty) for key, empty in (("days", 0), ("last", ""))}}
                       for name in names]}


def zip_diary(diary, file):
    """Everything that's written in the diary, but not aboleth's own notes in .aboleth."""
    with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as pack:
        for folder, folders, names in os.walk(diary.root):
            folders[:] = sorted(name for name in folders if not name.startswith("."))
            for name in sorted(names):
                path = Path(folder) / name
                if name.startswith(".") or path.is_symlink():
                    continue
                try:
                    pack.write(path, Path("diary") / path.relative_to(diary.root))
                except (FileNotFoundError, ValueError):
                    continue  # taken away just now, or dated before 1980, which a zip can't say


def clean_entry(data):
    activities = data["activities"]
    strings = [data[key] for key in ("version", "rating", "song", "text")]
    if not isinstance(activities, dict) or not all(isinstance(s, str) for s in strings):
        raise ValueError("That entry isn't in the right shape.")
    if not all(isinstance(data.get(key, ""), str) for key in ("written", "by")):
        raise ValueError("That entry isn't in the right shape.")
    for values in activities.values():
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise ValueError("That entry isn't in the right shape.")
    return data


def edit_timeline(timeline, data):
    period = [data.get(key, "") for key in ("from", "to", "kind", "text")]
    if data["op"] == "born":
        timeline.set_born(data["born"])
    elif data["op"] == "add":
        timeline.add(*period, data.get("ends", ""))
    elif data["op"] == "change":
        timeline.change(data["line"], *period)
    elif data["op"] == "remove":
        timeline.remove(data["line"])
    elif data["op"] == "ended":
        timeline.answer(data["line"], bool(data["ended"]))
    else:
        raise ValueError("Unknown change.")


def make_handler(diary, password="", collector=None, claude=None, reminder=None):
    lock = threading.Lock()
    stats = Stats(diary)
    status = Status(stats, collector)
    timeline = Timeline(diary.root)
    asker = Asker(diary, stats, claude, lock, collector and collector.chats, collector, collector and collector.whatsapp,
                  collector and collector.instagram)
    login_lock = threading.Lock()

    def right(typed):
        with login_lock:  # one guess at a time, one second each
            if hmac.compare_digest(str(typed).encode(), password.encode()):
                return True
            time.sleep(1)
            return False

    linking = Linking(collector, Door(), right) if password and collector else None
    token = hashlib.scrypt(password.encode(), salt=b"aboleth-cookie", n=2**14, r=8, p=1).hex()

    class Handler(BaseHTTPRequestHandler):
        timeout = 30

        def log_message(self, *args):
            pass

        def reply(self, status, body, kind="application/json", headers=()):
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            if "Cache-Control" not in dict(headers):
                self.send_header("Cache-Control", "no-store" if kind == "application/json" else "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
            for name, value in headers:
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def send_diary(self):
            with tempfile.TemporaryFile() as file:
                zip_diary(diary, file)
                size = file.tell()
                file.seek(0)
                self.send_response(200)
                for name, value in (("Content-Type", "application/zip"), ("Content-Length", str(size)),
                                    ("Content-Disposition", f'attachment; filename="diary-{date.today()}.zip"'),
                                    ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff")):
                    self.send_header(name, value)
                self.end_headers()
                shutil.copyfileobj(file, self.wfile)

        def signed_in(self):
            if not password:
                return True
            try:
                cookie = SimpleCookie(self.headers.get("Cookie", "")).get("aboleth")
            except CookieError:
                return False
            return bool(cookie) and hmac.compare_digest(cookie.value.encode(), token.encode())

        def handle_safely(self, action):
            try:
                action()
            except Conflict:
                self.reply(409, {"error": "This day was changed somewhere else."})
            except (ValueError, KeyError, TypeError, AttributeError) as error:
                self.reply(400, {"error": str(error) or "Bad request."})
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass
            except OSError as error:
                print(f"disk error: {error}", flush=True)
                self.reply(500, {"error": "The server couldn't reach the diary folder."})

        def do_GET(self):
            self.handle_safely(self.get)

        def do_POST(self):
            self.handle_safely(self.post)

        def get(self):
            url = urlsplit(self.path)
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            if url.path not in PUBLIC and not self.signed_in():
                if url.path.startswith("/api/"):
                    return self.reply(401, {"error": "Sign in again."})
                return self.reply(303, b"", "text/plain", [("Location", "/login")])
            if url.path in FILES:
                version = page_version()
                if query.get("v", version) != version:
                    return self.reply(404, {"error": "That version of the page is gone."})
                # The coastline is big and doesn't change with the rest of the page.
                keep = [("Cache-Control", "private, max-age=604800")] if url.path == "/world.json" else []
                return self.reply(200, *page_file(url.path, version), keep)
            # /worker has no .js on the end because proxies pick what to cache by the ending.
            # /sw.js is its first address, still asked for by devices that started with it.
            if url.path in ("/worker", "/sw.js"):
                return self.reply(200, worker_script(page_version()), "text/javascript; charset=utf-8")
            if url.path == "/api/map":  # outside the lock, because Dawarich can be slow
                try:
                    if not collector:
                        raise NotReady("it isn't set up")
                    return self.reply(200, collector.map(parse_day(query["from"]), parse_day(query["to"])))
                except NotReady as error:
                    return self.reply(200, {"problem": str(error)})
            if url.path == "/api/ask":  # also outside the lock, because Asker holds it while it searches
                return self.reply(200, asker.result(query["id"]) if "id" in query else {"ready": asker.ready()})
            if url.path == "/api/settings":
                return self.reply(200, settings_page(diary, collector, asker.ready(), reminder, linking and linking.state()))
            if url.path == "/api/contacts":
                accounts = collector.accounts() if collector else {}  # outside the lock, because collecting can be slow
                with lock:
                    return self.reply(200, contacts_page(diary, accounts))
            if url.path == "/api/download":
                return self.send_diary()
            if url.path == "/monzo/callback":
                ours = collector and collector.monzo.finish(query)
                return self.reply(303, b"", "text/plain", [("Location", "/monzo" if ours else "/monzo?expired")])
            if url.path == "/api/monzo" and collector:
                return self.reply(200, collector.monzo.status())
            with lock:
                if url.path == "/api/offline":
                    return self.reply(200, offline_copy(diary, local_time(query.get("tz")), collector, status))
                if url.path == "/api/now":
                    return self.reply(200, diary.now(local_time(query.get("tz"))))
                if url.path == "/api/activities":
                    return self.reply(200, diary.groups())
                if url.path == "/api/catalogue":
                    return self.reply(200, diary.catalogue(query["group"]))
                if url.path == "/api/streaks":
                    return self.reply(200, diary.streaks(parse_day(query["day"])))
                if url.path == "/api/facts":
                    day, today = parse_day(query["day"]), date.fromisoformat(diary.now(local_time(query.get("tz")))["day"])
                    return self.reply(200, day_facts(diary, day, collector, status.rows(day, today)))
                if url.path == "/api/timeline":
                    return self.reply(200, timeline.read())
                if url.path == "/api/overview":
                    today = date.fromisoformat(diary.now(local_time(query.get("tz")))["day"])
                    span, day = query["span"], parse_day(query["day"])
                    return self.reply(200, {**stats.overview(span, day, today), "summary": diary.summary(span, day)})
                if url.path == "/api/trends":
                    today = date.fromisoformat(diary.now(local_time(query.get("tz")))["day"])
                    if "name" in query:
                        return self.reply(200, trends_of(stats, query["range"], today, query["key"], query["name"]))
                    return self.reply(200, trends(stats, query["range"], today))
                if url.path == "/api/achievements":
                    today = date.fromisoformat(diary.now(local_time(query.get("tz")))["day"])
                    return self.reply(200, achievements(stats, today))
                if url.path == "/api/entry":
                    return self.reply(200, diary.read(parse_day(query["day"])))
                if url.path == "/api/edits":
                    return self.reply(200, diary.edits(parse_day(query["day"]), query.get("by", ""), time.time()))
            self.reply(404, {"error": "Not found."})

        def post_from_phone(self):
            """Shortcuts and other apps can't sign in, so they send a key of their own instead."""
            key = collector.phone_key if collector else ""
            sent = self.headers.get("Authorization", "")
            if not key or not hmac.compare_digest(sent.encode(), f"Bearer {key}".encode()):
                return self.reply(401, {"error": "Wrong or missing key."})
            length = int(self.headers.get("Content-Length", 0))
            if not 0 <= length <= MAX_BODY:
                return self.reply(413, {"error": "That's too big to save."})
            self.reply(200, collector.receive(self.rfile.read(length)))

        def post(self):
            if urlsplit(self.path).path == "/api/phone":
                return self.post_from_phone()
            # Browsers won't send this header from another site without asking first,
            # so other pages can't write to the diary.
            if self.headers.get("X-Aboleth") != "1":
                return self.reply(403, {"error": "Missing header."})
            length = int(self.headers.get("Content-Length", 0))
            if not 0 <= length <= MAX_BODY:
                return self.reply(413, {"error": "That's too big to save."})
            data = json.loads(self.rfile.read(length))
            path = urlsplit(self.path).path

            if path == "/api/login":
                if not right(data["password"]):
                    return self.reply(401, {"error": "Wrong password."})
                cookie = f"aboleth={token}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax"
                if self.headers.get("X-Forwarded-Proto") == "https":
                    cookie += "; Secure"
                return self.reply(200, {}, headers=[("Set-Cookie", cookie)])

            if not self.signed_in():
                return self.reply(401, {"error": "Sign in again."})
            if path == "/api/monzo/connect" and collector:
                return self.reply(200, {"address": collector.monzo.begin(data["redirect"])})
            if path == "/api/monzo/disconnect" and collector:
                collector.monzo.disconnect()
                return self.reply(200, collector.monzo.status())
            if path == "/api/conversation":  # sent, not in the address, because proxies keep those in their logs
                try:
                    if not collector:
                        raise NotReady("Discord isn't connected")
                    asked = parse_day(data["day"]), str(data["name"]), int(data.get("after") or 0)
                    app = data.get("source")
                    return self.reply(200, collector.saved_talk(app, *asked) if app in collector.saved else collector.conversation(*asked))
                except NotReady as error:
                    return self.reply(200, {"problem": str(error)})
            if path == "/api/messages" and collector:
                return self.reply(200, collector.latest(str(data["kind"]), str(data["id"]), int(data.get("skip") or 0)))
            if path == "/api/link" and linking:  # outside the lock, because Discord can be slow
                try:
                    return self.reply(200, linking.act(data))
                except NotAllowed as error:
                    return self.reply(403, {"error": str(error)})
            if path == "/api/reminder/test" and reminder:  # outside the lock, because ntfy can be slow
                return self.reply(200, {"problem": reminder.test()})
            if path == "/api/contact":  # a name isn't put in the address either
                name, today = str(data["name"]), date.fromisoformat(diary.now(local_time(data.get("tz")))["day"])
                known = {}
                if collector:  # before the lock, as above
                    contact = next((c for c in Contacts(diary).read() if c["name"] == name), {"accounts": {}})
                    known = {(kind, a["id"]): collector.about_account(kind, a["id"]) for kind, listed in contact["accounts"].items() for a in listed}
                with lock:
                    found = about(diary, stats, name, today, lambda *account: known.get(account))
                return self.reply(200, found) if found else self.reply(404, {"error": "There's nobody by that name."})
            if path == "/api/contacts":
                accounts = collector.accounts() if collector else {}
                with lock:
                    if data["op"] == "save":
                        Contacts(diary).save(data["key"], data["name"], data["person"], data["accounts"])
                    elif data["op"] == "remove":
                        Contacts(diary).remove(data["key"])
                    else:
                        raise ValueError("Unknown change.")
                    page = contacts_page(diary, accounts)
                if collector:
                    threading.Thread(target=collector.rename_chats, daemon=True).start()
                return self.reply(200, page)
            moment = local_time(data.get("tz"))
            if path == "/api/ask" and "stop" in data:
                asker.stop(str(data["stop"]))
                return self.reply(200, {})
            if path == "/api/ask":
                with lock:
                    today = date.fromisoformat(diary.now(moment)["day"])
                return self.reply(200, {"id": asker.start(data["question"], data.get("earlier", []), today)})
            with lock:
                if path == "/api/entry":
                    return self.reply(200, diary.save(parse_day(data["day"]), clean_entry(data), moment))
                if path == "/api/annotations":
                    return self.reply(200, diary.annotate(parse_day(data["day"]), data["source"], data["item"],
                                                          data["was"], data["text"]))
                if path == "/api/settings":
                    return self.reply(200, Settings(diary).change(data["change"]))
                if path == "/api/slept":
                    # "at" is when it was tapped, which can be days ago if the phone was offline.
                    at = datetime.strptime(data["at"], "%Y-%m-%d %H:%M") if data.get("at") else moment
                    diary.set_slept(at.replace(tzinfo=moment.tzinfo), bool(data["slept"]))
                    return self.reply(200, diary.now(moment))
                if path == "/api/activities":
                    diary.edit_activities(data["op"], data["group"], data.get("label", ""),
                                          data.get("section", ""), data.get("item"))
                    return self.reply(200, diary.groups())
                if path == "/api/timeline":
                    edit_timeline(timeline, data)
                    return self.reply(200, timeline.read())
            self.reply(404, {"error": "Not found."})

    return Handler


def main():
    diary = Diary.from_env(os.environ)
    collector = Collector(diary, os.environ)
    password = os.environ.get("ABOLETH_PASSWORD", "")
    claude = Helper(Path(os.environ.get("ABOLETH_LINK") or Path(__file__).parent / "link") / "claude.sock")
    reminder = Reminder(diary, collector.zone_name)
    port = int(os.environ.get("ABOLETH_PORT") or 8721)
    server = ThreadingHTTPServer(("0.0.0.0", port), make_handler(diary, password, collector, claude, reminder))
    print(f"aboleth is on http://localhost:{port}, writing to {diary.root.resolve()}", flush=True)
    if not password:
        print("No ABOLETH_PASSWORD set: anyone who can reach this port can read the diary.", flush=True)
    if not diary.location:
        print("No ABOLETH_LAT/ABOLETH_LON set: treating 06:00 as dawn.", flush=True)
    collector.start()
    reminder.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
