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
GOALS = "goals"  # the group in activities.md that is ticked daily and keeps streaks

DEFAULT_ACTIVITIES = """\
# Activities

The things you can tap on the diary page. Edit this file or use the page.
An emoji at the start of a line becomes the icon. A ### heading makes a smaller group inside a
group. After a name, (aka Al, Lex) adds other names for it and (hidden) keeps it off the page.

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

## Goals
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


# What can follow a name in activities.md, in any order:
#   (aka Al, Lex)              other names for the same thing
#   (hidden)                   kept in the catalogue but off the page
#   [12 days to 2026-01-14]    goals only: a streak brought from another app
_NOTE = re.compile(r"\s*(?:\((hidden)\)|\(aka ([^()]*)\)|\[(\d+) days? to (\d{4}-\d\d-\d\d)\])\s*$")
_ITEM_LINE = re.compile(r"\s*[-*]\s+\S")


def parse_item(line):
    label = line.strip()[1:].strip()
    item = {"icon": "", "name": "", "aliases": [], "hidden": False, "carried": None}
    while match := _NOTE.search(label):
        if not label[:match.start()].strip():
            break
        label = label[:match.start()]
        if match[1]:
            item["hidden"] = True
        elif match[2] is not None:
            item["aliases"] = [a.strip() for a in match[2].split(",") if a.strip()]
        else:
            item["carried"] = f"{match[3]} days to {match[4]}"
    head, _, tail = label.partition(" ")
    if tail and ord(max(head)) > 0x2000 and not any(c.isalpha() for c in head):
        item["icon"], label = head, tail
    item["name"] = label.strip()
    return item


def format_item(item):
    parts = ["-", item["icon"], item["name"]]
    if item["aliases"]:
        parts.append(f"(aka {', '.join(item['aliases'])})")
    if item["hidden"]:
        parts.append("(hidden)")
    if item["carried"]:
        parts.append(f"[{item['carried']}]")
    return " ".join(part for part in parts if part)


def resolver(items):
    """A function that swaps aliases for the real names in a list, dropping repeats."""
    names = {item["name"] for item in items}
    table = {}
    for item in items:
        for alias in item["aliases"]:
            table.setdefault(alias.lower(), item["name"])
    table.update((name.lower(), name) for name in names)
    return lambda found: list(dict.fromkeys(
        name if name in names else table.get(name.lower(), name) for name in found))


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

    def groups(self):
        return self._read_groups(self._activity_lines())

    @staticmethod
    def _read_groups(lines):
        """`## ` headings are groups, and `### ` headings divide a group into sections."""
        groups, section = [], ""
        for line in lines:
            if line.startswith("## "):
                name, section = line[3:].strip(), ""
                key = group_key(name)
                groups.append({"name": name, "key": key, "sections": [], "items": []})
            elif not groups:
                continue
            elif line.startswith("### "):
                section = line[4:].strip()
                if section and section not in groups[-1]["sections"]:
                    groups[-1]["sections"].append(section)
            elif _ITEM_LINE.match(line):
                groups[-1]["items"].append({**parse_item(line), "section": section})
        return [g for g in groups if g["key"] and g["key"] not in RESERVED]

    @staticmethod
    def _bounds(lines, key):
        start = next((i for i, line in enumerate(lines)
                      if line.startswith("## ") and group_key(line[3:]) == key), None)
        if start is None:
            return None, None
        return start, next((i for i in range(start + 1, len(lines))
                            if lines[i].startswith("## ")), len(lines))

    def _insert(self, lines, key, section, text):
        """Put an item at the end of a section, or of the part above the sections."""
        start, end = self._bounds(lines, key)
        if start is None:
            raise ValueError("That group no longer exists.")
        if section:
            start = next((i for i in range(start + 1, end)
                          if lines[i].startswith("### ") and lines[i][4:].strip() == section), None)
            if start is None:
                raise ValueError("That section no longer exists.")
        end = next((i for i in range(start + 1, end) if lines[i].startswith("### ")), end)
        last = max((i for i in range(start + 1, end) if _ITEM_LINE.match(lines[i])), default=start)
        lines.insert(last + 1, text)

    @staticmethod
    def _check_free(items, wanted, but=None):
        """Two things in one group can't answer to the same name."""
        for item in items:
            taken = {n.lower() for n in (item["name"], *item["aliases"])}
            clash = next((n for n in wanted if n.lower() in taken), None)
            if clash and item["name"] != but:
                raise ValueError(f"{clash} is already used by {item['name']}.")

    def edit_activities(self, op, group, label="", section="", item=None):
        group, label, section = (" ".join(str(v).split()) for v in (group, label, section))
        key = group_key(group)
        if not key or key in RESERVED:
            raise ValueError("That group name can't be used.")
        lines = self._activity_lines()
        start, end = self._bounds(lines, key)
        if start is None and (op == "add_group" or (op == "add" and key == GOALS)):
            while lines and not lines[-1].strip():
                lines.pop()
            start = len(lines) + 1
            lines += ["", f"## {group}", ""]
            end = len(lines)
        if start is None:
            raise ValueError("That group no longer exists.")
        items = next(g["items"] for g in self._read_groups(lines) if g["key"] == key)
        rows = {parse_item(lines[i])["name"]: i
                for i in range(start + 1, end) if _ITEM_LINE.match(lines[i])}

        if op == "add":
            name = parse_item(f"- {label}")["name"]
            if not name:
                raise ValueError("Type a name first.")
            if resolver(items)([name])[0] not in rows:
                self._insert(lines, key, section, f"- {label}")
        elif op == "remove":
            if label in rows:
                del lines[rows[label]]
        elif op == "update":
            if label not in rows:
                raise ValueError("That's no longer on the list.")
            self._update(lines, key, rows[label], item)
        elif op == "add_section":
            sections = {lines[i][4:].strip().lower() for i in range(start, end)
                        if lines[i].startswith("### ")}
            if not section:
                raise ValueError("Type a name first.")
            if section.lower() not in sections:
                while end > start + 1 and not lines[end - 1].strip():
                    end -= 1
                lines[end:end] = ["", f"### {section}"]
        elif op == "remove_section":
            if any(i["section"] == section for i in items):
                raise ValueError("Move the things in it first.")
            lines[start:end] = [line for line in lines[start:end]
                                if not (line.startswith("### ") and line[4:].strip() == section)]
        elif op == "remove_group":
            if items:
                raise ValueError("Remove the activities in it first.")
            lines[start:end] = [line for line in lines[start + 1:end] if not line.startswith("### ")]
        elif op != "add_group":
            raise ValueError("Unknown change.")
        self._write(self.activities_path, "\n".join(lines))

    def _update(self, lines, key, row, change):
        old = parse_item(lines[row])
        name, icon, section = (" ".join(change[k].split()) for k in ("name", "icon", "section"))
        aliases = [" ".join(a.split()) for a in change["aliases"]]
        if name.lower() != old["name"].lower():
            aliases.append(old["name"])  # so days that used the old name still match
        unique = {a.lower(): a for a in aliases if a and a.lower() != name.lower()}
        new = {**old, "name": name, "icon": icon, "aliases": list(unique.values()),
               "hidden": bool(change["hidden"])}
        text = format_item(new)
        if not name or parse_item(text) != new:
            raise ValueError("Icons have to be an emoji, and names can't end in brackets or have commas in aliases.")
        target = group_key(change["group"])
        groups = {g["key"]: g for g in self._read_groups(lines)}
        if target not in groups:
            raise ValueError("That group no longer exists.")
        self._check_free(groups[target]["items"], [name, *new["aliases"]],
                         but=old["name"] if target == key else None)
        here = next(i["section"] for i in groups[key]["items"] if i["name"] == old["name"])
        if (target, section) == (key, here):
            lines[row] = text
        else:
            del lines[row]
            self._insert(lines, target, section, text)

    # everything else in a day's folder

    def facts(self, day):
        """What was collected for a day: [{name, fields, lines}], one for each file."""
        found = []
        for path in sorted(self.folder(day).glob("*.md")):
            if path.name.startswith(".") or path.stem in ("entry", "day"):
                continue
            try:
                fields, body = split_document(path.read_text(encoding="utf-8", errors="replace"))
            except FileNotFoundError:
                continue  # the collector took it away just now
            lines = (re.sub(r"^([-*]|#+)\s+", "", line.strip()) for line in body.split("\n"))
            found.append({
                "name": path.stem,
                "fields": {key: load_scalar(raw[0].split(":", 1)[1]) for key, raw in fields.items() if key},
                "lines": [line for line in lines if line],
            })
        return found

    # goals

    def _names(self, path, key, resolve):
        """What one entry lists under a key, with aliases resolved."""
        try:
            fields = split_document(path.read_text(encoding="utf-8"))[0]
        except FileNotFoundError:
            return []
        return resolve(load_list(fields[key])) if key in fields else []

    def streaks(self, day):
        """For each goal, how many days in a row it was done, up to the day before this one."""
        goals = [item for g in self.groups() if g["key"] == GOALS for item in g["items"]]
        resolve = resolver(goals)
        counts = {goal["name"]: 0 for goal in goals}
        carried = {}
        for goal in goals:
            if goal["carried"]:
                length, until = goal["carried"].split(" days to ")
                try:
                    carried[goal["name"]] = int(length), date.fromisoformat(until)
                except ValueError:
                    pass  # not a real date
        running = set(counts)
        while running and day > date.min:
            day -= timedelta(days=1)
            for name in running & carried.keys():
                length, until = carried[name]
                left = length - (until - day).days
                if day <= until and left > 0:
                    counts[name] += left
                    running.discard(name)
            if running:
                running &= set(self._names(self.folder(day) / "entry.md", GOALS, resolve))
            for name in running:
                counts[name] += 1
        return counts

    def catalogue(self, key):
        """How many days each thing in a group appears on, and the last of them."""
        resolve = resolver([i for g in self.groups() if g["key"] == key for i in g["items"]])
        seen = {}
        for path in sorted(self.root.glob("[0-9][0-9][0-9][0-9]/[0-9][0-9]/[0-9][0-9]/entry.md")):
            for name in self._names(path, key, resolve):
                days = seen.get(name, {"days": 0})["days"] + 1
                seen[name] = {"days": days, "last": "-".join(path.parts[-4:-1])}
        return seen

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
            "activities": {g["key"]: resolver(g["items"])(load_list(fields[g["key"]]))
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
        written = entry.get("written") or current["written"] or stamp
        if written != current["written"]:
            written = f"{datetime.strptime(written, '%Y-%m-%d %H:%M'):%Y-%m-%d %H:%M}"
        out = [f"day: {day.isoformat()}", f"written: {written}",
               f"updated: {stamp}"]
        if rating:
            is_number = re.fullmatch(r"\d+(\.\d+)?", rating)
            out.append(f"rating: {rating if is_number else dump_scalar(rating)}")
        if entry["song"].strip():
            out.append(f"song: {dump_scalar(entry['song'])}")
        groups = self.groups()
        keys = [g["key"] for g in groups]
        for group in groups:
            key = group["key"]
            # A page opened before this group existed doesn't know about it: leave it alone.
            values = resolver(group["items"])(activities.get(key, current["activities"].get(key, [])))
            if values:
                out.append(f"{key}: {dump_list(values)}")
        for key, raw in old.items():
            if key not in RESERVED and key not in keys:
                out += raw
        self._write(path, "---\n" + "\n".join(out) + "\n---\n\n" + body + "\n")
        return self.read(day)
