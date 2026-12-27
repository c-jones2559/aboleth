#!/usr/bin/env python3
"""Fills in each day's data: music, films, games, code, places, weather, sleep, calendar and reminders.

Every source is optional and gets its own markdown file in the day's folder, never entry.md.
Run this file by itself to check which sources are working. Python standard library only.
"""

import bisect
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from store import Diary, dump_scalar, load_scalar, split_document

EVERY = 600  # seconds between checks
REDO_DAYS = 3  # days looked at again each time, because sleep and plans can arrive late
MIN_KEY = 20
SLOT = 600  # seconds covered by each point of the heart rate graph
FILES = ("sleep", "health", "heart", "music", "watching", "games", "github", "places", "calendar", "reminders",
         "weather")
MONTHS_AT_ONCE = 12  # how much of the location history to look through on each check
UNNAMED = "Unnamed place"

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
    except (OSError, ValueError) as error:
        raise NotReady(f"couldn't reach it ({type(error).__name__})") from None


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
                # What Dawarich calls a place it has no name for.
                data = {"name": "" if place in ("Unknown Location", "Suggested place") else place}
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


def dawarich_months(url, key):
    """Every month with location history, newest first, as "2026-07"."""
    names = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
    try:
        return sorted((f"{int(year['year'])}-{names.index(month[:3].lower()) + 1:02}"
                       for year in dawarich(url, key, "/api/v1/points/tracked_months")
                       for month in year["months"]), reverse=True)
    except (KeyError, ValueError, TypeError, AttributeError):
        raise NotReady("its list of months has changed shape, so aboleth needs updating") from None


def weather_days(location, zone_name):
    names = ("weather_code", "temperature_2m_max", "temperature_2m_min", "precipitation_sum",
             "sunrise", "sunset")
    # Two decimals is about a kilometre: enough for weather, without giving out an address.
    reply = fetch_json("https://api.open-meteo.com/v1/forecast", {
        "latitude": round(location[0], 2), "longitude": round(location[1], 2),
        "daily": ",".join(names), "timezone": zone_name, "past_days": REDO_DAYS, "forecast_days": 1})
    daily = reply.get("daily", {})
    return {day: {name: daily[name][i] for name in names} for i, day in enumerate(daily.get("time", []))}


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
    order = sorted(sources, key=lambda s: ("watch" not in s.lower(), -sum(r[2] for r in sources[s])))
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
    if not spans:  # without a watch, the phone only knows about time in bed
        spans = [(s, e) for s, e, d in rows if d["stage"] == "in bed" and e > s]
    blocks = []
    for start, end in merged(spans, gap=3600):
        inside = [(s, e) for s, e in spans if start <= s < end]
        stages = {}
        for name in ("deep", "core", "rem"):
            stages[name] = sum(e - s for s, e in merged(
                (s, e) for s, e, d in rows if d["stage"] == name and start <= s < end))
        blocks.append((start, end, sum(e - s for s, e in merged(inside)), stages))
    return blocks


# ---------- the collector ----------

class Collector:
    def __init__(self, diary, env):
        self.diary = diary
        self.env = {k: v.strip() for k, v in env.items()}
        self.zone_name, self.zone = self._zone("ABOLETH_TZ", "UTC")
        _, self.jellyfin_zone = self._zone("JELLYFIN_TZ", self.zone_name)
        self.sources = Path(self.env.get("ABOLETH_SOURCES") or "/sources")
        self.phone_key = self.env.get("ABOLETH_PHONE_KEY", "")
        if len(self.phone_key) < MIN_KEY:
            self.phone_key = ""
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.said = {}

    def _zone(self, setting, fallback):
        name = self.env.get(setting) or fallback
        try:
            return name, ZoneInfo(name)
        except (KeyError, ValueError, OSError):
            print(f"{setting}: there's no timezone called {name!r}, using {fallback}", flush=True)
            return fallback, ZoneInfo(fallback)

    # our own notes: things that can't be asked for again, kept out of the way in .aboleth

    def _open(self):
        folder = self.diary.root / ".aboleth"
        folder.mkdir(exist_ok=True)
        db = sqlite3.connect(folder / "collected.db", timeout=10)
        db.executescript("""
            CREATE TABLE IF NOT EXISTS events (kind TEXT, key TEXT, start REAL, end REAL, data TEXT,
                                               PRIMARY KEY (kind, key));
            CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, hash TEXT);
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
        """When the day began: when Chris slept if that's known, otherwise dawn."""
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
        before = sleep_blocks(self._events(db, "sleep"))
        self._store_steps(db, [f for f in found if f[0] == "step_count"])
        # There can be thousands of these, so they get a small table of their own.
        db.executemany("INSERT OR REPLACE INTO pulse VALUES (?, ?)",
                       [(int(start), data["bpm"]) for kind, start, _, data in found if kind == "pulse"])
        for kind, start, end, data in found:
            if kind not in ("step_count", "pulse"):
                name = data.get("title") or data.get("stage") or data.get("source", "")
                self._add(db, kind, f"{start:.0f} {name}", start, end, data)
        after = sleep_blocks(self._events(db, "sleep"))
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
                weather = weather_days(self.diary.location, self.zone_name)
                report["Weather"] = "working"
            except NotReady as error:
                report["Weather"] = f"not working: {error}"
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
        with self.lock, closing(self._open()) as db, db:
            if steam is not None:
                self._save_steam(db, steam)
            for day, data in (weather or {}).items():
                noon = self.midnight(date.fromisoformat(day)) + 43200
                self._add(db, "weather", day, noon, noon, data)
            db.commit()
            for name, collect in (("sleep", self._sleep), ("health", self._health), ("heart", self._heart),
                                  ("music", self._music), ("watching", self._watching),
                                  ("games", self._games), ("github", self._github),
                                  ("places", self._places),
                                  ("calendar", self._calendar),
                                  ("reminders", self._reminders), ("weather", self._weather)):
                source = {"music": "Navidrome", "watching": "Jellyfin"}.get(name)
                if source and not (self.sources / source.lower()).is_dir():
                    continue
                try:
                    self._fill(db, name, collect)
                    if source:
                        report[source] = "working"
                except NotReady as error:
                    report[source] = f"not working: {error}"
                except Exception as error:  # one bad source mustn't stop the others
                    db.rollback()
                    report[source or f"{name}.md"] = f"not working: {type(error).__name__}: {error}"
        return report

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
                self.diary._write(path, page)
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

    def _calendar(self, db, since):
        days = {}
        for start, end, data in self._events(db, "event", since):
            if data["all_day"]:
                day, last = self.local(start).date(), self.local(max(start, end - 1)).date()
                last = min(last, day + timedelta(days=366))
                while day <= last:
                    days.setdefault(day, []).append((0, f"- all day: {data['title']}"))
                    day += timedelta(days=1)
            else:
                days.setdefault(self.day_of(start), []).append(
                    (start, f"- {self.clock(start)} to {self.clock(end)} {data['title']}"))
        return {day: document({"day": day.isoformat(), "source": "Calendar", "events": len(rows)},
                              [line for _, line in sorted(rows)]) for day, rows in days.items()}

    def _reminders(self, db, since):
        return {day: document({"day": day.isoformat(), "source": "Reminders", "finished": len(rows)},
                              [f"- {self.clock(start)} {data['title']}" for start, _, data in rows])
                for day, rows in self._by_day(self._events(db, "reminder", since)).items()}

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

    def connected(self):
        """{file: "on", "off" or what's wrong}, for the page. Asks nothing of the sources."""
        def state(source, ready):
            said = self.said.get(source, "")
            return said.removeprefix("not working: ") if ready and said.startswith("not working") \
                else "on" if ready else "off"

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
            "places": state("Dawarich", bool(self.env.get("DAWARICH_KEY"))),
            "weather": state("Weather", bool(self.diary.location)),
        }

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
        if self.diary.location:
            attempt("Weather", lambda: weather_days(self.diary.location, self.zone_name) and "working")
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
            try:
                report = self.run()
            except Exception as error:  # one bad round must never take the diary page down
                report = {"Collecting": f"not working: {type(error).__name__}: {error}"}
            for source, state in report.items():
                state = state.split(",")[0] if state.startswith("working") else state
                if self.said.get(source) != state:
                    print(f"{source}: {state}", flush=True)
            self.said = {s: v.split(",")[0] if v.startswith("working") else v for s, v in report.items()}
            self.wake.wait(EVERY)

    def start(self):
        threading.Thread(target=self.forever, daemon=True).start()


def main():
    collector = Collector(Diary.from_env(os.environ), os.environ)
    print(f"Times are in {collector.zone_name}.")
    for source, state in collector.check().items():
        print(f"{source}: {state}")


if __name__ == "__main__":
    main()
