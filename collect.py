#!/usr/bin/env python3
"""Fills in each day's data: music, films, games, code, files, places, Discord, spending, weather, sleep, calendar and reminders.

Every source is optional and gets its own markdown file in the day's folder, never entry.md.
Run this file by itself to check which sources are working. Python standard library only.
"""

import base64
import bisect
import hashlib
import http.client
import json
import math
import os
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ElementTree
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from functools import partial
from pathlib import Path
from zoneinfo import ZoneInfo

import standins
from chats import Chats, readable
from contacts import Contacts
from discord_history import LOST, Closed, Discord
from discord_history import Refused as DiscordRefused
from discord_history import Stopped as DiscordStopped
from discord_history import Token as DiscordToken
from discord_history import Trouble as DiscordTrouble
from instagram import Instagram
from monzo import Monzo, Trouble
from store import Diary, dump_scalar, load_scalar, split_document
from whatsapp import PERSON, UNKNOWN, WhatsApp, mentions, person, title
from whatsapp import kind as chat_kind

EVERY = 600  # seconds between checks
LOOK = 5  # seconds between looks for a request to collect now
STALE = 3600  # seconds after which nobody is waiting for one any more
ASKED, ANSWERED = "collect-now.json", "collected-now.json"  # the request and its answer, in .aboleth
REDO_DAYS = 3  # days looked at again each time, because sleep and plans can arrive late
MIN_KEY = 20
TALK = 200  # messages of a conversation to show at once
PREVIEW = 20  # messages to show at a time when finding out who someone is
HOUR = 3600
SLOT = 600  # seconds covered by each point of the heart rate graph
FILES = ("sleep", "health", "heart", "music", "watching", "games", "github", "files", "places", "calendar",
         "reminders", "discord", "whatsapp", "instagram", "spending", "weather")
ARCHIVE_AFTER = 10  # days until Open-Meteo's archive is sure to have a day. Its forecasts cover the time before
OLD_WEATHER_DAYS = 366  # how much of the old weather to look up on each check
MONTHS_AT_ONCE = 12  # how much of the location history to look through on each check
FILE_PAGES = 50  # how much of Nextcloud's file history to read on each check, 200 changes to a page
FILE_LINES = 20  # past this many in a day, files are counted by folder instead
UNNAMED = "Unnamed place"
NOT_SPENDING = ["savings"]  # Monzo categories that are left out. Changing this corrects the days already saved
RECENT_EVENTS = 31 * 86400  # how far back a changed calendar is looked at straight away
SAME_TASK = 600  # seconds between two apps noting that the same thing was finished
QUIET = 2 * 86400  # how long the phone can send nothing before the Settings page mentions it
LOCKED_OUT = 6 * 3600  # how long to leave Nextcloud alone after it refuses the password

WEATHER = {
    0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "freezing fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle",
    57: "heavy freezing drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
    66: "freezing rain", 67: "heavy freezing rain", 71: "light snow", 73: "snow", 75: "heavy snow",
    77: "snow grains", 80: "light showers", 81: "showers", 82: "heavy showers",
    85: "snow showers", 86: "heavy snow showers", 95: "thunderstorm",
    96: "thunderstorm with hail", 97: "heavy thunderstorm", 99: "thunderstorm with heavy hail",
}


class NotReady(Exception):
    """A source can't be read right now, with the reason in words."""


class Refused(NotReady):
    """The password is wrong, so trying again soon won't help."""


# ---------- small helpers ----------

def clean(text):
    return " ".join(str(text).split())


def length(seconds):
    minutes = round(seconds / 60)
    return f"{minutes // 60}h {minutes % 60:02}m" if minutes >= 60 else f"{minutes}m"


def document(fields, lines):
    # Dates and lengths of time are safe to leave without quotes.
    plain = re.compile(r"\d{4}-\d\d-\d\d|(\d+h )?\d+m")
    head = [f"{key}: {value if plain.fullmatch(str(value)) or not isinstance(value, str) else dump_scalar(value)}"
            for key, value in fields.items() if value not in (None, "")]
    return "\n".join(["---", *head, "---", "", *lines]).rstrip("\n") + "\n"


def read_time(text):
    """Seconds since 1970 from the date formats that phones send."""
    text = clean(text)
    for shape in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S %z", "%Y-%m-%dT%H:%M:%S.%f%z",
                  "%Y-%m-%d %I:%M:%S %p %z", "%Y-%m-%dT%H:%M%z"):
        try:
            moment = datetime.strptime(text, shape)
        except ValueError:
            continue
        if 2000 <= moment.year <= 2200:
            return moment.timestamp()
    raise ValueError(f"Can't read the time {text[:40]!r}. Use ISO 8601 with the time included.")


def fetch_json(url, params, headers=(), hints=()):
    request = urllib.request.Request(f"{url}?{urllib.parse.urlencode(params)}",
                                     headers={"User-Agent": "aboleth", **dict(headers)})
    try:
        with urllib.request.urlopen(request, timeout=20) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as error:  # never show the address: it can hold a key
        hint = {401: ": check the key, it may have run out", 403: ": check the key and what it's allowed to do", 429: ": too busy, will try again",
                **dict(hints)}
        raise NotReady(f"it answered with error {error.code}{hint.get(error.code, '')}") from None
    except (OSError, http.client.HTTPException) as error:
        raise NotReady(f"couldn't reach it ({type(error).__name__})") from None
    except ValueError:
        raise NotReady("what answered wasn't it; check the address") from None


# ---------- databases that belong to other apps ----------

def open_readonly(folder, name):
    path = Path(folder) / name
    try:
        if not path.is_file():
            raise NotReady(f"no {name} in the folder it was given")
        with open(path, "rb"):
            pass
    except PermissionError:
        raise NotReady(f"not allowed to read {name}; the container's user needs permission") from None
    # SQLite can't open a write-ahead database read-only when its side files are gone, which is
    # normal after a clean shutdown. Nothing is writing then, so it's safe to skip them.
    wal = path.with_name(name + "-wal")
    for mode in ("mode=ro", "mode=ro&immutable=1")[:1 if wal.exists() else 2]:
        db = sqlite3.connect(f"file:{urllib.parse.quote(str(path))}?{mode}", uri=True, timeout=10)
        try:
            db.execute("SELECT count(*) FROM sqlite_master").fetchone()
            return db
        except sqlite3.Error as error:
            db.close()
            problem = error
    raise NotReady(f"couldn't open {name} ({problem})")


def pick_user(users, used, wanted, setting):
    """The id to collect for. `users` is {id: name}, and `used` is the ids that have any history."""
    if wanted:
        found = [i for i, name in users.items() if name.lower() == wanted.lower()]
        if found:
            return found[0]
        raise NotReady(f"nobody is called {wanted}; {setting} can be: {', '.join(users.values())}")
    if len(used) > 1:
        names = ", ".join(users.get(i, i) for i in used)
        raise NotReady(f"more than one person uses it, so set {setting} to one of: {names}")
    return next(iter(used), None)


def navidrome(folder, wanted, since):
    """[(time, title, artist)] for everything played since a time."""
    with closing(open_readonly(folder, "navidrome.db")) as db:
        try:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'scrobbles'").fetchone():
                raise NotReady("this Navidrome doesn't keep a history yet; it needs 0.59 or newer")
            user = pick_user(dict(db.execute("SELECT id, user_name FROM user")),
                             [r[0] for r in db.execute("SELECT DISTINCT user_id FROM scrobbles")],
                             wanted, "NAVIDROME_USER")
            return db.execute(
                "SELECT s.submission_time, m.title, m.artist FROM scrobbles s "
                "JOIN media_file m ON m.id = s.media_file_id "
                "WHERE s.user_id = ? AND s.submission_time >= ? ORDER BY 1", (user, since)).fetchall()
        except sqlite3.Error as error:
            raise NotReady(f"couldn't read its history ({error})") from None


def jellyfin(folder, wanted, since, zone):
    """[(time, name, seconds watched)] for films and episodes started since a time."""
    def plain(user_id):
        return str(user_id).replace("-", "").lower()

    with closing(open_readonly(folder, "playback_reporting.db")) as db:
        try:
            used = {plain(r[0]) for r in db.execute("SELECT DISTINCT UserId FROM PlaybackActivity")}
            users = {}
            if wanted or len(used) > 1:
                with closing(open_readonly(folder, "jellyfin.db")) as people:
                    users = {plain(i): n for i, n in people.execute("SELECT Id, Username FROM Users")}
            user = pick_user(users, sorted(used), wanted, "JELLYFIN_USER")
            rows = db.execute("SELECT DateCreated, UserId, ItemName, PlayDuration FROM PlaybackActivity "
                              "WHERE ItemType <> 'Audio' ORDER BY DateCreated").fetchall()
        except sqlite3.Error as error:
            raise NotReady(f"couldn't read its history ({error})") from None
    found = []
    for created, owner, name, seconds in rows:
        # Times are in Jellyfin's own timezone, unless they end in Z.
        moment = datetime.strptime(created[:19], "%Y-%m-%d %H:%M:%S")
        moment = moment.replace(tzinfo=timezone.utc if created.endswith("Z") else zone).timestamp()
        if plain(owner) == user and moment >= since and (seconds or 0) >= 60:
            found.append((moment, name, seconds))
    return found


# ---------- things fetched from the internet ----------

def steam_games(key, steam_id):
    """{app id: game} for everything played in the last two weeks."""
    reply = fetch_json("https://api.steampowered.com/IPlayerService/GetRecentlyPlayedGames/v1/",
                       {"key": key, "steamid": steam_id, "format": "json"})
    reply = reply.get("response", {})
    if "total_count" not in reply:
        raise NotReady("Steam sent nothing back; check STEAM_ID, and that the key is from the same account")
    return {str(g["appid"]): g for g in reply.get("games", [])}


def github(token, path, **params):
    """Up to 100 things from GitHub's API."""
    return fetch_json(f"https://api.github.com{urllib.parse.quote(path)}", {"per_page": 100, **params},
                      {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})


def github_repos(token):
    """Every repository the key can see, the most recently pushed first."""
    page = 1
    while batch := github(token, "/user/repos", sort="pushed", page=page):
        yield from batch
        if len(batch) < 100:
            return
        page += 1


def github_commits(token, user, repo, heads, seen):
    """[(sha, time, title, whether it counts)] for new commits on the branches that have moved.

    Merges and other people's commits don't count, but are listed so they aren't looked at again.
    """
    login = user["login"]
    # GitHub can filter by author, but that misses some of the person's email addresses. So take
    # everything and check here, except in forks, where nearly all of it is someone else's.
    filters = [{}]
    if repo["fork"]:
        filters = [{"author": login}, {"author": f"{user['id']}+{login}@users.noreply.github.com"}]
    found = {}
    for head, only in ((head, only) for head in heads for only in filters):
        page = 1
        while True:
            batch = github(token, f"/repos/{repo['full_name']}/commits", sha=head, page=page, **only)
            new = [c for c in batch if c["sha"] not in seen and c["sha"] not in found]
            for c in new:
                mine = (c["author"] or {}).get("login") == login
                found[c["sha"]] = (c["sha"], read_time(c["commit"]["author"]["date"]),
                                   clean(c["commit"]["message"].strip().split("\n")[0]),
                                   mine and len(c["parents"]) < 2)
            if len(batch) < 100 or not new:
                break
            page += 1
    return list(found.values())


def dawarich(url, key, path, **params):
    host = urllib.parse.urlsplit(url).hostname or ""
    headers = {"Authorization": f"Bearer {key}"}
    # Dawarich only answers to the names in its APPLICATION_HOSTS. The one it has inside Docker isn't
    # there, but localhost is.
    if "." not in host or host.endswith(".internal"):
        headers["Host"] = "localhost"
    return fetch_json(url.rstrip("/") + path, params, headers, {
        401: ": check DAWARICH_KEY",
        403: ": its APPLICATION_HOSTS has to include localhost, or the address in DAWARICH_URL",
        404: ": check DAWARICH_URL, or Dawarich may need updating"})


NAMELESS = ("Unknown Location", "Suggested place")  # what Dawarich calls a place it has no name for
TRACKS_AT_ONCE = 200


def dawarich_places(url, key, start, end):
    """[(kind, id, start, end, data)] for the visits and journeys between two times, at most 31 days apart.

    Where they were is left out: only names, times and distances are ever kept.
    """
    def utc(moment):
        return f"{datetime.fromtimestamp(moment, timezone.utc):%Y-%m-%dT%H:%M:%SZ}"

    reply = dawarich(url, key, "/api/v1/timeline", start_at=utc(start), end_at=utc(end), distance_unit="km")
    found, odd = {}, 0
    try:
        entries = [entry for day in reply["days"] for entry in day["entries"]]
    except (KeyError, TypeError):
        raise NotReady("its answer has changed shape, so aboleth needs updating") from None
    for entry in entries:  # anything that lasts past midnight is listed under both days
        try:
            kind = entry["type"]
            if kind not in ("visit", "journey"):
                continue
            began, ended = read_time(entry["started_at"]), read_time(entry["ended_at"])
            if kind == "visit":
                if entry.get("status") == "declined":
                    continue
                place = clean(entry.get("name") or (entry.get("place") or {}).get("name") or "")
                data = {"name": "" if place in NAMELESS else place}
                name = entry.get("visit_id")
            else:
                mode = clean(entry.get("dominant_mode") or "unknown")
                if mode == "stationary":
                    continue
                data = {"km": float(entry["distance"]) * (1.609344 if entry.get("distance_unit") == "mi" else 1),
                        "mode": mode}
                name = entry.get("track_id")
            found[kind, str(name or f"{began:.0f}")] = (began, ended, data)
        except (KeyError, ValueError, TypeError, AttributeError):
            odd += 1
    if odd and not found:
        raise NotReady("its answer has changed shape, so aboleth needs updating")
    return [(*which, *rest) for which, rest in found.items()]


def simplify(points, tolerance):
    """Drop the points of a line that are within `tolerance` metres of the line without them."""
    if len(points) < 3:
        return points
    # Flat enough over the length of a journey, with a degree of longitude as wide as it is there.
    wide = 111320 * math.cos(math.radians(points[0][0]))
    flat = [(lon * wide, lat * 111320) for lat, lon in points]
    keep, todo = {0, len(points) - 1}, [(0, len(points) - 1)]
    while todo:
        first, last = todo.pop()
        (x, y), (x2, y2) = flat[first], flat[last]
        dx, dy = x2 - x, y2 - y
        size = dx * dx + dy * dy
        worst, at = tolerance * tolerance, None
        for i in range(first + 1, last):
            px, py = flat[i][0] - x, flat[i][1] - y
            t = max(0, min(1, (px * dx + py * dy) / size)) if size else 0
            gap = (px - t * dx) ** 2 + (py - t * dy) ** 2
            if gap > worst:
                worst, at = gap, i
        if at:
            keep.add(at)
            todo += [(first, at), (at, last)]
    return [points[i] for i in sorted(keep)]


def dawarich_map(url, key, start, end):
    """Where the journeys and visits between two times were, for drawing. This must never be saved.

    Returns [(start, mode, [(lat, lon)])] and [(start, end, name, lat, lon)]."""
    def utc(moment):
        return f"{datetime.fromtimestamp(moment, timezone.utc):%Y-%m-%dT%H:%M:%SZ}"

    lines, stops = {}, {}
    try:
        page = 1
        while True:
            batch = dawarich(url, key, "/api/v1/tracks", start_at=utc(start), end_at=utc(end),
                             per_page=TRACKS_AT_ONCE, page=page)["features"]
            for track in batch:
                facts, shape = track["properties"], track["geometry"]
                began = read_time(facts["start_at"])
                if not shape or not start <= began < end or facts.get("dominant_mode") == "stationary":
                    continue
                # A privacy zone in the middle of a journey leaves it in several parts.
                parts = shape["coordinates"] if shape["type"] == "MultiLineString" else [shape["coordinates"]]
                lines[facts["id"]] = [
                    (began, facts.get("dominant_mode") or "unknown", simplify([(p[1], p[0]) for p in part], 10))
                    for part in parts if len(part) > 1]
            if len(batch) < TRACKS_AT_ONCE:
                break
            page += 1
        # It answers for 31 days at most.
        for since in range(int(start), int(end), 28 * 86400):
            until = min(end, since + 28 * 86400)
            reply = dawarich(url, key, "/api/v1/timeline", start_at=utc(since), end_at=utc(until), distance_unit="km")
            for entry in (entry for day in reply["days"] for entry in day["entries"]):
                if entry["type"] != "visit" or entry.get("status") == "declined":
                    continue
                began, ended = read_time(entry["started_at"]), read_time(entry["ended_at"])
                spot = entry.get("place") or entry.get("area") or entry.get("center") or {}
                lat, lon = spot.get("lat"), spot.get("lng")
                if lat is None or lon is None or ended <= start or began >= end:
                    continue
                name = clean(entry.get("name") or spot.get("name") or "")
                stops[entry["visit_id"]] = (max(began, start), min(ended, end),
                                            "" if name in NAMELESS else name, float(lat), float(lon))
    except (KeyError, ValueError, TypeError, AttributeError, IndexError):
        raise NotReady("its answer has changed shape, so aboleth needs updating") from None
    return [line for parts in lines.values() for line in parts], list(stops.values())


def dawarich_months(url, key):
    """Every month with location history, newest first, as "2026-07"."""
    names = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
    try:
        return sorted((f"{int(year['year'])}-{names.index(month[:3].lower()) + 1:02}"
                       for year in dawarich(url, key, "/api/v1/points/tracked_months")
                       for month in year["months"]), reverse=True)
    except (KeyError, ValueError, TypeError, AttributeError):
        raise NotReady("its list of months has changed shape, so aboleth needs updating") from None


def archived():
    """The last day that Open-Meteo's archive is sure to have."""
    return datetime.fromtimestamp(time.time(), timezone.utc).date() - timedelta(days=ARCHIVE_AFTER)


def weather_days(location, zone_name, first, last):
    """{day: weather} for the days from `first` to `last`."""
    names = ("weather_code", "temperature_2m_max", "temperature_2m_min", "precipitation_sum",
             "sunrise", "sunset")
    url = "https://archive-api.open-meteo.com/v1/archive" if last <= archived() else \
        "https://api.open-meteo.com/v1/forecast"
    latitude, longitude = rough(*location)  # enough for weather, without giving out where they were
    reply = fetch_json(url, {
        "latitude": latitude, "longitude": longitude, "daily": ",".join(names), "timezone": zone_name,
        "start_date": first.isoformat(), "end_date": last.isoformat()})
    daily = reply.get("daily", {})
    return {day: {name: daily[name][i] for name in names} for i, day in enumerate(daily.get("time", []))}


def rough(lat, lon):
    """Which town, more or less: one decimal is about ten kilometres."""
    return round(lat, 1), round(lon, 1)


def rough_places(lines, stops, zone):
    """{day: rough place} from what dawarich_map found: where most of the waking day was spent."""
    scores = {}

    def score(day, place, points):
        places = scores.setdefault(day, {})
        places[place] = places.get(place, 0) + points

    for began, ended, _, lat, lon in stops:
        day = datetime.fromtimestamp(began, zone).date()
        while (start := datetime(day.year, day.month, day.day, tzinfo=zone).timestamp()) < ended:
            whole = min(ended, start + 24 * HOUR) - max(began, start)
            awake = min(ended, start + 22 * HOUR) - max(began, start + 8 * HOUR)
            score(day, rough(lat, lon), max(0, whole) + 10 * max(0, awake))
            day += timedelta(days=1)
    for began, _, points in lines:  # hardly counts, so it only decides a day without any stops
        score(datetime.fromtimestamp(began, zone).date(), rough(*points[-1]), 1)
    return {day: max(places, key=places.get) for day, places in scores.items()}


def weather_requests(places):
    """[(place, first day, last day)] that cover {day: place} without asking for each day separately."""
    spans, archive = {}, archived()
    for day, place in sorted(places.items()):
        mine = spans.setdefault(place, [])
        # A few days too many beats another request, but newer days come from somewhere else.
        if mine and (day - mine[-1][1]).days <= 31 and not mine[-1][1] <= archive < day:
            mine[-1][1] = day
        else:
            mine.append([day, day])
    return [(place, first, last) for place, mine in spans.items() for first, last in mine]


def vikunja_tasks(url, key, since):
    """[(id, when it was last finished or None, whether it repeats, title)] for tasks changed since a time."""
    url = url if "://" in url else f"https://{url}"
    # People paste the address of whatever page they had open.
    url = re.split(r"/(?:api|projects|tasks|labels|teams|filters|login|user)(?=[/?#]|$)", url)[0].rstrip("/")
    found, page, pages = {}, 1, 1
    while page <= pages:
        reply = fetch_json(f"{url}/api/v2/tasks", {
            "filter": f"updated >= {datetime.fromtimestamp(since, timezone.utc):%Y-%m-%dT%H:%M:%SZ}",
            "sort_by": "id", "page": page}, {"Authorization": f"Bearer {key}"}, {
            401: ": check VIKUNJA_KEY; it may have run out, or not be allowed to read all tasks",
            404: ": check VIKUNJA_URL, and that Vikunja is 2.4 or newer"})
        try:
            pages = reply["total_pages"]
            for task in reply["items"] or []:
                # A repeating task is open again as soon as it's finished, but keeps the time. The year 1 is never.
                done = task["done_at"] or ""
                found[task["id"]] = (task["id"], None if done.startswith("0001") or not done else read_time(done),
                                     bool(task["repeat_after"] or task["repeat_mode"]),
                                     clean(task["title"]) or "Untitled task")
        except (KeyError, ValueError, TypeError):
            raise NotReady("its answer has changed shape, so aboleth needs updating") from None
        page += 1
    return list(found.values())


# ---------- Nextcloud calendars ----------

XML = {"d": "DAV:", "c": "urn:ietf:params:xml:ns:caldav", "cs": "http://calendarserver.org/ns/"}


class Nextcloud:
    """Reads calendars over CalDAV, and the list of file changes. Nothing here can change anything."""

    def __init__(self, url, user, password, zone):
        url = url if "://" in url else f"https://{url}"
        # People paste the address of whatever page they had open.
        self.url = re.split(r"/(?:index\.php|remote\.php|apps|login|settings)(?=[/?#]|$)", url)[0].rstrip("/")
        self.key = base64.b64encode(f"{user}:{password}".encode()).decode()
        self.zone = zone

    def ask(self, method, path, depth, tag, body):
        """The parsed XML reply. `path` is relative to the address, or starts with / if Nextcloud gave it."""
        attributes = " ".join(f'xmlns:{short}="{name}"' for short, name in XML.items())
        # Only ever the host in NEXTCLOUD_URL, since the password goes with it.
        address = self.url + path if path == "/remote.php/dav/" else \
            "{0.scheme}://{0.netloc}".format(urllib.parse.urlsplit(self.url)) + path
        text, _ = self._send(method, address, {
            "Depth": str(depth), "Content-Type": "application/xml; charset=utf-8",
            # Without this, calendars it subscribes to are listed but come back empty.
            "X-NC-CalDAV-Webcal-Caching": "On"}, f"<{tag} {attributes}>{body}</{tag}>".encode())
        try:
            # Control characters that calendars can hold but XML can't.
            return ElementTree.fromstring(re.sub(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", b"", text))
        except ElementTree.ParseError:
            raise NotReady("that address isn't Nextcloud's; check NEXTCLOUD_URL") from None

    def _send(self, method, address, headers, body=None, hints=()):
        """The reply and its headers. The reply is empty if Nextcloud says there's nothing new."""
        try:
            request = urllib.request.Request(address, body, {
                "User-Agent": "aboleth", "Authorization": f"Basic {self.key}", **headers}, method=method)
            with urllib.request.urlopen(request, timeout=60) as reply:
                return reply.read(), reply.headers
        except urllib.error.HTTPError as error:
            if error.code == 304:
                return b"", error.headers
            moved = ": it sends people to another address, so put that one in NEXTCLOUD_URL"
            hint = {301: moved, 302: moved, 307: moved, 308: moved,
                    400: ": its trusted_domains has to include the address in NEXTCLOUD_URL",
                    401: ": check NEXTCLOUD_USER, and that NEXTCLOUD_PASSWORD is an app password",
                    403: ": something in front of it may be blocking aboleth",
                    404: ": check NEXTCLOUD_URL", 405: ": check NEXTCLOUD_URL",
                    429: ": too many tries, will try again", 503: ": it may be in maintenance mode", **dict(hints)}
            kind = Refused if error.code == 401 else NotReady
            raise kind(f"it answered with error {error.code}{hint.get(error.code, '')}") from None
        except (OSError, ValueError, http.client.HTTPException) as error:
            raise NotReady(f"couldn't reach it ({type(error).__name__})") from None

    def calendars(self):
        """{path: {name, version, events, tasks}} for every calendar, and the person's own addresses.

        The version changes whenever anything in the calendar does.
        """
        def look(path, depth, *names):
            wanted = "".join(f"<{name}/>" for name in names)
            return self.ask("PROPFIND", path, depth, "d:propfind", f"<d:prop>{wanted}</d:prop>")

        me = look("/remote.php/dav/", 0, "d:current-user-principal").findtext(
            ".//d:current-user-principal/d:href", "", XML)
        if not me:
            raise NotReady("it didn't say whose calendars these are; check NEXTCLOUD_USER")
        home = look(me, 0, "c:calendar-home-set", "c:calendar-user-address-set")
        path = home.findtext(".//c:calendar-home-set/d:href", "", XML)
        if not path:
            raise NotReady("it didn't say where the calendars are")
        mine = {(e.text or "").strip().lower() for e in home.iterfind(".//c:calendar-user-address-set/d:href", XML)}
        reply = look(path, 1, "d:resourcetype", "d:displayname", "cs:getctag", "c:supported-calendar-component-set")
        found = {}
        for item in reply.iterfind("d:response", XML):
            href = item.findtext("d:href", "", XML)
            if item.find(".//d:resourcetype/c:calendar", XML) is None:
                continue  # the inbox, the bin and so on
            kinds = {c.get("name") for c in item.iterfind(".//c:supported-calendar-component-set/c:comp", XML)}
            name = clean(item.findtext(".//d:displayname", "", XML))
            found[href] = {"name": name or href.rstrip("/").rpartition("/")[2],
                           "version": item.findtext(".//cs:getctag", "", XML),
                           "events": not kinds or "VEVENT" in kinds, "tasks": "VTODO" in kinds}
        return found, mine

    def _query(self, path, data, kind):
        reply = self.ask("REPORT", path, 1, "c:calendar-query", f"<d:prop>{data}</d:prop><c:filter>"
                         f'<c:comp-filter name="VCALENDAR">{kind}</c:comp-filter></c:filter>')
        for text in reply.iterfind(".//c:calendar-data", XML):
            yield from ical_items(text.text or "")

    def events(self, path, start, end, mine=()):
        """[(key, start, end, data)] for what happens between two times, each repeat on its own.

        Nextcloud works out repeats, changed and cancelled dates and timezones itself, with `expand`.
        """
        # All-day events have no timezone, so ask for a little more and trim it here.
        begin, until = (f"{datetime.fromtimestamp(moment, timezone.utc):%Y%m%dT%H%M%SZ}"
                        for moment in (start - 172800, end + 172800))
        span = f'start="{begin}" end="{until}"'
        found = {}
        for kind, item in self._query(path, f"<c:calendar-data><c:expand {span}/></c:calendar-data>",
                                      f'<c:comp-filter name="VEVENT"><c:time-range {span}/></c:comp-filter>'):
            try:
                if kind != "VEVENT" or first(item, "STATUS").upper() == "CANCELLED" or any(
                        params.get("PARTSTAT", "").upper() == "DECLINED" and who.strip().lower() in mine
                        for params, who in item.get("ATTENDEE", ())):
                    continue
                began, all_day = ical_time(*item["DTSTART"][0], self.zone)
                if "DTEND" in item:
                    ended = ical_time(*item["DTEND"][0], self.zone)[0]
                elif "DURATION" in item:
                    ended = began + ical_length(first(item, "DURATION"))
                else:
                    ended = began + timedelta(days=1 if all_day else 0)
                began, ended = began.timestamp(), max(began, ended).timestamp()
            except (KeyError, ValueError, OverflowError):
                continue  # one odd event mustn't hide the rest
            if began < end and max(ended, began + 1) > start:
                key = f"{path} {first(item, 'UID')} {began:.0f}"
                found[key] = (key, began, ended, {"title": clean(ical_text(first(item, "SUMMARY"))) or "Untitled event",
                                                  "all_day": all_day})
        return list(found.values())

    def _activity(self, since, limit, sort="asc"):
        """Things this person did, and the number of the last one. Both are empty when there's nothing."""
        query = urllib.parse.urlencode({"since": since, "limit": limit, "sort": sort})
        text, headers = self._send(
            "GET", f"{self.url}/ocs/v2.php/apps/activity/api/v2/activity/self?{query}",
            {"OCS-APIRequest": "true", "Accept": "application/json"},
            hints={404: ": the Activity app has to be turned on in Nextcloud"})
        try:
            rows = json.loads(text)["ocs"]["data"] if text else []
            return rows, int(headers.get("X-Activity-Last-Given") or 0) if rows else 0
        except (ValueError, KeyError, TypeError):
            raise NotReady("its answer has changed shape, so aboleth needs updating") from None

    def newest_change(self):
        """The number of the last thing that happened. They only go up."""
        return self._activity(0, 1, "desc")[1]

    def changes(self, since):
        """[(key, time, data)] for up to 200 file changes after a number, and the number to go on from.

        Only names and times are asked for, never what's in a file. Nextcloud joins up to five changes
        made within three hours into one, with the time of the last.
        """
        actions = {"file_created": "added", "file_changed": "changed", "file_deleted": "deleted",
                   "file_restored": "restored"}
        rows, last = self._activity(since, 200)
        found = []
        for row in rows:
            try:
                action = actions.get(row["type"])
                if not action:
                    continue
                moment = read_time(row["datetime"])
                # Files that moved say where from, by the number of the file.
                rich = row["subject_rich"][1] if row.get("subject_rich") else {}
                old = {str(f["id"]): f["path"].strip("/") for name, f in (rich or {}).items() if name.startswith("oldfile")}
                for number, path in (row["objects"] or {}).items():
                    path = clean(path.strip("/"))
                    if not path or any(part.startswith(".") for part in path.split("/")):
                        continue  # hidden files, such as an app's settings
                    found.append((f"{row['activity_id']} {path}", moment, {
                        "id": row["activity_id"], "action": "moved" if old else action, "path": path,
                        "was": clean(old.get(number, ""))}))
            except (KeyError, ValueError, TypeError, AttributeError):
                continue  # one odd change mustn't hide the rest
        return found, last

    def tasks(self, path):
        """[(id, when it was finished or None, whether it repeats, title)] for every task in a list."""
        found = []
        for kind, item in self._query(path, "<c:calendar-data/>", '<c:comp-filter name="VTODO"/>'):
            if kind != "VTODO":
                continue
            done = None
            try:
                if "COMPLETED" in item and first(item, "STATUS").upper() in ("", "COMPLETED"):
                    done = ical_time(*item["COMPLETED"][0], self.zone)[0].timestamp()
            except (ValueError, OverflowError):
                pass
            found.append((first(item, "UID"), done, "RRULE" in item,
                          clean(ical_text(first(item, "SUMMARY"))) or "Untitled task"))
        return found


def file_changes(rows):
    """What became of each file in a day: [(when, what happened, path, path before)].

    `rows` is [(time, data)] in the order it happened. Only how things ended up counts, so a file
    that was added and then edited was added, and one that was added and then deleted isn't there.
    """
    files = {}
    for moment, data in rows:
        path, was, action = data["path"], data["was"], data["action"]
        before = files.get(path)
        if action == "deleted":
            for name in [n for n in files if n.startswith(path + "/")]:
                del files[name]
            if before and before[1] == "added":
                del files[path]
            else:
                files[path] = moment, "deleted", ""
        elif action == "moved" and was:
            for name in [n for n in files if n.startswith(was + "/")]:
                files[path + name[len(was):]] = files.pop(name)
            old = files.pop(was, None)
            if old and old[1] == "added":
                files[path] = old
            else:
                files[path] = moment, "moved", old[2] if old and old[1] == "moved" else was
        elif action == "added":
            # Some programs save by deleting a file and making it again.
            files[path] = moment, "changed" if before and before[1] == "deleted" else "added", ""
        elif action == "restored" and before and before[1] == "deleted":
            del files[path]
        elif not before or before[1] == "deleted":
            files[path] = moment, action, ""
    # A new folder doesn't need saying when there's something in it.
    parents = {"/".join(parts[:n]) for parts in (path.split("/") for path in files) for n in range(1, len(parts))}
    return [(moment, action, path, was) for path, (moment, action, was) in files.items()
            if not (action == "added" and path in parents)]


def file_groups(changes):
    """[(first time, last time, words)] for a day's files, counted by folder where there are many."""
    groups = {}
    for change in changes:
        groups.setdefault((change[1], change[2].rpartition("/")[0]), []).append(change)
    counted = {key for key, found in groups.items() if len(found) > 3}

    def size():
        return sum(1 if key in counted else len(found) for key, found in groups.items())

    while size() > FILE_LINES and any(folder for _, folder in groups):  # join the deepest folders to the ones they're in
        deepest = max(folder.count("/") + 1 for _, folder in groups if folder)
        for action, folder in [key for key in groups if key[1] and key[1].count("/") + 1 == deepest]:
            up = action, folder.rpartition("/")[0]
            groups[up] = groups.get(up, []) + groups.pop((action, folder))
            counted.discard((action, folder))
            if len(groups[up]) > 1:
                counted.add(up)
    lines = []
    for (action, folder), found in groups.items():
        if (action, folder) in counted:
            times = [moment for moment, *_ in found]
            lines.append((min(times), max(times), f"{action} {len(found)} files" + (f" in {folder}" if folder else "")))
            continue
        for moment, _, path, was in found:
            words = f"{action} {path}"
            if was:
                old, new = was.rpartition("/"), path.rpartition("/")
                words = f"renamed {was} to {new[2]}" if old[0] == new[0] else \
                    f"moved {was} to {new[0] or 'the top folder'}" + (f" as {new[2]}" if old[2] != new[2] else "")
            lines.append((moment, moment, words))
    return sorted(lines)


def ical_items(text):
    """(kind, {property: [(parameters, value)]}) for each event and task in a calendar file."""
    inside, item = [], {}
    for line in re.sub(r"\r?\n[ \t]", "", text).split("\n"):
        parts = re.match(r'([\w-]+)((?:"[^"]*"|[^":])*):(.*)', line.rstrip("\r"), re.DOTALL)
        if not parts:
            continue
        name, params, value = parts[1].upper(), parts[2], parts[3]
        if name == "BEGIN":
            inside.append(value.upper())
            if value.upper() in ("VEVENT", "VTODO"):
                item = {}
        elif name == "END":
            if inside and inside.pop() in ("VEVENT", "VTODO"):
                yield value.upper(), item
        elif inside and inside[-1] in ("VEVENT", "VTODO"):  # and not in an alarm inside one
            item.setdefault(name, []).append((
                {k.upper(): v.strip('"') for k, v in re.findall(r';([\w-]+)=("[^"]*"|[^;]*)', params)}, value))


def first(item, name):
    return item[name][0][1] if name in item else ""


def ical_text(text):
    return re.sub(r"\\(.)", lambda m: " " if m[1] in "nN" else m[1], text, flags=re.DOTALL)


def ical_time(params, value, zone):
    """The time, and whether it's only a date."""
    if re.fullmatch(r"\d{8}", value):
        return datetime.strptime(value, "%Y%m%d").replace(tzinfo=zone), True
    moment = datetime.strptime(value.removesuffix("Z"), "%Y%m%dT%H%M%S")
    if value.endswith("Z"):
        return moment.replace(tzinfo=timezone.utc), False
    try:
        return moment.replace(tzinfo=ZoneInfo(params["TZID"])), False
    except (KeyError, ValueError, OSError):
        return moment.replace(tzinfo=zone), False


def ical_length(text):
    parts = re.fullmatch(r"\+?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", text)
    if not parts:
        raise ValueError(f"Can't read the length {text[:40]!r}")
    weeks, days, hours, minutes, seconds = (int(n or 0) for n in parts.groups())
    return timedelta(weeks=weeks, days=days, hours=hours, minutes=minutes, seconds=seconds)


# ---------- what the phone sends ----------

ASLEEP = {"asleep", "core", "deep", "rem", "unspecified"}


# Some phones give Apple's own numbers for the stages instead of words.
STAGES = {"0": "in bed", "1": "asleep", "2": "awake", "3": "core", "4": "deep", "5": "rem"}


def sleep_stage(text):
    stage = clean(text).lower().replace("_", " ")
    stage = STAGES.get(stage, stage)
    stage = stage.replace("asleep (", "").strip(")")
    stage = stage.replace("asleep ", "").replace("inbed", "in bed")
    if stage not in ASLEEP | {"awake", "in bed"}:
        raise ValueError(f"Unknown kind of sleep: {text[:40]!r}")
    return stage


def parse_lines(text):
    """One thing per line, which is the easiest format to make in Apple's Shortcuts:

        sleep | start | end | Core
        steps | start | end | how many | which device counted them
        heart | start | end | resting heart rate
        pulse | start | end | heart rate at that moment
        workout | start | end | kind | distance (can be left out)
        event | start | end | all day (Yes or No) | title
        reminder | when it was finished | title
    """
    found, skipped = [], 0
    for line in text.splitlines():
        kind, _, rest = line.partition("|")
        kind = kind.strip().lower()
        try:
            if kind == "sleep":
                start, end, stage = rest.split("|")[:3]
                found.append(("sleep", read_time(start), read_time(end), {"stage": sleep_stage(stage)}))
            elif kind == "steps":
                start, end, qty, source = rest.split("|", 3)
                found.append(("step_sample", read_time(start), read_time(end),
                              {"qty": read_number(qty), "source": clean(source)}))
            elif kind == "heart":
                start, _, qty = rest.split("|")[:3]
                moment = read_time(start)
                found.append(("resting_heart_rate", moment, moment, {"qty": read_number(qty)}))
            elif kind == "pulse":
                start, _, bpm = rest.split("|")[:3]
                found.append(pulse(read_time(start), read_number(bpm)))
            elif kind == "workout":
                start, end, title, *far = rest.split("|", 3)
                far = clean(far[0]) if far else ""
                units = re.sub(r"[\d.,\s]", "", far)
                found.append(("workout", read_time(start), read_time(end), {
                    "title": clean(title), "distance": read_number(far) if far else None, "units": units}))
            elif kind == "event":
                start, end, all_day, title = rest.split("|", 3)
                found.append(("event", read_time(start), read_time(end), {
                    "title": clean(title), "all_day": clean(all_day).lower() in ("yes", "true", "1")}))
            elif kind == "reminder":
                done, title = rest.split("|", 1)
                found.append(("reminder", read_time(done), read_time(done), {"title": clean(title)}))
            elif line.strip():
                skipped += 1
        except ValueError:
            skipped += 1
    return found, skipped


def read_number(text):
    """The number in something like "1,234 steps"."""
    match = re.search(r"\d+(\.\d+)?", text.replace(",", ""))
    if not match:
        raise ValueError(f"No number in {text[:40]!r}")
    return float(match[0])


def pulse(moment, bpm):
    if not 20 <= bpm <= 300:
        raise ValueError(f"{bpm} isn't a heart rate")
    return "pulse", moment, moment, {"bpm": round(bpm)}


def amount(value):
    return value.get("qty") if isinstance(value, dict) else value


def parse_health_export(data, zone):
    """The JSON that the Health Auto Export and Marrow apps send."""
    def when(text):
        if len(text) == 10:  # a total for a whole date
            return datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=zone).timestamp()
        return read_time(text)

    found, skipped = [], 0
    data = data.get("data")
    if not isinstance(data, dict):
        return [], 0  # such as the message an app sends to test the connection
    for metric in data.get("metrics", []):
        for point in metric.get("data", []):
            try:
                if metric["name"] == "sleep_analysis":
                    if "sleepStart" in point:  # "Summarize Data" is on: one row a night
                        start, end, stage = point["sleepStart"], point["sleepEnd"], "asleep"
                    elif "stage" in point:
                        start, end, stage = point["start"], point["end"], point["stage"]
                    else:
                        start, end, stage = point["startDate"], point["endDate"], point["value"]
                    found.append(("sleep", read_time(start), read_time(end), {"stage": sleep_stage(stage)}))
                elif metric["name"] == "step_count" and "start" in point and "date" not in point:
                    found.append(("step_sample", read_time(point["start"]), read_time(point["end"]),
                                  {"qty": float(point["qty"]), "source": clean(point.get("source") or "")}))
                elif metric["name"] == "heart_rate":
                    moment = point.get("start") or point["date"]
                    if len(moment) > 10:  # not a whole day's average
                        found.append(pulse(read_time(moment), float(point["qty"] if "qty" in point else point["Avg"])))
                elif metric["name"] in ("step_count", "resting_heart_rate"):
                    moment = when(point.get("date") or point["start"])
                    found.append((metric["name"], moment, moment, {"qty": float(point["qty"])}))
            except (KeyError, ValueError, TypeError, AttributeError):
                skipped += 1
    for workout in data.get("workouts", []):
        try:
            distance = workout.get("distance") or {}
            if workout.get("distance_mi"):
                distance = {"qty": workout["distance_mi"] * 1.609344, "units": "km"}
            found.append(("workout", read_time(workout["start"]), read_time(workout["end"]), {
                "title": clean(workout.get("name") or workout["activity"]), "distance": amount(distance),
                "units": distance.get("units", "") if isinstance(distance, dict) else ""}))
        except (KeyError, ValueError, TypeError, AttributeError):
            skipped += 1
    return found, skipped


# ---------- steps ----------

def count_steps(rows):
    """[(start, steps)] without counting a walk twice when two devices recorded it.

    The watch goes first, then whichever counted most. After that, a stretch of steps only counts
    for the part of its time that nothing before it covered, much as the Health app does it.
    """
    sources = {}
    for start, end, data in rows:
        sources.setdefault(data["source"], []).append((start, max(end, start + 1), data["qty"]))
    # Garmin watches go by the name of their app, Connect.
    order = sorted(sources, key=lambda s: (not re.search("watch|connect", s.lower()), -sum(r[2] for r in sources[s])))
    counted, covered = [], []
    for source in order:
        for start, end, qty in sources[source]:
            taken = 0
            for i in range(max(bisect.bisect_right(covered, [start, end]) - 1, 0), len(covered)):
                if covered[i][0] >= end:
                    break
                taken += max(0, min(end, covered[i][1]) - max(start, covered[i][0]))
            counted.append((start, qty * (1 - taken / (end - start))))
        covered = merged([*map(tuple, covered), *((s, e) for s, e, _ in sources[source])])
    return counted


# ---------- heart rate ----------

def in_slots(readings, size):
    """{slot start: (lowest, average, highest)} from [(time, bpm)]."""
    slots = {}
    for moment, bpm in readings:
        slots.setdefault(moment // size * size, []).append(bpm)
    return {slot: (min(found), sum(found) / len(found), max(found)) for slot, found in slots.items()}


def steady_average(readings):
    """An average over time. The watch measures far more often during workouts, so a plain average
    of the readings would come out too high."""
    slots = in_slots(readings, SLOT)
    return sum(average for _, average, _ in slots.values()) / len(slots)


# ---------- sleep ----------

def merged(spans, gap=0):
    """Join spans that overlap, or that are less than `gap` seconds apart."""
    out = []
    for start, end in sorted(spans):
        if out and start <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return out


def sleep_blocks(rows):
    """Stretches of sleep, joined across short wake-ups: [(start, end, seconds asleep, stages)]."""
    spans = [(s, e) for s, e, d in rows if d["stage"] in ASLEEP and e > s]
    # On nights without a watch, the phone only knows about time in bed.
    in_bed = [(s, e) for s, e, d in rows if d["stage"] == "in bed" and e > s]
    asleep = merged(spans, gap=HOUR)
    for start, end in merged(in_bed, gap=HOUR):
        after = bisect.bisect_left(asleep, start - HOUR, key=lambda block: block[1])
        if after == len(asleep) or asleep[after][0] > end + HOUR:
            spans += [(s, e) for s, e in in_bed if start <= s < end]
    # Each block picks out its own part of these by time, which keeps years of history quick.
    kinds = {name: sorted((s, e) for s, e, d in rows if d["stage"] == name) for name in ("deep", "core", "rem")}
    spans.sort()

    def total(found, start, end):
        first, last = (bisect.bisect_left(found, at, key=lambda span: span[0]) for at in (start, end))
        return sum(e - s for s, e in merged(found[first:last]))

    return [(start, end, total(spans, start, end), {name: total(found, start, end) for name, found in kinds.items()})
            for start, end in merged(spans, gap=HOUR)]


# ---------- asking for a round now ----------

def collect_now(diary, since, until=None, patience=1800, notice=60):
    """Has the running aboleth collect what's missing from the day `since` on, and waits for it.

    summarise.py uses this from outside the container, and the diary folder is what they both reach.
    `until` is the time that Discord has to be read up to, if it's wanted. Returns the names of what
    couldn't be collected, or None if there was no answer in time."""
    folder, asked, began = diary.root / ".aboleth", time.time(), time.monotonic()
    diary._write(folder / ASKED, json.dumps({"asked": asked, "since": since.isoformat(), "until": until}) + "\n")
    heard = False
    while time.monotonic() - began < (patience if heard else notice):
        try:
            answer = json.loads((folder / ANSWERED).read_text(encoding="utf-8"))
            if answer["asked"] == asked:
                heard = True
                if answer["done"]:
                    return answer["missing"]
        except (OSError, ValueError, KeyError, TypeError):
            pass  # not there yet
        time.sleep(min(2, notice / 10))
    return None


# ---------- the collector ----------

class Collector:
    def __init__(self, diary, env):
        self.diary, self.contacts = diary, Contacts(diary)
        self.env = {k: v.strip() for k, v in env.items()}
        self.zone_name, self.zone = self._zone("ABOLETH_TZ", "UTC")
        _, self.jellyfin_zone = self._zone("JELLYFIN_TZ", self.zone_name)
        self.sources = Path(self.env.get("ABOLETH_SOURCES") or "/sources")
        self.phone_key = self.env.get("ABOLETH_PHONE_KEY", "")
        if len(self.phone_key) < MIN_KEY:
            self.phone_key = ""
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.request = None  # what collect_now() asked for, until it's answered
        self.heard = None  # when the last of those was asked
        self.said = {}
        self.worked = None  # {source: when it last worked}, read when it's first needed
        keys = self.env.get("ABOLETH_KEYS") or Path(__file__).parent / "keys"
        self.monzo = Monzo(self.env.get("MONZO_CLIENT_ID", ""), self.env.get("MONZO_CLIENT_SECRET", ""),
                           keys,
                           self._save_spending, self.wake.set)
        self.locked_out = 0  # when Nextcloud last refused the password
        self.chats = Chats(self.env.get("ABOLETH_CHATS"))
        self.whatsapp, self.instagram = WhatsApp(self.env.get("ABOLETH_CHATS")), Instagram(self.env.get("ABOLETH_CHATS"))
        self.saved = {"whatsapp": self.whatsapp, "instagram": self.instagram}  # what's read from a file that something else keeps
        self.discord_token = DiscordToken(keys)
        self.linking = threading.Lock()
        self.discord = self._discord_reader()

    def _zone(self, setting, fallback):
        name = self.env.get(setting) or fallback
        try:
            return name, ZoneInfo(name)
        except (KeyError, ValueError, OSError):
            print(f"{setting}: there's no timezone called {name!r}, using {fallback}", flush=True)
            return fallback, ZoneInfo(fallback)

    def _discord_reader(self, token=""):
        """For a token, which is the one from the Settings page if there is one, and otherwise the one in .env."""
        token = token or self.discord_token.read() or self.env.get("DISCORD_TOKEN", "").strip("\"'")
        return Discord(token, self.chats, self._discord_notes, self._save_discord, self.known_chats,
                       self.zone, self.wake.set, self.env.get("DISCORD_FROM", "")) if token else None

    def link_discord(self, token):
        """Use a new token from now on, unless Discord won't have it. Returns why it couldn't be checked, or ""."""
        token, unsure = DiscordToken.tidy(token), ""
        with self.linking:
            reader = self._discord_reader(token)
            if self.discord:
                reader.follow(self.discord)
            try:
                reader.check()
            except DiscordRefused:
                raise ValueError("Not saved, because Discord didn't accept that token.") from None
            except DiscordStopped as error:
                raise ValueError(f"Not saved: {error}.") from None
            except DiscordTrouble as error:
                unsure = str(error)
            try:
                self.discord_token.save(token)
            except OSError:
                raise ValueError("Not saved, because aboleth can't write to its keys folder.") from None
            self._swap_discord(reader)
        return unsure

    def forget_discord(self):
        """Delete the token from the Settings page. If there's one in .env, that counts again."""
        with self.linking:
            self.discord_token.forget()
            self._swap_discord(self._discord_reader())

    def _swap_discord(self, reader):
        old, self.discord = self.discord, reader
        if old:
            old.end()
        self.said.pop("Discord", None)
        if reader:
            reader.start()
        self.wake.set()

    # our own notes: things that can't be asked for again, kept out of the way in .aboleth

    def _open(self):
        folder = self.diary.root / ".aboleth"
        folder.mkdir(exist_ok=True)
        db = sqlite3.connect(folder / "collected.db", timeout=10)
        db.executescript("""
            CREATE TABLE IF NOT EXISTS events (kind TEXT, key TEXT, start REAL, end REAL, data TEXT,
                                               PRIMARY KEY (kind, key));
            CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, hash TEXT);
            CREATE INDEX IF NOT EXISTS events_by_start ON events (kind, start);
            CREATE INDEX IF NOT EXISTS events_by_end ON events (kind, end);
            CREATE TABLE IF NOT EXISTS pulse (time INTEGER PRIMARY KEY, bpm INTEGER);
            CREATE TABLE IF NOT EXISTS notes (name TEXT PRIMARY KEY, value TEXT);
        """)
        return db

    @staticmethod
    def _note(db, name, default=None):
        row = db.execute("SELECT value FROM notes WHERE name = ?", (name,)).fetchone()
        return json.loads(row[0]) if row else default

    @staticmethod
    def _set_note(db, name, value):
        db.execute("INSERT OR REPLACE INTO notes VALUES (?, ?)", (name, json.dumps(value)))

    @staticmethod
    def _add(db, kind, key, start, end, data):
        db.execute("INSERT OR REPLACE INTO events VALUES (?, ?, ?, ?, ?)",
                   (kind, key, start, end, json.dumps(data, ensure_ascii=False)))

    @staticmethod
    def _events(db, kind, since=0):
        return [(s, e, json.loads(d)) for s, e, d in db.execute(
            "SELECT start, end, data FROM events WHERE kind = ? AND end >= ? ORDER BY start, key",
            (kind, since))]

    # which day does a moment belong to?

    def local(self, moment):
        return datetime.fromtimestamp(moment, self.zone)

    def clock(self, moment):
        return f"{self.local(moment):%H:%M}"

    def midnight(self, day):
        return datetime(day.year, day.month, day.day, tzinfo=self.zone).timestamp()

    def day_start(self, day):
        """When the day began: when you slept if that's known, otherwise dawn."""
        try:
            text = (self.diary.folder(day) / "day.md").read_text(encoding="utf-8")
            raw = split_document(text)[0]["started"][0].split(":", 1)[1]
            started = datetime.strptime(load_scalar(raw), "%Y-%m-%d %H:%M")
            return started.replace(tzinfo=self.zone).timestamp()
        except (FileNotFoundError, KeyError, ValueError):
            return self.diary.dawn(day, self.zone).timestamp()

    def day_of(self, moment):
        day = self.local(moment).date()
        if moment >= self.day_start(day + timedelta(days=1)):
            return day + timedelta(days=1)
        return day if moment >= self.day_start(day) else day - timedelta(days=1)

    def night_before(self, blocks, day):
        """When the main sleep that began this day started, or None if there wasn't one."""
        evening = self.midnight(day - timedelta(days=1)) + 18 * 3600
        dawn = self.diary.dawn(day, self.zone).timestamp()
        nights = [b for b in blocks if evening <= b[0] < dawn and b[2] >= 3600]
        return max(nights, key=lambda b: b[2])[0] if nights else None

    # receiving from the phone

    def receive(self, body):
        try:
            text = body.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError("Send text or JSON.") from None
        if text.lstrip().startswith("{"):
            found, skipped = parse_health_export(json.loads(text), self.zone)
        else:
            found, skipped = parse_lines(text)
        if not found and skipped:
            raise ValueError("Couldn't understand any of that. Check the format in the README.")
        try:
            with self.lock, closing(self._open()) as db, db:
                self._store(db, found)
                self._set_note(db, "phone", time.time())
        except sqlite3.Error as error:
            raise OSError(f"phone data not saved: {error}") from None
        self.wake.set()
        return {"saved": len(found), "skipped": skipped}

    def _store(self, db, found):
        if not found:
            return
        days = {self.local(s).date() + timedelta(days=n) for kind, s, _, _ in found
                if kind == "sleep" for n in (0, 1)}
        since = self.midnight(min(days) - timedelta(days=2)) if days else time.time()
        before = sleep_blocks(self._events(db, "sleep", since))
        self._store_steps(db, [f for f in found if f[0] == "step_count"])
        # There can be thousands of these, so they get a small table of their own.
        db.executemany("INSERT OR REPLACE INTO pulse VALUES (?, ?)",
                       [(int(start), data["bpm"]) for kind, start, _, data in found if kind == "pulse"])
        for kind, start, end, data in found:
            if kind not in ("step_count", "pulse"):
                name = data.get("title") or data.get("stage") or data.get("source", "")
                self._add(db, kind, f"{start:.0f} {name}", start, end, data)
        after = sleep_blocks(self._events(db, "sleep", since))
        for day in sorted(days):
            slept = self.night_before(after, day)
            # Only when it's news, so changing day.md by hand sticks.
            if slept and slept != self.night_before(before, day):
                self.diary.start_day(day, self.local(slept))
        self._redo(db, self.local(min(f[1] for f in found)).date() - timedelta(days=1))

    def _store_steps(self, db, steps):
        """Swap a date's steps for the new ones, unless they're only part of it."""
        by_date = {}
        for _, start, _, data in steps:
            points = by_date.setdefault(self.local(start).date(), {})
            points[start] = points.get(start, 0) + data["qty"]
        for day, points in by_date.items():
            span = (self.midnight(day), self.midnight(day + timedelta(days=1)))
            old = [json.loads(r[0])["qty"] for r in db.execute(
                "SELECT data FROM events WHERE kind = 'step_count' AND start >= ? AND start < ?", span)]
            if sum(points.values()) >= sum(old):
                db.execute("DELETE FROM events WHERE kind = 'step_count' AND start >= ? AND start < ?", span)
                for start, qty in points.items():
                    self._add(db, "step_count", f"{start:.0f}", start, start,
                              {"qty": qty, "whole_day": len(points) == 1 and start == span[0]})

    def _redo(self, db, day, names=FILES):
        """Look again at every file from this day on."""
        for name in names:
            current = self._note(db, f"from {name}")
            if current and day.isoformat() < current:
                self._set_note(db, f"from {name}", day.isoformat())

    # a round for someone who's waiting

    def heed(self):
        """Look for a request from collect_now(), and get started on it."""
        try:
            found = json.loads((self.diary.root / ".aboleth" / ASKED).read_text(encoding="utf-8"))
            asked, since = float(found["asked"]), date.fromisoformat(found["since"])
            until = None if found["until"] is None else min(float(found["until"]), time.time())
        except (OSError, ValueError, KeyError, TypeError):
            return
        if asked == self.heard or not 0 <= time.time() - asked < STALE:
            return
        self.heard = asked
        self._answer(asked)
        with self.lock, closing(self._open()) as db, db:
            self._redo(db, since)
        if (discord := self.discord) and until is not None:
            discord.catch_up(until)
        self.request = {"asked": asked, "until": until}
        self.wake.set()

    def _answer(self, asked, done=False, missing=()):
        self.diary._write(self.diary.root / ".aboleth" / ANSWERED,
                          json.dumps({"asked": asked, "done": done, "missing": list(missing)}) + "\n")

    def _ready(self):
        """The request that the next round will complete, which is none while Discord is still being read."""
        return None if (discord := self.discord) and discord.wanted is not None else self.request

    def _answer_with(self, request, report):
        missing = [source for source, state in report.items() if state.startswith("not working")]
        until = request["until"]
        if self.discord and until is not None and self.chats.done < until and "Discord" not in missing:
            missing.append("Discord")
        self._answer(request["asked"], True, missing)
        if self.request is request:
            self.request = None

    def listen(self):
        while True:
            try:
                self.heed()
            except (OSError, sqlite3.Error) as error:
                print(f"Collecting on request: not working: {type(error).__name__}", flush=True)
            time.sleep(LOOK)

    # one round of collecting

    def run(self):
        """Fetch, then rewrite any day that changed. Returns {source: how it went}."""
        report, steam, weather = {}, None, None
        if self.env.get("STEAM_KEY") and self.env.get("STEAM_ID"):
            try:
                steam = steam_games(self.env["STEAM_KEY"], self.env["STEAM_ID"])
                report["Steam"] = f"working, {len(steam)} games in the last two weeks"
            except NotReady as error:
                report["Steam"] = f"not working: {error}"
        if self.diary.location:
            try:
                weather = self._new_weather()
                report["Weather"] = "working"
            except NotReady as error:
                report["Weather"] = f"not working: {error}"
            except Exception as error:
                report["Weather"] = f"not working: {type(error).__name__}: {error}"
            try:
                self._save_old_weather()
                report["Old weather"] = "working"
            except NotReady as error:
                report["Old weather"] = f"not working: {error}"
            except Exception as error:
                report["Old weather"] = f"not working: {type(error).__name__}: {error}"
        if self.env.get("GITHUB_TOKEN"):
            try:
                self._save_github(self.env["GITHUB_TOKEN"])
                report["GitHub"] = "working"
            except NotReady as error:
                report["GitHub"] = f"not working: {error}"
            except Exception as error:  # an odd reply mustn't stop the others
                report["GitHub"] = f"not working: {type(error).__name__}: {error}"
        if self.env.get("DAWARICH_KEY"):
            try:
                self._save_dawarich()
                report["Dawarich"] = "working"
            except NotReady as error:
                report["Dawarich"] = f"not working: {error}"
            except Exception as error:
                report["Dawarich"] = f"not working: {type(error).__name__}: {error}"
        for source, wanted, save in (("Nextcloud", self._nextcloud(), self._save_nextcloud),
                                     ("Nextcloud files", self._wants_files(), self._save_files)):
            if not wanted:
                continue
            try:
                save()
                report[source] = "working"
            except NotReady as error:
                report[source] = f"not working: {error}"
                if isinstance(error, Refused):
                    self.locked_out = self.locked_out or time.time()
            except Exception as error:
                report[source] = f"not working: {type(error).__name__}: {error}"
        if self._vikunja():
            try:
                self._save_vikunja()
                report["Vikunja"] = "working"
            except NotReady as error:
                report["Vikunja"] = f"not working: {error}"
            except Exception as error:
                report["Vikunja"] = f"not working: {type(error).__name__}: {error}"
        if self._monzo():
            try:
                self.monzo.sync()
                report["Monzo"] = "working"
            except Trouble as error:
                report["Monzo"] = f"not working: {error}"
            except Exception as error:
                report["Monzo"] = f"not working: {type(error).__name__}: {error}"
        if discord := self.discord:  # which can be swapped for another at any time
            report["Discord"] = discord.status
        with self.lock, closing(self._open()) as db, db:
            if steam is not None:
                self._save_steam(db, steam)
            self._add_weather(db, weather or {})
            if self._note(db, "not spending") != NOT_SPENDING:  # write every day again from our own copy
                db.execute("DELETE FROM notes WHERE name = 'from spending'")
                self._set_note(db, "not spending", NOT_SPENDING)
            self._notice_contacts(db)
            db.commit()
            for name, collect in (("sleep", self._sleep), ("health", self._health), ("heart", self._heart),
                                  ("music", self._music), ("watching", self._watching),
                                  ("games", self._games), ("github", self._github),
                                  ("files", self._files),
                                  ("places", self._places),
                                  ("calendar", self._calendar),
                                  ("reminders", self._reminders), ("discord", self._discord),
                                  *((app, partial(self._saved_chats, app)) for app in self.saved),
                                  ("spending", self._spending),
                                  ("weather", self._weather)):
                source = {"music": "Navidrome", "watching": "Jellyfin"}.get(name)
                if source and not (self.sources / source.lower()).is_dir():
                    continue
                if name in self.saved and not self.saved[name].path.is_file():
                    continue  # never linked or imported, or the chats folder isn't there. What's in the diary stays
                try:
                    if name in self.saved:
                        self._look_at(name, db)
                    self._fill(db, name, collect)
                    if source:
                        report[source] = "working"
                except NotReady as error:
                    report[source] = f"not working: {error}"
                except Exception as error:  # one bad source mustn't stop the others
                    db.rollback()
                    report[source or f"{name}.md"] = f"not working: {type(error).__name__}: {error}"
        return report

    def _add_weather(self, db, days):
        for day, data in days.items():
            noon = self.midnight(date.fromisoformat(day)) + 43200
            self._add(db, "weather", day, noon, noon, data)

    def _weather_at(self, places, known):
        """Yields (first day, {day: weather}) until every day in {day: rough place} has been asked for."""
        for place, first, last in weather_requests(places):
            weather = {}
            for text, data in weather_days(place, self.zone_name, first, last).items():
                day = date.fromisoformat(text)
                if data["temperature_2m_max"] is not None and places.get(day) == place:
                    # Which home it was for, when that's all there was to go on. Real places aren't saved.
                    weather[text] = {**data, "home": None if day in known else place}
            yield first, weather

    def _old_homes(self):
        """[(the day they moved away, rough place)], oldest first."""
        homes = []
        for part in filter(str.strip, self.env.get("ABOLETH_OLD_HOMES", "").split(";")):
            try:
                place, moved = part.split("before")
                lat, lon = map(float, place.split(","))
                homes.append((date.fromisoformat(moved.strip()), rough(lat, lon)))
            except ValueError:
                raise NotReady("ABOLETH_OLD_HOMES in .env should look like 51.5,-0.1 before 2020-01-31") from None
        return sorted(homes)

    def _new_weather(self):
        """Today and the few days before, which can change as the day goes on and Dawarich catches up."""
        today, home = self.local(time.time()).date(), rough(*self.diary.location)
        days = [today - timedelta(days=n) for n in range(REDO_DAYS, -1, -1)]
        try:
            known = self._known_places(days)
        except NotReady:
            # Better today's weather from home than none. The other days keep what they have.
            with self.lock, closing(self._open()) as db:
                if db.execute("SELECT 1 FROM events WHERE kind = 'weather' AND key = ?", (today.isoformat(),)).fetchone():
                    return {}
            days, known = [today], {}
        weather = {}
        for _, found in self._weather_at({day: known.get(day, home) for day in days}, known):
            weather.update(found)
        return weather

    def _save_old_weather(self):
        """Look up the days since the diary began that have no weather or might have the wrong place's,
        a year at a time, newest first.

        Once it has been through them all, it looks again once a day, or sooner when an old day's
        places or the homes in .env change.
        """
        now, homes = time.time(), self._old_homes()
        current = rough(*self.diary.location)

        def home(day):
            return next((place for moved, place in homes if day < moved), current)

        settings = [[str(moved), *place] for moved, place in homes] + [[*current]]
        with self.lock, closing(self._open()) as db:
            state = {"before": None, "began": 0, "failed": 0, **self._note(db, "old weather", {})}
            if state.get("homes") != settings:
                state.update(before=None, began=0, homes=settings)
            if now - state["failed"] < HOUR or (not state["before"] and now - state["began"] < 86400):
                return
            have = {day: json.loads(data) for day, data in db.execute("SELECT key, data FROM events WHERE kind = 'weather'")}
            stays = db.execute("SELECT start, end FROM events WHERE kind IN ('visit', 'journey')").fetchall()
        if not state["before"]:
            newest = self.local(now).date() - timedelta(days=REDO_DAYS)  # the rest are looked up anyway
            state.update(before=newest.isoformat(), began=now)
        somewhere = set()  # days that Dawarich might know a place for
        for start, end in stays:
            day, last = self.local(start).date(), self.local(end).date()
            while day <= last:
                somewhere.add(day)
                day += timedelta(days=1)

        def right(day):
            """Whether its weather is there, and for the right home if it went by that."""
            data = have.get(day.isoformat(), {})
            return data.get("temperature_2m_max") is not None and "home" in data and (
                data["home"] is None or tuple(data["home"]) == home(day))

        def settled(day):
            return right(day) and (have[day.isoformat()]["home"] is None or day not in somewhere)

        day, first = date.fromisoformat(state["before"]) - timedelta(days=1), self._first_day()
        while day >= first and settled(day):
            day -= timedelta(days=1)
        oldest = max(first, day - timedelta(days=OLD_WEATHER_DAYS - 1))
        days = [d for n in range((day - oldest).days + 1) if not settled(d := oldest + timedelta(days=n))]
        state["failed"] = now  # until it has worked
        with self.lock, closing(self._open()) as db, db:
            self._set_note(db, "old weather", state)
        if days:
            if self.env.get("DAWARICH_KEY") and not dawarich_months(*self._dawarich()):
                raise NotReady("waiting for Dawarich to have some history")
            known = self._known_places(days)
            places = {day: known.get(day) or home(day) for day in days if day in known or not right(day)}
            for since, found in self._weather_at(places, known):
                with self.lock, closing(self._open()) as db, db:
                    self._add_weather(db, found)
                    self._redo(db, since, ("weather",))
        state.update(failed=0, before=oldest.isoformat() if oldest > first else None)
        with self.lock, closing(self._open()) as db, db:
            self._set_note(db, "old weather", state)

    def _known_places(self, days):
        """{day: rough place} for looking up the weather, for the days Dawarich knows about. These are never saved."""
        places = {}
        if self.env.get("DAWARICH_KEY"):
            day = days[0]
            while day <= days[-1]:
                following = day + timedelta(days=28)
                places.update(rough_places(*dawarich_map(
                    *self._dawarich(), self.midnight(day), min(self.midnight(following), time.time())), self.zone))
                day = following
        return {day: places[day] for day in days if day in places}

    def _save_github(self, token):
        """Look through the repositories that were pushed to since last time, one at a time."""
        user = github(token, "/user")
        for repo in github_repos(token):
            name, pushed = repo["full_name"], repo["pushed_at"]
            with self.lock, closing(self._open()) as db:
                before = self._note(db, f"github {name}", {"pushed": "", "heads": []})
                seen = {r[0] for r in db.execute("SELECT key FROM events WHERE kind = 'commit'")}
            if not pushed or pushed == before["pushed"]:
                continue
            heads = {b["commit"]["sha"] for b in github(token, f"/repos/{name}/branches")}
            commits = github_commits(token, user, repo, sorted(heads - set(before["heads"])), seen)
            label = repo["name"] if repo["owner"]["login"] == user["login"] else name
            with self.lock, closing(self._open()) as db, db:
                for sha, moment, title, counts in commits:
                    self._add(db, "commit", sha, moment, moment,
                              {"repo": label, "title": title, "counts": counts})
                self._set_note(db, f"github {name}", {"pushed": pushed, "heads": sorted(heads)})
                if commits:  # a push can hold commits from long before it
                    first = self.local(min(c[1] for c in commits)).date() - timedelta(days=1)
                    self._redo(db, first, ("github",))

    def _dawarich(self):
        return self.env.get("DAWARICH_URL") or "http://dawarich_app:3000", self.env["DAWARICH_KEY"]

    def map(self, first, last):
        """What to draw on the map for these days. It's asked for each time and never saved, because
        the diary only keeps the names of places."""
        if not self.env.get("DAWARICH_KEY"):
            raise NotReady("no DAWARICH_KEY in .env")
        if not 0 <= (last - first).days <= 31:
            raise ValueError("Ask for a month at most.")
        starts = [self.day_start(first + timedelta(days=n)) for n in range((last - first).days + 2)]
        start, end = starts[0], min(starts[-1], time.time())
        if start >= end:
            return {"lines": [], "stops": []}
        lines, stops = dawarich_map(*self._dawarich(), start, end)

        def parts(began, ended):  # a stay that runs past the start of a day counts on both
            for n, (since, until) in enumerate(zip(starts, starts[1:])):
                if began < until and ended > since:
                    yield first + timedelta(days=n), round((min(ended, until) - max(began, since)) / 60)

        return {
            "lines": [[self.day_of(began).isoformat(), mode, [[round(lat, 5), round(lon, 5)] for lat, lon in points]]
                      for began, mode, points in lines],
            "stops": [[day.isoformat(), name, round(lat, 5), round(lon, 5), minutes]
                      for began, ended, name, lat, lon in stops for day, minutes in parts(began, ended)],
        }

    def _save_dawarich(self):
        """Look at the last few days, and at some of the older months.

        Old days can change at any time: a Google Timeline gets imported, or a place gets a name. So
        a month that's new is looked at straight away, and all of them are gone through once a day.
        """
        now = time.time()
        self._save_places(now - (REDO_DAYS + 1) * 86400, now)
        months = dawarich_months(*self._dawarich())
        with self.lock, closing(self._open()) as db:
            state = self._note(db, "dawarich", {"known": [], "todo": [], "began": 0})
        if not state["todo"] and now - state["began"] >= 86400:
            state.update(todo=list(months), began=now)
        else:
            new = set(months) - set(state["known"])
            state["todo"] = sorted(new | set(state["todo"]), reverse=True)
        state["known"] = months
        for _ in range(MONTHS_AT_ONCE):
            # Taken off the list before trying, so a month that Dawarich can't answer for doesn't
            # hold up the rest. It gets another go the next day.
            month = state["todo"].pop(0) if state["todo"] else None
            with self.lock, closing(self._open()) as db, db:
                self._set_note(db, "dawarich", state)
            if not month:
                return
            first = datetime.strptime(month, "%Y-%m").replace(tzinfo=timezone.utc)
            following = (first + timedelta(days=31)).replace(day=1)
            self._save_places(first.timestamp(), following.timestamp() - 1)

    def _save_places(self, start, end):
        """Swap what's known about a stretch of time for what Dawarich says now."""
        found = dawarich_places(*self._dawarich(), start, end)
        if not found:
            return  # more likely that Dawarich lost its history than that there was never any
        inside = "FROM events WHERE kind IN ('visit', 'journey') AND start <= ? AND end > ?"
        with self.lock, closing(self._open()) as db, db:
            before = set(db.execute(f"SELECT kind, start, end, data {inside}", (end, start)))
            db.execute(f"DELETE {inside}", (end, start))
            for kind, key, began, ended, data in found:
                self._add(db, kind, key, began, ended, data)
            changed = before ^ set(db.execute(f"SELECT kind, start, end, data {inside}", (end, start)))
            if changed:
                first = self.local(min(row[1] for row in changed)).date() - timedelta(days=1)
                self._redo(db, first, ("places",))
                state = self._note(db, "old weather")
                if state and first < self.local(time.time()).date() - timedelta(days=REDO_DAYS + 2):
                    self._set_note(db, "old weather", {**state, "began": 0})  # these days may need other weather

    def _monzo(self):
        return bool(self.monzo.client and self.monzo.secret)

    def _save_spending(self, start, end, rows):
        """Swap what's known about a stretch of time for what Monzo says now."""
        inside = "FROM events WHERE kind = 'monzo' AND start >= ? AND start < ?"
        with self.lock, closing(self._open()) as db, db:
            before = set(db.execute(f"SELECT start, data {inside}", (start, end)))
            db.execute(f"DELETE {inside}", (start, end))
            for key, moment, data in rows:
                self._add(db, "monzo", key, moment, moment, data)
            changed = before ^ set(db.execute(f"SELECT start, data {inside}", (start, end)))
            if changed:
                first = self.local(min(row[0] for row in changed)).date() - timedelta(days=1)
                self._redo(db, first, ("spending",))

    def _discord_notes(self):
        with self.lock, closing(self._open()) as db:
            return self._note(db, "discord", {})

    def _save_discord(self, rows, notes, names, newest=True, chats=(), only_known=False):
        """`names` are (kind, id, name, server's id, another name). With `newest` off they're from long ago."""
        with self.lock, closing(self._open()) as db, db:
            for row in rows:
                self._add(db, *row)
            if notes is not None:
                self._set_note(db, "discord", notes)
            register = standins.Register(self._note(db, "discord names"))
            for name in names:
                if not only_known or register.has(*name[:2]):  # not everyone they could write to
                    register.give(*name, newest=newest)
            self._set_note(db, "discord names", register.known)
            if chats:  # {person's id: the direct chat with them}
                self._set_note(db, "discord chats", {**self._note(db, "discord chats", {}), **dict(chats)})
            if register.renamed:
                db.execute("DELETE FROM notes WHERE name = 'from discord'")  # so old days get the new name
            if rows:
                first = self.local(min(row[2] for row in rows)).date() - timedelta(days=1)
                self._redo(db, first, ("discord",))

    def _names(self, db):
        """The register of who's who on Discord, WhatsApp and Instagram, with the names from the Contacts page."""
        return standins.Register(standins.link(standins.Register(self._note(db, "discord names")).known, self.contacts.read()))

    def _notice_contacts(self, db):
        """Have every day written again if a name was changed on the Contacts page, in its file or on the list of people."""
        before, names = standins.Register(self._note(db, "discord names")).known, self._names(db).known
        changed = {s: [name, names["same"].get(s)] for s, name in names["names"].items() if s in names["same"] or name != before["names"][s]}
        if self._note(db, "discord contacts", {}) != changed:
            db.execute("DELETE FROM notes WHERE name = 'from discord'")
            self._set_note(db, "discord contacts", changed)

    def rename_chats(self):
        """Put names that were just changed on the Contacts page into the days there are, without waiting for a round."""
        try:
            with self.lock, closing(self._open()) as db, db:
                self._notice_contacts(db)
                if self._note(db, "from discord") is None:
                    self._fill(db, "discord", self._discord)
                for app, store in self.saved.items():
                    if store.path.is_file():
                        self._look_at(app, db)
                        if self._note(db, f"from {app}") is None:
                            self._fill(db, app, partial(self._saved_chats, app))
        except Exception as error:  # the next round tries again
            print(f"Renaming chats: not working: {type(error).__name__}", flush=True)

    def has_accounts(self):
        """Whether there's anyone to link to a contact. Quick, and doesn't wait for a round of collecting."""
        return (self.diary.root / ".aboleth" / standins.FILE).exists() or any(store.path.is_file() for store in self.saved.values())

    def accounts(self):
        """{kind: [{id, name, also, messages}]} of everyone who could be linked to a contact, by how much was sent to them."""
        with self.lock, closing(self._open()) as db:
            known = standins.Register(self._note(db, "discord names")).known
            sent = Counter()
            for data, n in db.execute("SELECT data, count(*) FROM events WHERE kind = 'discord message' GROUP BY data"):
                kind, number = json.loads(data)["to"]
                sent[f"{kind} {number}"] += n
        found = [{"id": key.partition(" ")[2], "name": known["names"][s], "also": known["also"].get(s, []), "messages": sent[key]}
                 for key, s in known["ids"].items() if key.startswith("Friend ") and standins.app_of(key) == "discord"]

        def busiest(account):
            return -account["messages"], account["name"].casefold()

        people = {"discord": found}
        for app, store in self.saved.items():
            try:
                people[app] = store.people()
            except sqlite3.Error:
                people[app] = []
        return {app: sorted(those, key=busiest) for app, those in people.items()}

    def about_account(self, kind, number):
        """{mine, theirs, first, last, name, also} for the chat with one account, or None."""
        if kind in self.saved:
            names, called = self.saved[kind].names(), person({}, number)
            about = {"name": person(names, number), "also": [called] if number in names and called != UNKNOWN else []}
            found = self.saved[kind].between(number)
        else:
            with self.lock, closing(self._open()) as db:
                known = standins.Register(self._note(db, "discord names")).known
            stand_in = known["ids"].get(f"Friend {number}")
            about = {"name": known["names"][stand_in], "also": known["also"].get(stand_in, [])} if stand_in else {}
            found = self.chats.between(("Friend", number))
        if found:
            mine, theirs, first, last = found
            about.update(mine=mine, theirs=theirs, first=self.day_of(first).isoformat(), last=self.day_of(last).isoformat())
        return about or None

    def latest(self, kind, number, skip=0):
        """The last messages with one account, to see who it is. `skip` is how many of the newest the page has already."""
        if skip < 0:
            raise ValueError("That isn't a number of messages.")
        if kind not in ("discord", *self.saved):
            raise ValueError("There's no such kind of account.")
        with self.lock, closing(self._open()) as db:
            register = self._names(db) if kind == "discord" else None
            names = None if register else {**self.saved[kind].names(), **self._saved_names(kind, db)}

        def called(what, who):
            return "you" if who == self.chats.me else register.name(what, who)

        if register:
            rows = self.chats.latest(("Friend", number), skip, PREVIEW + 1)
            found = [(m.at, m.mine, register.name("Friend", m.by), readable(m.text, called), m.files) for m in rows]
        else:
            rows = self.saved[kind].latest(number, skip, PREVIEW + 1)
            found = [(m.at, bool(m.mine), person(names, m.author), mentions(names, m.text), []) for m in rows]
        return {"messages": [{"day": self.local(at).date().isoformat(), "at": self.clock(at), "who": "" if mine else who, "mine": mine,
                              "text": text, "files": files} for at, mine, who, text, files in found[-PREVIEW:]],
                "more": skip + PREVIEW if len(found) > PREVIEW else None}

    def known_chats(self):
        """({person's id: the direct chat with them}, the ids of the groups)"""
        with self.lock, closing(self._open()) as db:
            ids = standins.Register(self._note(db, "discord names")).known["ids"]
            groups = [key.partition(" ")[2] for key in ids if key.startswith("Group ") and standins.app_of(key) == "discord"]
            return self._note(db, "discord chats", {}), groups

    def _look_at(self, app, db):
        """Find out which days have to be written again, since old messages arrive too, and names change."""
        store, seen = self.saved[app], self._note(db, app, {"newest": 0})
        newest, oldest = store.news(seen["newest"])
        renamed = store.renamed
        if seen.get("met") != [newest, renamed]:  # everyone gets a stand-in, from the same list as on Discord
            register, names = standins.Register(self._note(db, "discord names")), store.names()
            for who in store.met():
                register.give(chat_kind(who), who, title(names, who), also=person({}, who) if who.endswith(PERSON) else None)
            self._set_note(db, "discord names", register.known)
        called = hashlib.sha256(json.dumps([*sorted(self._saved_names(app, db).items()), *filter(None, [store.cleared])]).encode()).hexdigest()
        if seen.get("called") != called:
            db.execute("DELETE FROM notes WHERE name = ?", (f"from {app}",))
        elif oldest is not None:
            self._redo(db, self.local(oldest).date() - timedelta(days=1), (app,))
        self._set_note(db, app, {"newest": newest, "met": [newest, renamed], "called": called})

    def _linked(self, app):
        """{an id in the app: the name from the Contacts page}"""
        return {account["id"]: contact["name"] for contact in self.contacts.read() for account in contact["accounts"][app]}

    def _saved_names(self, app, db):
        """{an id in the app: name}, as on the Contacts page if they're there. Someone else with the same name gets their number with it."""
        known = self._names(db).known
        return {key.partition(" ")[2]: known["names"][s] for key, s in known["ids"].items() if standins.app_of(key) == app}

    def saved_talk(self, app, day, name, after=0):
        """What was said in one of a day's chats on WhatsApp or Instagram. `after` is how many messages the page has already."""
        store = self.saved[app]
        start, end = self.day_start(day), self.day_start(day + timedelta(days=1))
        chats = {chat for at, chat in store.sent(start) if at < end}
        with self.lock, closing(self._open()) as db:
            names = {**store.names(), **self._saved_names(app, db)}
        # By the name in the app too, for a moment after a contact was linked.
        same = next(filter(None, ({chat for chat in chats if title(called, chat) == name} for called in (names, store.names()))), None)
        if not same:
            raise ValueError("There's no chat by that name on this day.")
        people = sorted(chat for chat in same if chat_kind(chat) == "Friend")
        same = people or same
        found = store.talk(start, end, sorted(same), after, TALK + 1)
        return {"messages": [{"at": self.clock(m.at), "who": "" if m.mine else person(names, m.author),
                              "mine": bool(m.mine), "text": mentions(names, m.text), "files": []} for m in found[:TALK]],
                "more": after + TALK if len(found) > TALK else None, "note": "", "problem": "",
                "account": {"kind": app, "id": people[0], "linked": people[0] in self._linked(app)} if people else None}

    def conversation(self, day, name, after=0):
        """What was said in one of a day's chats. Discord is only asked about what hasn't been read yet."""
        start, end = self.day_start(day), self.day_start(day + timedelta(days=1))
        with self.lock, closing(self._open()) as db:
            plain, register = standins.Register(self._note(db, "discord names")), self._names(db)
            places = Counter(tuple(json.loads(row[0])["to"]) for row in db.execute(
                "SELECT data FROM events WHERE kind = 'discord message' AND start >= ? AND start < ?", (start, end)))
            chats = self._note(db, "discord chats", {})
        # By the name on Discord too, for a moment after a contact was linked.
        same = next(filter(None, ([place for place, _ in places.most_common() if names.name(*place) == name]
                                  for names in (register, plain))), None)
        if not same:
            raise ValueError("There's no chat by that name on this day.")
        if same[0][0] == "Friend":  # someone can have more than one account
            same = [place for place in same if place[0] == "Friend"]
        else:
            same = same[:1]
        parts = [self._chat_part(place, register, chats, start, end, after) for place in same]
        if not any(part["found"] for part in parts) and (problem := next((part["problem"] for part in parts if part["problem"]), "")):
            raise NotReady(problem)
        # Each part is only complete up to where it stopped, so show no further than the first of those.
        more = min((part["more"] for part in parts if part["more"]), default=None)
        found = sorted((m for part in parts for m in part["found"] if not more or m.id <= more), key=lambda m: m.id)
        if len(found) > TALK:
            found = found[:TALK]
            more = found[-1].id

        def called(kind, number):
            return "you" if number == self.chats.me else register.name(kind, number)

        return {"messages": [{"at": self.clock(m.at), "who": "" if m.mine else register.name("Friend", m.by), "mine": m.mine,
                              "text": readable(m.text, called), "files": m.files} for m in found],
                "more": more, "note": next((part["note"] for part in parts if part["note"]), ""),
                "problem": next((part["problem"] for part in parts if part["problem"]), ""),
                "account": {"kind": "discord", "id": same[0][1], "linked": bool(self.contacts.name("discord", same[0][1]))}
                if same[0][0] == "Friend" else None}

    def _chat_part(self, to, register, chats, start, end, after):
        """What's kept of one chat between two times, after asking Discord for what isn't."""
        kind, number = to
        servers = {stand_in: key.partition(" ")[2] for key, stand_in in register.known["ids"].items()}
        server = servers.get(register.known["servers"].get(register.known["ids"].get(f"Channel {number}")))
        chat = {"Friend": chats.get(number), "Group": number, "Channel": server}.get(kind)
        _, until, shut = self.chats.reading(chat or number)
        problem, last, more = "", None, None
        if chat and until < end and not shut:
            problem, last = self._fetch_chat(to, (server, number) if kind == "Channel" else chat, start, end, after)
        found = []
        for message in self.chats.messages(start, end, to, after=after):
            if last and message.id > last:
                more = last
                break
            if len(found) == TALK:
                more = found[-1].id
                break
            found.append(message)
        more = more or last
        note = "Only your own messages are kept from servers." if kind in ("Channel", "Server") else \
            "Discord doesn't show this chat any more, so this is only your side." if shut == LOST else ""
        return {"found": found, "more": more, "note": note, "problem": problem}

    def _fetch_chat(self, to, where, start, end, after):
        """Get a part of a conversation that hasn't been read yet. Returns (what went wrong, the last id if there's more)."""
        me = self.chats.me
        discord = self.discord
        if not discord or not me:
            return "Discord isn't connected", None
        try:
            page, last = discord.conversation(to[0], where, me, start, end, after)
            self._save_discord([], None, discord.said_by(page, me))
            self.chats.add_page([(m, to) for m in page])
            return "", last
        except Closed:
            return "Discord won't show this chat", None
        except DiscordTrouble as error:
            return str(error), None
        except (OSError, sqlite3.Error) as error:
            return f"aboleth couldn't save to the chats folder ({type(error).__name__})", None
        except Exception as error:  # only its kind, since the words could hold part of a message
            return f"Discord's answer was odd ({type(error).__name__})", None

    def _nextcloud(self):
        settings = [self.env.get(f"NEXTCLOUD_{name}") for name in ("URL", "USER", "PASSWORD")]
        return Nextcloud(*settings, self.zone) if all(settings) else None

    def _wants_files(self):
        return bool(self._nextcloud()) and self.env.get("NEXTCLOUD_FILES", "").lower() not in ("no", "false", "0", "off")

    def _check_lock(self):
        """Nextcloud slows down everyone at an address that keeps getting passwords wrong."""
        if time.time() - self.locked_out < LOCKED_OUT:
            raise NotReady("it refused the password. Check NEXTCLOUD_USER and NEXTCLOUD_PASSWORD in .env, "
                           "then restart aboleth")
        self.locked_out = 0

    def _leave_out(self, calendars):
        """The paths of the calendars in NEXTCLOUD_LEAVE_OUT, and what's in it that isn't a calendar."""
        left, out = self.env.get("NEXTCLOUD_LEAVE_OUT", ""), set()
        for path, calendar in sorted(calendars.items(), key=lambda c: -len(c[1]["name"])):
            # Not split at the commas, because a name can have one in it.
            name = re.compile(rf"(?:^|(?<=,))\s*{re.escape(calendar['name'])}\s*(?=,|$)", re.IGNORECASE)
            if name.search(self.env.get("NEXTCLOUD_LEAVE_OUT", "")):
                out.add(path)
                left = name.sub("", left)
        return out, [clean(name) for name in left.split(",") if name.strip()]

    def _first_day(self):
        """The day the diary starts, which is as far back as calendars are read."""
        for path in sorted(self.diary.root.glob("[0-9][0-9][0-9][0-9]/[0-9][0-9]/[0-9][0-9]/entry.md")):
            try:
                return date(*map(int, path.parts[-4:-1]))
            except ValueError:
                continue
        return self.local(time.time()).date()

    def _save_nextcloud(self):
        """Look at calendars that changed: the last month straight away, and the years before once a day."""
        now = time.time()
        self._check_lock()
        nextcloud = self._nextcloud()
        calendars, mine = nextcloud.calendars()
        out, _ = self._leave_out(calendars)
        began = self._first_day()
        with self.lock, closing(self._open()) as db, db:
            state = self._note(db, "nextcloud")
            if state is None:  # the phone's events give way to these, however old
                state = {"calendars": {}}
                db.execute("DELETE FROM notes WHERE name IN ('from calendar', 'from reminders')")
            began = min(began, date.fromisoformat(state.get("from", began.isoformat())))  # it only moves back
            if state.get("from") != began.isoformat():
                self._redo(db, began, ("calendar", "reminders"))
            for path in out:
                self._swap_events(db, path, 0, float("inf"), [])
                if db.execute("DELETE FROM events WHERE kind = 'nextcloud task' AND substr(key, 1, ?) = ?",
                              (len(path) + 1, path + " ")).rowcount:
                    self._redo(db, began, ("reminders",))
                state["calendars"].pop(path, None)
            state.update({"from": began.isoformat(), "until": now})
            self._set_note(db, "nextcloud", state)
        trouble = []
        for path, calendar in calendars.items():
            if path in out:
                continue
            known = state["calendars"].setdefault(path, {})
            try:
                if calendar["events"]:
                    self._save_calendar(nextcloud, path, calendar["version"], known, began, mine)
                if calendar["tasks"] and self._wants_tasks() and (
                        not calendar["version"] or known.get("tasks") != calendar["version"]):
                    self._save_tasks(path, nextcloud.tasks(path))
                    known["tasks"] = calendar["version"]
            except NotReady as error:
                trouble.append(f"{calendar['name']}: {error}")
            with self.lock, closing(self._open()) as db, db:
                self._set_note(db, "nextcloud", state)
        if trouble:
            raise NotReady("; ".join(trouble))

    def _wants_tasks(self):
        return self.env.get("NEXTCLOUD_TASKS", "").lower() in ("yes", "true", "1", "on")

    def _save_files(self):
        """Read the file changes since last time, or the first time, all that Nextcloud still has."""
        self._check_lock()
        nextcloud = self._nextcloud()
        with self.lock, closing(self._open()) as db:
            last = self._note(db, "nextcloud files", 0)
        newest = nextcloud.newest_change()
        if newest < last - 100:
            last = 0  # Nextcloud was set up again, and is counting from the start
        for _ in range(FILE_PAGES):
            if newest == last:
                return
            changes, reached = nextcloud.changes(last)
            if not reached:
                return
            last = reached
            with self.lock, closing(self._open()) as db, db:
                for key, moment, data in changes:
                    self._add(db, "nextcloud file", key, moment, moment, data)
                if changes:
                    first_change = min(moment for _, moment, _ in changes)
                    self._redo(db, self.local(first_change).date() - timedelta(days=1), ("files",))
                self._set_note(db, "nextcloud files", last)

    def _save_calendar(self, nextcloud, path, version, known, began, mine):
        now = time.time()
        recent = now - RECENT_EVENTS
        if not version or known.get("version") != version or known.get("until", 0) < now + 86400:
            ahead = now + 8 * 86400  # so that a quiet calendar isn't asked again for a week
            events = nextcloud.events(path, recent, ahead, mine)
            with self.lock, closing(self._open()) as db, db:
                self._swap_events(db, path, recent, ahead, events)
            known.update(version=version, until=ahead)
        walked = known.get("walked", {})
        # The first time, when the diary turns out to start earlier, and when something has changed.
        if walked.get("from", "9") <= began.isoformat() and (
                (version and walked["version"] == version) or now - walked["at"] < 86400):
            return
        if now - known.get("failed", 0) < 3600:
            return
        end, start = recent, self.midnight(began)
        known["failed"] = now  # until it has worked
        while end > start:
            begin = max(start, end - 365 * 86400)
            events = nextcloud.events(path, begin, end, mine)
            if events:  # a whole year going missing is more likely a mistake than a change
                with self.lock, closing(self._open()) as db, db:
                    self._swap_events(db, path, begin, end, events)
            end = begin
        del known["failed"]
        known["walked"] = {"version": version, "from": began.isoformat(), "at": now}

    def _swap_events(self, db, path, start, end, events):
        """Swap what's known about a stretch of one calendar for what Nextcloud says now."""
        inside = ("FROM events WHERE kind = 'nextcloud event' AND substr(key, 1, ?) = ? "
                  "AND start < ? AND max(end, start + 1) > ?")
        which = (len(path) + 1, path + " ", end, start)
        before = set(db.execute(f"SELECT start, end, data {inside}", which))
        db.execute(f"DELETE {inside}", which)
        for key, began, ended, data in events:
            self._add(db, "nextcloud event", key, began, ended, data)
        changed = before ^ set(db.execute(f"SELECT start, end, data {inside}", which))
        if changed:
            self._redo(db, self.local(min(row[0] for row in changed)).date() - timedelta(days=1), ("calendar",))

    def _save_tasks(self, path, tasks):
        """Note what's finished. Tasks that are gone stay, because clearing finished ones is normal."""
        with self.lock, closing(self._open()) as db, db:
            for uid, done, repeats, title in tasks:
                key = f"{path} {uid} "
                old = {k: (s, d) for k, s, d in db.execute(
                    "SELECT key, start, data FROM events WHERE kind = 'nextcloud task' AND substr(key, 1, ?) = ?",
                    (len(key), key))}
                new = {f"{key}{done:.0f}": (done, json.dumps({"title": title}, ensure_ascii=False))} if done else {}
                if repeats:
                    new = {**old, **new}
                if new != old:
                    db.executemany("DELETE FROM events WHERE kind = 'nextcloud task' AND key = ?", [(k,) for k in old])
                    for name, (moment, data) in new.items():
                        self._add(db, "nextcloud task", name, moment, moment, json.loads(data))
                    first_change = min(moment for moment, _ in [*old.values(), *new.values()])
                    self._redo(db, self.local(first_change).date() - timedelta(days=1), ("reminders",))

    def _vikunja(self):
        settings = self.env.get("VIKUNJA_URL"), self.env.get("VIKUNJA_KEY")
        return settings if all(settings) else None

    def _save_vikunja(self):
        """Note what's finished, from the tasks that changed lately, and from all of them once a day.

        Vikunja only knows the last time a repeating task was finished, so the times before are kept
        here. Tasks that are gone stay too, because deleting finished ones is normal.
        """
        now = time.time()
        with self.lock, closing(self._open()) as db:
            state = self._note(db, "vikunja", {"all": 0, "last": 0})
        # All of them, for the ones that turn up without changing, such as when a project gets shared.
        everything = now - state["all"] >= 86400
        # The day's overlap is in case its clock is different.
        tasks = vikunja_tasks(*self._vikunja(), 0 if everything else state["last"] - 86400)
        began = min(self._first_day().isoformat(), state.get("from", "9"))  # it only moves back
        with self.lock, closing(self._open()) as db, db:
            if state.get("from") != began:
                self._redo(db, date.fromisoformat(began), ("reminders",))
            for number, done, repeats, title in tasks:
                old = {k: (s, json.loads(d)) for k, s, d in db.execute(
                    "SELECT key, start, data FROM events WHERE kind = 'vikunja task' AND key >= ? AND key < ?",
                    (f"{number} ", f"{number}!"))}  # "!" is what comes after a space
                new = {f"{number} {done:.0f}": (done, {"title": title, "repeats": repeats})} if done else {}
                new.update({k: row for k, row in old.items() if row[1]["repeats"]})
                if new != old:
                    db.executemany("DELETE FROM events WHERE kind = 'vikunja task' AND key = ?", [(k,) for k in old])
                    for key, (moment, data) in new.items():
                        self._add(db, "vikunja task", key, moment, moment, data)
                    first_change = min(moment for moment, _ in [*old.values(), *new.values()])
                    self._redo(db, self.local(first_change).date() - timedelta(days=1), ("reminders",))
            self._set_note(db, "vikunja", {"all": now if everything else state["all"], "last": now, "from": began})

    def _save_steam(self, db, games):
        """Steam only gives totals, so what was played is the change since last time."""
        now = time.time()
        totals = self._note(db, "steam totals")
        for app, game in games.items():
            total = game["playtime_forever"]
            if totals is None:
                continue  # the first look: nothing to compare with yet
            # A game that's new to the list wasn't played in the two weeks before.
            played = total - totals[app] if app in totals else game.get("playtime_2weeks", 0)
            if played > 0:
                self._add(db, "steam", f"{now:.0f} {app}", now - played * 60, now,
                          {"title": game.get("name", f"game {app}"), "minutes": played})
        self._set_note(db, "steam totals",
                       {**(totals or {}), **{a: g["playtime_forever"] for a, g in games.items()}})

    def _fill(self, db, name, collect):
        """Write one kind of file for every day that might have changed."""
        today = self.day_of(time.time())
        first = self._note(db, f"from {name}")  # nothing the first time: go back to the beginning
        since = self.midnight(date.fromisoformat(first) - timedelta(days=2)) if first else 0
        pages = collect(db, since)
        # Days that have a file already count too, in case what was in it moved to another day.
        days = pages.keys() | {date(*map(int, path.split("/")[:3])) for path, in db.execute(
            "SELECT path FROM files WHERE path LIKE ?", (f"%/{name}.md",))}
        for day in sorted(days):
            if (first or "") <= day.isoformat() <= today.isoformat():
                self._write(db, day, name, pages.get(day))
        self._set_note(db, f"from {name}", (today - timedelta(days=REDO_DAYS)).isoformat())
        db.commit()

    def _write(self, db, day, name, page):
        path = self.diary.folder(day) / f"{name}.md"
        key = path.relative_to(self.diary.root).as_posix()
        try:
            current = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            current = None
        if current is not None and current != page:
            ours = db.execute("SELECT hash FROM files WHERE path = ?", (key,)).fetchone()
            if not ours or ours[0] != hashlib.sha256(current.encode()).hexdigest():
                return  # edited by hand: leave it alone
        if page is None:
            path.unlink(missing_ok=True)
            db.execute("DELETE FROM files WHERE path = ?", (key,))
        else:
            if current != page:
                before = path.stat().st_mtime_ns if current is not None and name in ("discord", *self.saved) \
                    and split_document(current)[0] == split_document(page)[0] else None
                self.diary._write(path, page)
                if before:  # only a name changed, which is no reason to write the day's summary again
                    os.utime(path, ns=(before + 1_000_000,) * 2)  # but what's remembered about the file is out of date
            db.execute("INSERT INTO files VALUES (?, ?) ON CONFLICT (path) DO UPDATE "
                       "SET hash = excluded.hash WHERE hash <> excluded.hash",
                       (key, hashlib.sha256(page.encode()).hexdigest()))
        db.commit()

    # what goes in each file: {day: page}

    def _by_day(self, rows):
        days = {}
        for row in rows:
            days.setdefault(self.day_of(row[0]), []).append(row)
        return days

    def _music(self, db, since):
        pages = {}
        rows = navidrome(self.sources / "navidrome", self.env.get("NAVIDROME_USER"), since)
        for day, plays in self._by_day(rows).items():
            names = [f"{clean(title)} by {clean(artist)}" for _, title, artist in plays]
            top = max(names, key=names.count)
            pages[day] = document(
                {"day": day.isoformat(), "source": "Navidrome", "plays": len(plays),
                 "top_song": top if names.count(top) > 1 else ""},
                [f"- {self.clock(row[0])} {name}" for row, name in zip(plays, names)])
        return pages

    def _watching(self, db, since):
        pages = {}
        rows = jellyfin(self.sources / "jellyfin", self.env.get("JELLYFIN_USER"), since,
                        self.jellyfin_zone)
        for day, plays in self._by_day(rows).items():
            seen = {}
            for start, name, seconds in plays:  # pausing makes several rows of the same thing
                first, total = seen.get(clean(name), (start, 0))
                seen[clean(name)] = first, total + seconds
            pages[day] = document(
                {"day": day.isoformat(), "source": "Jellyfin",
                 "watched": length(sum(total for _, total in seen.values()))},
                [f"- {self.clock(first)} {name} ({length(total)})" for name, (first, total) in seen.items()])
        return pages

    def _games(self, db, since):
        pages = {}
        for day, rows in self._by_day(self._events(db, "steam", since)).items():
            games = {}
            for start, end, data in rows:
                first, _, minutes = games.get(data["title"], (start, end, 0))
                games[data["title"]] = first, end, minutes + data["minutes"]
            pages[day] = document(
                {"day": day.isoformat(), "source": "Steam",
                 "played": length(60 * sum(m for _, _, m in games.values()))},
                [f"- {clean(title)} ({length(minutes * 60)}, between about {self.clock(first)} "
                 f"and {self.clock(last)})" for title, (first, last, minutes) in games.items()])
        return pages

    def _github(self, db, since):
        pages = {}
        for day, rows in self._by_day(self._events(db, "commit", since)).items():
            # Rebasing makes a second copy of a commit, with the same time and title.
            lines = list(dict.fromkeys(f"- {self.clock(start)} {data['repo']}: {data['title']}"
                                       for start, _, data in rows if data["counts"]))
            if lines:
                pages[day] = document({"day": day.isoformat(), "source": "GitHub",
                                       "commits": len(lines)}, lines)
        return pages

    def _quick_day_of(self):
        """day_of(), but for when there can be a hundred thousand moments."""
        starts = {}

        def day_of(moment):
            day = self.local(moment).date()
            for d in (day, day + timedelta(days=1)):
                if d not in starts:
                    starts[d] = self.day_start(d)
            if moment >= starts[day + timedelta(days=1)]:
                return day + timedelta(days=1)
            return day if moment >= starts[day] else day - timedelta(days=1)

        return day_of

    def _chat_lines(self, chats):
        """[(when it began, line)] from {name: (first, last, how many)}."""
        return [(first, f"- {self.clock(first)}{f' to {self.clock(last)}' if last - first >= 60 else ''} {name}: "
                        f"{n} message{'' if n == 1 else 's'}") for name, (first, last, n) in chats.items()]

    def _save_names(self, db):
        """Write down who's who for what's sent to Claude, which reads the files and not the notes in `db`."""
        path, text = self.diary.root / ".aboleth" / standins.FILE, json.dumps(self._names(db).known, ensure_ascii=False, indent=0) + "\n"
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            self.diary._write(path, text)

    def _saved_chats(self, app, db, since):
        """Who was written to, with a line for each chat. The messages are in the chats folder, not in `db`."""
        days, day_of, names = {}, self._quick_day_of(), self._saved_names(app, db)
        for at, chat in self.saved[app].sent(since):
            chats, name = days.setdefault(day_of(at), {}), title(names, chat)
            first, _, n = chats.get(name, (at, at, 0))
            chats[name] = first, at, n + 1
        if days:
            self._save_names(db)
        return {day: document({"day": day.isoformat(), "source": {"whatsapp": "WhatsApp", "instagram": "Instagram"}[app], "messages": sum(n for _, _, n in chats.values())},
                              [line for _, line in sorted(self._chat_lines(chats))]) for day, chats in days.items()}

    def _discord(self, db, since):
        """Who was written to, with a line for each chat, and direct calls."""
        pages, days, day_of = {}, {}, self._quick_day_of()
        for kind in ("discord message", "discord call"):
            for start, end, data in self._events(db, kind, since):
                days.setdefault(day_of(start), {}).setdefault(kind, []).append((start, end, data))
        register = self._names(db)
        if days:
            self._save_names(db)
        for day, found in days.items():
            chats, lines, talked = {}, [], 0
            for start, _, data in found.get("discord message", ()):
                name = register.name(*data["to"])
                first, _, n = chats.get(name, (start, start, 0))
                chats[name] = first, start, n + 1
            lines += self._chat_lines(chats)
            for start, end, data in found.get("discord call", ()):
                names = ", ".join(register.name("Friend", number) for number in data["with"])
                lines.append((start, f"- {self.clock(start)} Call with {names} ({length(end - start)})"))
                talked += end - start
            pages[day] = document(
                {"day": day.isoformat(), "source": "Discord", "messages": len(found.get("discord message", ())),
                 "in_calls": length(talked) if talked else ""}, [line for _, line in sorted(lines)])
        return pages

    def _files(self, db, since):
        pages = {}
        for day, rows in self._by_day(self._events(db, "nextcloud file", since)).items():
            changes = file_changes([(start, data) for start, _, data in sorted(rows, key=lambda r: r[2]["id"])])
            if changes:
                pages[day] = document({"day": day.isoformat(), "source": "Nextcloud", "files": len(changes)}, [
                    f"- {self.clock(began)}" + (f" to {self.clock(ended)}" if ended - began >= 60 else "") + f" {words}"
                    for began, ended, words in file_groups(changes)])
        return pages

    def _places(self, db, since):
        """Each day's visits, with one that lasts past the end of a day cut in two."""
        visits, journeys = {}, {}
        starts = {}

        def day_start(day):
            if day not in starts:
                starts[day] = self.day_start(day)
            return starts[day]

        for start, end, data in self._events(db, "visit", since):
            day = self.day_of(start)
            while day_start(day) < end:
                after = day + timedelta(days=1)
                began, ended = max(start, day_start(day)), min(end, day_start(after))
                if ended - began >= min(300, end - start):  # not just the last minute of a long stay
                    visits.setdefault(day, []).append((began, ended, data["name"]))
                day = after
        for start, _, data in self._events(db, "journey", since):
            modes = journeys.setdefault(self.day_of(start), {})
            modes[data["mode"]] = modes.get(data["mode"], 0) + data["km"]
        pages = {}
        for day in visits.keys() | journeys.keys():
            rows, modes = visits.get(day, []), journeys.get(day, {})
            travel = [f"{'other' if mode == 'unknown' else mode} {km:.1f} km"
                      for mode, km in sorted(modes.items(), key=lambda m: -m[1]) if km >= 0.05]
            if rows or travel:
                pages[day] = document(
                    {"day": day.isoformat(), "source": "Dawarich",
                     "places": len({name for _, _, name in rows if name}),
                     "distance_km": round(sum(modes.values()), 1), "travel": ", ".join(travel)},
                    [f"- {self.clock(start)} to {self.clock(end)} {name or UNNAMED} ({length(end - start)})"
                     for start, end, name in sorted(rows)])
        return pages

    def _spending(self, db, since):
        pages = {}
        payments = [row for row in self._events(db, "monzo", since) if row[2]["category"] not in NOT_SPENDING]
        for day, rows in self._by_day(payments).items():
            total = sum(data["pence"] for _, _, data in rows)
            pages[day] = document(
                {"day": day.isoformat(), "source": "Monzo", "spent_gbp": Decimal(total).scaleb(-2)},
                [f"- {self.clock(start)} {'-' if data['pence'] < 0 else ''}£{abs(data['pence']) / 100:.2f} "
                 f"{clean(data['name'])} ({data['category']})" for start, _, data in rows])
        return pages

    def _sleep(self, db, since):
        pages = {}
        blocks = sleep_blocks(self._events(db, "sleep", since))
        for day, rows in self._by_day(blocks).items():
            lines = []
            for start, end, asleep, stages in rows:
                parts = [f"{name} {length(s)}" for name, s in stages.items() if s]
                lines.append(f"- {self.clock(start)} to {self.clock(end)}, {length(asleep)}"
                             + (f" ({', '.join(parts)})" if parts else ""))
            pages[day] = document({"day": day.isoformat(), "source": "Apple Health",
                                   "slept": length(sum(r[2] for r in rows))}, lines)
        return pages

    def _health(self, db, since):
        steps, heart = {}, {}
        for start, _, data in self._events(db, "step_count", since):
            day = self.local(start).date() if data["whole_day"] else self.day_of(start)
            steps[day] = steps.get(day, 0) + data["qty"]
        walked = {}
        for start, qty in count_steps(self._events(db, "step_sample", since)):
            day = self.day_of(start)
            walked[day] = walked.get(day, 0) + qty
        for day, qty in walked.items():  # in case an app sends totals too
            steps[day] = max(steps.get(day, 0), qty)
        for start, _, data in self._events(db, "resting_heart_rate", since):
            heart[self.local(start).date()] = round(data["qty"])
        workouts = self._by_day(self._events(db, "workout", since))
        pages = {}
        for day in steps.keys() | heart.keys() | workouts.keys():
            lines = []
            for start, end, data in workouts.get(day, []):
                far = f", {data['distance']:.2f} {data['units']}".rstrip() if data["distance"] else ""
                lines.append(f"- {self.clock(start)} {data['title']} ({length(end - start)}{far})")
            pages[day] = document({"day": day.isoformat(), "source": "Apple Health",
                                   "steps": round(steps[day]) if day in steps else None,
                                   "resting_heart_rate": heart.get(day)}, lines)
        return pages

    def _heart(self, db, since):
        pages = {}
        steps = {}
        for start, qty in count_steps(self._events(db, "step_sample", since)):
            hour = start // 3600 * 3600
            steps[hour] = steps.get(hour, 0) + qty
        rows = db.execute("SELECT time, bpm FROM pulse WHERE time >= ? ORDER BY time", (since,))
        for day, readings in self._by_day(rows).items():
            lines = []
            for hour, (low, average, high) in in_slots(readings, 3600).items():
                walked = round(steps.get(hour, 0))
                lines.append(f"- {self.clock(hour)} average {average:.0f}, from {low} to {high}"
                             + (f", {walked} steps" if walked else ""))
            values = [bpm for _, bpm in readings]
            pages[day] = document({"day": day.isoformat(), "source": "Apple Health", "lowest": min(values),
                                   "average": round(steady_average(readings)), "highest": max(values),
                                   "readings": len(values)}, lines)
        return pages

    def heart_graph(self, day):
        """[[minutes since midnight, lowest, average, highest, steps]] for every ten minutes of a day.

        The minutes go past 1440 when the day went on after midnight. The heart rates are None where
        there are only steps.
        """
        span = self.day_start(day), self.day_start(day + timedelta(days=1))
        try:
            with closing(open_readonly(self.diary.root / ".aboleth", "collected.db")) as db:
                readings = db.execute("SELECT time, bpm FROM pulse WHERE time >= ? AND time < ? ORDER BY time",
                                      span).fetchall()
                walks = [(s, e, json.loads(d)) for s, e, d in db.execute(
                    "SELECT start, end, data FROM events WHERE kind = 'step_sample' AND start >= ? AND start < ? "
                    "ORDER BY start, key", span)]
        except (NotReady, sqlite3.Error):
            return []
        slots, steps = in_slots(readings, SLOT), {}
        for start, qty in count_steps(walks):
            slot = int(start // SLOT * SLOT)
            steps[slot] = steps.get(slot, 0) + qty
        points = []
        for slot in sorted(slots.keys() | steps.keys()):
            at = self.local(slot)
            low, average, high = slots.get(slot, (None, None, None))
            points.append([(at.date() - day).days * 1440 + at.hour * 60 + at.minute,
                           low, average and round(average), high, round(steps.get(slot, 0))])
        return points

    def coming(self, today):
        """{day: [title]} of the calendar events after today, which aren't in the diary yet.

        Nextcloud is only asked about the next week or so."""
        after, days = self.day_start(today + timedelta(days=1)), {}
        try:
            with closing(open_readonly(self.diary.root / ".aboleth", "collected.db")) as db:
                events = self._events(db, "nextcloud event", after)
        except (NotReady, sqlite3.Error):
            return {}
        for start, _, data in events:
            if start >= after or data["all_day"] and self.local(start).date() > today:
                day = self.local(start).date() if data["all_day"] else self.day_of(start)
                days.setdefault(day, []).append(data["title"])
        return days

    def _calendar(self, db, since):
        days, today = {}, self.local(time.time()).date()

        def put(day, order, line):
            days.setdefault(day, set()).add((order, line))  # the same event can be in two calendars

        state = self._note(db, "nextcloud", {"from": "0001-01-01", "until": float("-inf")})
        began = date.fromisoformat(state["from"])
        # The phone has the same calendars as Nextcloud, so it only counts from when that was turned off.
        turned_off = float("inf") if self._nextcloud() and "calendars" in state else state["until"]
        events = [e for e in self._events(db, "event", since) if e[0] >= turned_off]
        for start, end, data in self._events(db, "nextcloud event", since) + events:
            if data["all_day"]:
                day, last = self.local(start).date(), self.local(max(start, end - 1)).date()
                for n in range((min(last, today) - max(day, began)).days + 1):
                    put(max(day, began) + timedelta(days=n), 0, f"- all day: {data['title']}")
                continue
            day = self.day_of(start)
            if end - start < 86400:  # one that runs past midnight stays with the day it began
                until = f" to {self.clock(end)}" if end > start else ""
                put(day, start, f"- {self.clock(start)}{until} {data['title']}")
                continue
            day = max(day, began)
            while day <= today and (begins := self.day_start(day)) < end:
                ends = self.day_start(day + timedelta(days=1))
                if start <= begins and end >= ends:
                    put(day, 0, f"- all day: {data['title']}")
                else:
                    put(day, max(start, begins), f"- {self.clock(max(start, begins))} to "
                        f"{self.clock(min(end, ends))} {data['title']}")
                day += timedelta(days=1)
        return {day: document({"day": day.isoformat(), "source": "Calendar", "events": len(rows)},
                              [line for _, line in sorted(rows)]) for day, rows in days.items() if day >= began}

    def _reminders(self, db, since):
        rows, seen = [], {}
        for app, kind in (("vikunja", "vikunja task"), ("nextcloud", "nextcloud task"), ("", "reminder")):
            began = (self._note(db, app) or {}).get("from", "")
            # A list that two of them share sends each one twice.
            new = {(int(start // 60), data["title"]): (start, data["title"])
                   for start, _, data in self._events(db, kind, since)
                   if self.day_of(start).isoformat() >= began
                   and all(abs(start - other) > SAME_TASK for other in seen.get(data["title"].lower(), ()))}
            for start, title in new.values():
                seen.setdefault(title.lower(), []).append(start)
            rows += new.values()
        rows.sort()
        return {day: document({"day": day.isoformat(), "source": "Reminders", "finished": len(done)},
                              [f"- {self.clock(start)} {title}" for start, title in done])
                for day, done in self._by_day(rows).items()}

    def _weather(self, db, since):
        pages = {}
        for noon, _, data in self._events(db, "weather", since):
            if data["temperature_2m_max"] is None:
                continue
            day = self.local(noon).date()
            pages[day] = document({
                "day": day.isoformat(), "source": "Open-Meteo.com",
                "weather": WEATHER.get(data["weather_code"], ""),
                "high_c": data["temperature_2m_max"], "low_c": data["temperature_2m_min"],
                "rain_mm": data["precipitation_sum"],
                "sunrise": data["sunrise"][-5:], "sunset": data["sunset"][-5:]}, [])
        return pages

    # running

    def whatsapp_state(self):
        try:
            return self.whatsapp.state(time.time())
        except (sqlite3.Error, ValueError) as error:
            return "problem", f"its file can't be read ({type(error).__name__})"

    def connected(self):
        """{file: "on", "off" or what's wrong}, for the page. Asks nothing of the sources."""
        def state(source, ready):
            said = self.said.get(source, "")
            return said.removeprefix("not working: ") if ready and said.startswith("not working") \
                else "on" if ready else "off"

        linked, problem = self.whatsapp_state()
        kinds = set()
        try:
            with closing(open_readonly(self.diary.root / ".aboleth", "collected.db")) as db:
                kinds = {row[0] for row in db.execute("SELECT DISTINCT kind FROM events")}
                if db.execute("SELECT 1 FROM pulse LIMIT 1").fetchone():
                    kinds.add("pulse")
        except (NotReady, sqlite3.Error):
            pass  # nothing collected yet
        sent = {"sleep": {"sleep"}, "health": {"step_count", "step_sample", "resting_heart_rate", "workout"},
                "heart": {"pulse"}, "calendar": {"event"}, "reminders": {"reminder"}}
        return {
            **{name: "on" if self.phone_key and wanted & kinds else "off" for name, wanted in sent.items()},
            "watching": state("Jellyfin", (self.sources / "jellyfin").is_dir()),
            "music": state("Navidrome", (self.sources / "navidrome").is_dir()),
            "games": state("Steam", bool(self.env.get("STEAM_KEY") and self.env.get("STEAM_ID"))),
            "github": state("GitHub", bool(self.env.get("GITHUB_TOKEN"))),
            "files": state("Nextcloud files", self._wants_files()),
            "places": state("Dawarich", bool(self.env.get("DAWARICH_KEY"))),
            "discord": state("Discord", bool(self.discord)),
            "whatsapp": problem or ("off" if linked == "off" else "on"),
            "instagram": "on" if self.instagram.path.is_file() else "off",
            "spending": state("Monzo", self._monzo()),
            "weather": state("Weather", bool(self.diary.location)),
            **({"calendar": state("Nextcloud", True)} if self._nextcloud() else {}),
            **({"reminders": "on"} if self._nextcloud() and "nextcloud task" in kinds else {}),
            **({"reminders": state("Vikunja", True)} if self._vikunja() else {}),
        }

    def _worked(self):
        if self.worked is None:
            with self.lock, closing(self._open()) as db:
                self.worked = self._note(db, "worked", {})
        return self.worked

    def _note_working(self, report):
        worked = {**self._worked(), **{source: time.time() for source, state in report.items() if state.startswith("working")}}
        with self.lock, closing(self._open()) as db, db:
            self._set_note(db, "worked", worked)
        self.worked = worked

    def _without_secrets(self, text):
        for name, value in self.env.items():
            if value and any(word in name for word in ("KEY", "TOKEN", "SECRET", "PASSWORD")):
                text = text.replace(value, "…")
        return text

    def connections(self):
        """[{name, state, at, problem}] for the Settings page: whether each source is on, off, starting or a problem, and
        when it last worked. Asks nothing of the sources, and says nothing of the keys."""
        try:
            worked = self._worked()
            with self.lock, closing(self._open()) as db:
                heard = self._note(db, "phone")
        except sqlite3.Error:
            worked, heard = {}, None
        rows = []

        def add(name, source, ready):
            said, row = self.said.get(source, ""), {"name": name, "state": "off", "at": None, "problem": ""}
            if ready:
                row["at"] = worked.get(source)
                row["state"] = "on" if said.startswith("working") else "problem" if said else "starting"
                if row["state"] == "problem":
                    row["problem"] = self._without_secrets(said.removeprefix("not working: "))
            rows.append(row)
            return row

        rows.append({"name": "iPhone", "state": "off" if not self.phone_key else "on" if heard else "starting",
                     "at": heard if self.phone_key else None, "problem": ""})
        if heard and self.phone_key and time.time() - heard > QUIET:
            rows[-1].update(state="problem", problem="nothing has arrived for a while, so check the Shortcut still runs")
        bank = self.monzo.status()
        monzo = add("Monzo", "Monzo", bank["keys"])
        if bank["keys"] and not (bank["connected"] and bank["approved"]):
            monzo.update(state="problem", problem="approve it in the Monzo app" if bank["connected"] else "not connected yet")
        monzo["link"] = "/monzo"
        add("Navidrome", "Navidrome", (self.sources / "navidrome").is_dir())
        add("Jellyfin", "Jellyfin", (self.sources / "jellyfin").is_dir())
        add("Steam", "Steam", bool(self.env.get("STEAM_KEY") and self.env.get("STEAM_ID")))
        add("Discord", "Discord", bool(self.discord))
        if self.discord:
            rows[-1]["at"] = self.chats.done or None  # it only reads once or twice a day
        linked, problem = self.whatsapp_state()
        rows.append({"name": "WhatsApp", "state": linked, "at": self.whatsapp.seen if linked == "on" else None, "problem": problem})
        add("Dawarich", "Dawarich", bool(self.env.get("DAWARICH_KEY")))
        add("Nextcloud calendars", "Nextcloud", bool(self._nextcloud()))
        add("Nextcloud files", "Nextcloud files", bool(self._wants_files()))
        add("Vikunja", "Vikunja", bool(self._vikunja()))
        add("GitHub", "GitHub", bool(self.env.get("GITHUB_TOKEN")))
        add("Weather", "Weather", bool(self.diary.location))
        return rows

    def check(self):
        """One line on each source, without changing anything."""
        report = {}

        def attempt(label, action):
            try:
                report[label] = action()
            except NotReady as error:
                report[label] = f"not working: {error}"

        def newest(rows):
            return f"working, last played {self.local(rows[-1][0]):%Y-%m-%d %H:%M}" if rows \
                else "working, but there's no history yet"

        for label, read in (
                ("Navidrome", lambda f: navidrome(f, self.env.get("NAVIDROME_USER"), 0)),
                ("Jellyfin", lambda f: jellyfin(f, self.env.get("JELLYFIN_USER"), 0, self.jellyfin_zone))):
            folder = self.sources / label.lower()
            if folder.is_dir():
                attempt(label, lambda: newest(read(folder)))
            else:
                report[label] = "off: no folder in compose.override.yaml"
        if self.env.get("STEAM_KEY") and self.env.get("STEAM_ID"):
            attempt("Steam", lambda: "working, {} games in the last two weeks".format(
                len(steam_games(self.env["STEAM_KEY"], self.env["STEAM_ID"]))))
        else:
            report["Steam"] = "off: no STEAM_KEY and STEAM_ID in .env"
        if self.env.get("GITHUB_TOKEN"):
            def try_github():
                repos = list(github_repos(self.env["GITHUB_TOKEN"]))
                private = [r["full_name"] for r in repos if r["private"]]
                for name in private[:1] or [r["full_name"] for r in repos[:1]]:
                    github(self.env["GITHUB_TOKEN"], f"/repos/{name}/branches")
                return f"working, {len(repos)} repositories, {len(private)} of them private"
            attempt("GitHub", try_github)
        else:
            report["GitHub"] = "off: no GITHUB_TOKEN in .env"
        if self.env.get("DAWARICH_KEY"):
            def try_dawarich():
                months = dawarich_months(*self._dawarich())
                now = time.time()
                recent = [row for row in dawarich_places(*self._dawarich(), now - 7 * 86400, now) if row[0] == "visit"]
                named = sum(1 for row in recent if row[4]["name"])
                return (f"working, {len(months)} months of history, {len(recent)} visits in the last week, "
                        f"{named} of them with a name")
            attempt("Dawarich", try_dawarich)
        else:
            report["Dawarich"] = "off: no DAWARICH_KEY in .env"
        if self._monzo():
            try:
                report["Monzo"] = self.monzo.check()
            except Trouble as error:
                report["Monzo"] = f"not working: {error}"
        else:
            report["Monzo"] = "off: no MONZO_CLIENT_ID and MONZO_CLIENT_SECRET in .env"
        if self.discord:
            # Asks nothing of Discord. The server does that, once or twice a day.
            done, kept = self.chats.done, self.chats.count()
            with closing(self._open()) as db:
                total = db.execute("SELECT count(*) FROM events WHERE kind = 'discord message'").fetchone()[0]
            when = f"last read {self.local(done):%Y-%m-%d %H:%M}" if done \
                else "hasn't finished reading yet; `docker compose logs aboleth` says how it's going"
            until, pace = self.chats.pause()
            if until > time.time():
                when += f", paused until {self.local(until):%H:%M} because Discord asked to slow down"
            if pace > 2:
                when += f", {pace:.1f} seconds between requests"
            report["Discord"] = f"{when}, {total:,} messages from you, {kept:,} kept from everyone"
        else:
            report["Discord"] = "off: no token, which goes in on the Settings page or as DISCORD_TOKEN in .env"
        linked, problem = self.whatsapp_state()
        if linked == "off":
            report["WhatsApp"] = "off: it isn't linked"
        else:
            total, mine, oldest, newest = self.whatsapp.count()
            span = f" from {self.local(oldest):%Y-%m-%d} to {self.local(newest):%Y-%m-%d}" if total else ""
            report["WhatsApp"] = f"{f'not working: {problem}' if problem else 'linked'}, {mine:,} messages from you, {total:,} from everyone{span}"
        try:
            total, mine, oldest, newest = self.instagram.count()
            report["Instagram"] = (f"imported, {mine:,} messages from you, {total:,} from everyone from {self.local(oldest):%Y-%m-%d} to {self.local(newest):%Y-%m-%d}"
                                   if total else "off: no export was added")
        except sqlite3.Error as error:
            report["Instagram"] = f"not working: its file can't be read ({type(error).__name__})"
        nextcloud = self._nextcloud()
        if nextcloud:
            def try_nextcloud():
                calendars, _ = nextcloud.calendars()
                out, unknown = self._leave_out(calendars)
                used = [c["name"] for path, c in calendars.items() if path not in out]
                for path in calendars.keys() - out:
                    if calendars[path]["events"]:
                        nextcloud.events(path, time.time() - 86400, time.time())
                        break
                return "; ".join(filter(None, [
                    f"working, {len(used)} calendars: {', '.join(used)}",
                    out and f"left out: {', '.join(sorted(calendars[path]['name'] for path in out))}",
                    unknown and f"NEXTCLOUD_LEAVE_OUT has {', '.join(unknown)}, which isn't the name of a calendar"]))
            attempt("Nextcloud", try_nextcloud)
            if self._wants_files():
                def try_files():
                    rows, _ = nextcloud._activity(0, 1)
                    return f"working, Nextcloud's history starts {rows[0]['datetime'][:10]}" if rows \
                        else "working, but there's no history yet"
                attempt("Nextcloud files", try_files)
            else:
                report["Nextcloud files"] = "off: NEXTCLOUD_FILES is no in .env"
        else:
            report["Nextcloud"] = "off: needs NEXTCLOUD_URL, NEXTCLOUD_USER and NEXTCLOUD_PASSWORD in .env"
        if self._vikunja():
            attempt("Vikunja", lambda: "working, {} tasks finished in the last week".format(sum(
                1 for task in vikunja_tasks(*self._vikunja(), time.time() - 7 * 86400)
                if task[1] and task[1] >= time.time() - 7 * 86400)))
        else:
            report["Vikunja"] = "off: needs VIKUNJA_URL and VIKUNJA_KEY in .env"
        if self.diary.location:
            attempt("Weather", lambda: self._old_homes() is not None and weather_days(
                self.diary.location, self.zone_name, *[self.local(time.time()).date()] * 2) and "working")
        else:
            report["Weather"] = "off: no ABOLETH_LAT and ABOLETH_LON in .env"
        if self.phone_key:
            with closing(self._open()) as db:
                last = self._note(db, "phone")
            report["Phone"] = (f"working, last heard from {self.local(last):%Y-%m-%d %H:%M}" if last
                               else "ready, but nothing has arrived yet")
        else:
            report["Phone"] = f"off: no ABOLETH_PHONE_KEY of {MIN_KEY} characters or more in .env"
        return report

    def forever(self):
        while True:
            self.wake.clear()
            request = self._ready()  # before the round, so that it has everything Discord sent
            try:
                report = self.run()
            except Exception as error:  # one bad round must never take the diary page down
                report = {"Collecting": f"not working: {type(error).__name__}: {error}"}
            for source, state in report.items():
                state = state.split(",")[0] if state.startswith("working") else state
                if self.said.get(source) != state:
                    print(f"{source}: {state}", flush=True)
            self.said = {s: v.split(",")[0] if v.startswith("working") else v for s, v in report.items()}
            try:
                self._note_working(report)
            except sqlite3.Error:
                pass  # only the Settings page misses it
            if request:
                try:
                    self._answer_with(request, report)
                except (OSError, sqlite3.Error):
                    pass  # whoever is waiting gives up after a while
            self.wake.wait(EVERY)

    def start(self):
        threading.Thread(target=self.forever, daemon=True).start()
        threading.Thread(target=self.listen, daemon=True).start()
        if self.discord:
            self.discord.start()


def main():
    collector = Collector(Diary.from_env(os.environ), os.environ)
    print(f"Times are in {collector.zone_name}.")
    for source, state in collector.check().items():
        print(f"{source}: {state}")


if __name__ == "__main__":
    main()
