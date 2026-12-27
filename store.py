"""Reading and writing the diary folder. Everything on disk is plain markdown."""

import hashlib
import json
import math
import os
import re
import tempfile
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

RESERVED = {"day", "written", "updated", "rating", "song"}
FALLBACK_DAWN = time(6, 0)

DEFAULT_ACTIVITIES = """\
# Activities

The things you can tap on the diary page. Edit this file or use the page.
An emoji at the start of a line becomes the icon.

## People

## Games

## Activities
- 🚶 walk
- 🎸 music
- 🎬 film
- 🍳 cooking
- 🧹 cleaning
- 🛒 shopping
- 💼 work
- 🛋️ rest
"""


class Conflict(Exception):
    """The file changed since the page loaded it."""


# ---------- front matter ----------

_PLAIN = re.compile(r"[^\W\d_][\w '&+./!?<>()-]*")
_WORDS = {"true", "false", "yes", "no", "on", "off", "null", "y", "n"}


def dump_scalar(value):
    value = " ".join(str(value).split())
    if _PLAIN.fullmatch(value) and value.lower() not in _WORDS:
        return value
    return json.dumps(value, ensure_ascii=False)


def dump_list(values):
    return "[" + ", ".join(dump_scalar(v) for v in values) + "]"


def load_scalar(text):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] == '"':
        try:
            return str(json.loads(text))
        except ValueError:
            return text[1:-1]
    if len(text) >= 2 and text[0] == text[-1] == "'":
        return text[1:-1].replace("''", "'")
    return text


_ITEM = re.compile(r'''\s*("(?:\\.|[^"\\])*"|'(?:''|[^'])*'|[^,]*)\s*(?:,|$)''')


def load_list(raw_lines):
    """Accepts `key: [a, b]`, a block list of `- a` lines, or one bare value."""
    inline = raw_lines[0].split(":", 1)[1].strip()
    rest = [line.strip() for line in raw_lines[1:] if line.strip()]
    if inline.startswith("["):
        joined = " ".join([inline, *rest]).strip()
        inner = joined[1:-1] if joined.endswith("]") else joined[1:]
        items, pos = [], 0
        while pos < len(inner):
            match = _ITEM.match(inner, pos)
            if not match:
                items.append(inner[pos:])
                break
            items.append(match.group(1))
            pos = match.end()
    elif inline:
        items = [inline]
    else:
        items = [line[1:] for line in rest if line.startswith("-")]
    return [v for v in map(load_scalar, items) if v]


def split_document(text):
    """Return ({key: raw lines}, body). Raw lines let unknown keys survive a save."""
    lines = text.split("\n")
    if lines[0].strip() != "---":
        return {}, text.strip("\n")
    for end in range(1, len(lines)):
        if lines[end].strip() == "---":
            break
    else:
        return {}, text.strip("\n")
    fields, current = {}, ""
    for line in lines[1:end]:
        match = re.match(r"([^\s#:-][^:]*):(?:\s|$)", line)
        if match:
            current = match.group(1).strip()
        fields.setdefault(current, []).append(line)
    return fields, "\n".join(lines[end + 1:]).strip("\n")


def group_key(name):
    return re.sub(r"\W+", "_", name.lower()).strip("_")


# ---------- dawn ----------

def civil_dawn(day, lat, lon):
    """UTC time the sun reaches 6 degrees below the horizon, or None if it never does."""
    n = day.toordinal() - date(2000, 1, 1).toordinal()
    noon = n - lon / 360
    anomaly = math.radians((357.5291 + 0.98560028 * noon) % 360)
    centre = (1.9148 * math.sin(anomaly) + 0.02 * math.sin(2 * anomaly)
              + 0.0003 * math.sin(3 * anomaly))
    ecliptic = math.radians((math.degrees(anomaly) + centre + 282.9372) % 360)
    transit = noon + 0.0053 * math.sin(anomaly) - 0.0069 * math.sin(2 * ecliptic)
    declination = math.asin(math.sin(ecliptic) * math.sin(math.radians(23.44)))
    phi = math.radians(lat)
    cos_hour = ((math.sin(math.radians(-6)) - math.sin(phi) * math.sin(declination))
                / (math.cos(phi) * math.cos(declination)))
    if not -1 <= cos_hour <= 1:
        return None
    rise = transit - math.degrees(math.acos(cos_hour)) / 360
    return datetime(2000, 1, 1, 12, tzinfo=timezone.utc) + timedelta(days=rise)


# ---------- the diary ----------

class Diary:
    def __init__(self, root, location=None):
        self.root = Path(root)
        self.location = location
        self.root.mkdir(parents=True, exist_ok=True)
        self.activities_path = self.root / "activities.md"
        if not self.activities_path.exists():
            self._write(self.activities_path, DEFAULT_ACTIVITIES)

    @classmethod
    def from_env(cls, env):
        lat, lon = env.get("ABOLETH_LAT"), env.get("ABOLETH_LON")
        location = (float(lat), float(lon)) if lat and lon else None
        return cls(env.get("ABOLETH_DIARY") or Path(__file__).parent / "diary", location)

    def folder(self, day):
        return self.root / f"{day:%Y}" / f"{day:%m}" / f"{day:%d}"

    @staticmethod
    def _write(path, text):
        """Write to a temporary file then swap it in, so a crash can't leave half an entry."""
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".saving-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temp, 0o644)
            os.replace(temp, path)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise

    # which day is it?

    def dawn(self, day, zone):
        dawn = civil_dawn(day, *self.location) if self.location else None
        dawn = dawn and dawn.astimezone(zone)
        if not dawn or dawn.date() != day:
            dawn = datetime.combine(day, FALLBACK_DAWN, zone)
        return dawn

    def now(self, moment):
        """A new day starts when the writer sleeps, or at dawn if they haven't."""
        calendar = moment.date()
        dawn = self.dawn(calendar, moment.tzinfo)
        before_dawn = moment < dawn
        slept = (self.folder(calendar) / "day.md").exists()
        still_up = before_dawn and not slept
        return {
            "day": (calendar - timedelta(days=1) if still_up else calendar).isoformat(),
            "calendar": calendar.isoformat(),
            "before_dawn": before_dawn,
            "slept": slept,
            "dawn": f"{dawn:%H:%M}",
        }

    def set_slept(self, moment, slept):
        path = self.folder(moment.date()) / "day.md"
        if slept:
            if not path.exists():
                self.start_day(moment.date(), moment)
        else:
            path.unlink(missing_ok=True)

    def start_day(self, day, slept_at):
        self._write(self.folder(day) / "day.md",
                    f"---\nstarted: {slept_at:%Y-%m-%d %H:%M}\nreason: slept\n---\n")

    # activities

    def _activity_lines(self):
        return self.activities_path.read_text(encoding="utf-8").split("\n")

    @staticmethod
    def _parse_activity(line):
        label = line.strip()[1:].strip()
        head, _, tail = label.partition(" ")
        if tail and ord(max(head)) > 0x2000 and not any(c.isalpha() for c in head):
            return {"icon": head, "name": tail.strip()}
        return {"icon": "", "name": label}

    def groups(self):
        groups = []
        for line in self._activity_lines():
            if line.startswith("## "):
                name = line[3:].strip()
                key = group_key(name)
                if key and key not in RESERVED:
                    groups.append({"name": name, "key": key, "items": []})
            elif re.match(r"\s*[-*]\s+\S", line) and groups:
                groups[-1]["items"].append(self._parse_activity(line))
        return groups

    def edit_activities(self, op, group, label=""):
        group, label = (" ".join(str(v).split()) for v in (group, label))
        key = group_key(group)
        if not key or key in RESERVED:
            raise ValueError("That group name can't be used.")
        lines = self._activity_lines()
        start = next((i for i, line in enumerate(lines)
                      if line.startswith("## ") and group_key(line[3:]) == key), None)
        if op == "add_group":
            if start is None:
                while lines and not lines[-1].strip():
                    lines.pop()
                lines += ["", f"## {group}", ""]
        else:
            if start is None:
                raise ValueError("That group no longer exists.")
            end = next((i for i in range(start + 1, len(lines))
                        if lines[i].startswith("## ")), len(lines))
            items = {self._parse_activity(lines[i])["name"].lower(): i
                     for i in range(start + 1, end)
                     if re.match(r"\s*[-*]\s+\S", lines[i])}
            if op == "add":
                name = self._parse_activity(f"- {label}")["name"]
                if not name:
                    raise ValueError("Type a name first.")
                if name.lower() not in items:
                    lines.insert(max(items.values(), default=start) + 1, f"- {label}")
            elif op == "remove":
                if label.lower() in items:
                    del lines[items[label.lower()]]
            elif op == "remove_group":
                if items:
                    raise ValueError("Remove the activities in it first.")
                del lines[start]
            else:
                raise ValueError("Unknown change.")
        self._write(self.activities_path, "\n".join(lines))

    # entries

    def read(self, day):
        path = self.folder(day) / "entry.md"
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {"day": day.isoformat(), "version": "", "rating": "", "song": "",
                    "text": "", "activities": {}, "written": ""}
        fields, body = split_document(text)

        def scalar(key):
            return load_scalar(fields[key][0].split(":", 1)[1]) if key in fields else ""

        return {
            "day": day.isoformat(),
            "version": hashlib.sha256(text.encode()).hexdigest()[:16],
            "rating": scalar("rating"),
            "song": scalar("song"),
            "written": scalar("written"),
            "text": body,
            "activities": {g["key"]: load_list(fields[g["key"]])
                           for g in self.groups() if g["key"] in fields},
        }

    def save(self, day, entry, moment):
        path = self.folder(day) / "entry.md"
        current = self.read(day)
        if entry["version"] != current["version"]:
            raise Conflict
        old = split_document(path.read_text(encoding="utf-8"))[0] if current["version"] else {}

        rating = entry["rating"].strip()
        activities = entry["activities"]
        body = entry["text"].replace("\r\n", "\n").strip("\n")
        if not current["version"] and not (
                rating or entry["song"].strip() or body.strip() or any(activities.values())):
            return current

        stamp = f"{moment:%Y-%m-%d %H:%M}"
        out = [f"day: {day.isoformat()}", f"written: {current['written'] or stamp}",
               f"updated: {stamp}"]
        if rating:
            is_number = re.fullmatch(r"\d+(\.\d+)?", rating)
            out.append(f"rating: {rating if is_number else dump_scalar(rating)}")
        if entry["song"].strip():
            out.append(f"song: {dump_scalar(entry['song'])}")
        keys = [g["key"] for g in self.groups()]
        for key in keys:
            # A page opened before this group existed doesn't know about it: leave it alone.
            values = activities.get(key, current["activities"].get(key, []))
            if values:
                out.append(f"{key}: {dump_list(values)}")
        for key, raw in old.items():
            if key not in RESERVED and key not in keys:
                out += raw
        self._write(path, "---\n" + "\n".join(out) + "\n---\n\n" + body + "\n")
        return self.read(day)
