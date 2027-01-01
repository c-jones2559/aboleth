"""Reading and writing the diary folder. Everything on disk is plain markdown."""

import copy
import hashlib
import json
import math
import os
import re
import tempfile
from datetime import date, datetime, time, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path

RESERVED = {"day", "written", "updated", "rating", "song"}
FALLBACK_DAWN = time(6, 0)
MEMORY_LENGTH = 200  # letters of an old entry shown on its anniversary, more than a line holds
GOALS = "goals"  # the group in activities.md that is ticked daily and keeps streaks
LATEST = 3  # how many of the last days something was picked the page needs, see REGULAR_DAYS in rules.js
LISTS = ("people", "games")  # groups with a section of their own on the page, and a list to search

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


NOTE_LENGTH = 5_000  # letters in one note on something that was collected
KEEP_EDITS = 24 * 60 * 60  # seconds that the words an edit replaced are kept for


# ---------- front matter ----------

_PLAIN = re.compile(r"[^\W\d_][\w '&+./!?<>()-]*")
_WORDS = {"true", "false", "yes", "no", "on", "off", "null", "y", "n"}


def listed(names):
    """Some names in a sentence, such as "a, b and c"."""
    return ", ".join(names[:-1]) + (" and " if len(names) > 1 else "") + names[-1] if names else ""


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


def parse_heading(text):
    """A group's name and its old names: "Fun (aka Hobbies)"."""
    parsed = parse_item(f"- {text}")
    name = f"{parsed['icon']} {parsed['name']}".strip()
    return name, parsed["aliases"]


def format_heading(name, aliases):
    return f"## {name} (aka {', '.join(aliases)})" if aliases else f"## {name}"


def settler(groups):
    """A function that files what an entry ticked under today's lists.

    Renamed things and groups have their old names as aliases, and something no longer in its
    group is looked for in the others. settle() in static/rules.js is the same."""
    homes = {alias: g for g in reversed(groups) for alias in g["aliases"]}
    homes.update((g["key"], g) for g in groups)
    resolvers = {g["key"]: resolver(g["items"]) for g in groups}
    names = {g["key"]: {i["name"] for i in g["items"]} for g in groups}

    def settle(activities):
        settled = {}
        for key, found in activities.items():
            group = homes.get(key)
            if not group:
                continue
            for name in resolvers[group["key"]](found):
                home = group["key"]
                if name not in names[home] and home != GOALS:
                    others = [(k, resolve([name])[0]) for k, resolve in resolvers.items() if k not in (home, GOALS)]
                    others = [(k, real) for k, real in others if real in names[k]]
                    if len(others) == 1:
                        home, name = others[0]
                if name not in settled.setdefault(home, []):
                    settled[home].append(name)
        return settled

    settle.keys = homes.keys()
    return settle


def is_list(group):
    """Whether a group is the people or the games, whatever it has been renamed to."""
    return any(key in LISTS for key in (group["key"], *group["aliases"]))


def split_blocks(lines, mark):
    """What comes before the first heading, then a block of lines for each heading."""
    blocks = [[]]
    for line in lines:
        if line.startswith(mark):
            blocks.append([])
        blocks[-1].append(line)
    return blocks


def join_blocks(blocks):
    """Put blocks back together with one blank line between them."""
    out = []
    for block in blocks:
        text = "\n".join(block).strip("\n")
        if text:
            out += [*([""] if out else []), *text.split("\n")]
    return out


def group_key(name):
    return re.sub(r"\W+", "_", name.lower()).strip("_")


# ---------- summaries ----------

# ---------- notes on what was collected ----------

def read_annotations(text):
    """(front matter, anything before the first line with a note, [{source, item, text}]) from annotations.md."""
    fields, body = split_document(text)
    notes, loose, source = [], [], ""
    note = None
    for line in body.split("\n"):
        if line.startswith("## "):
            source, note = line[3:].strip(), None
        elif line.startswith("- ") and source:
            note = {"source": source, "item": line[2:].strip(), "text": []}
            notes.append(note)
        elif note:
            note["text"].append(re.sub(r"^\s*(> ?)?", "", line).rstrip())
        elif line.strip():
            loose.append(line)
    for note in notes:
        note["text"] = "\n".join(note["text"]).strip()
    return [line for raw in fields.values() for line in raw], loose, notes


def write_annotations(head, loose, notes):
    parts = ["---\n" + "\n".join(head) + "\n---"]
    if loose:
        parts.append("\n".join(loose))
    for source in dict.fromkeys(note["source"] for note in notes):
        items = ["\n".join([f"- {note['item']}", *(f"  > {line}".rstrip() for line in note["text"].split("\n"))])
                 for note in notes if note["source"] == source]
        parts.append(f"## {source}\n\n" + "\n".join(items))
    return "\n\n".join(parts) + "\n"


def _parts(line):
    """When a line started, and what it's about without the length or count that can still go up."""
    time, rest = re.fullmatch(r"(\d\d:\d\d(?= ))?(?: to \d\d:\d\d)?,? ?(.*)", line).groups()
    return time, re.sub(r"(: \d+ messages?| \([^()]*\))$", "", rest)


def find_line(item, lines):
    """The line that a note was put on, as it is now, or None if it's gone.

    Collected lines get written again: a payment settles for more, or a chat goes on for longer."""
    if item in lines:
        return item
    time, about = _parts(item)
    alike = {line: SequenceMatcher(None, item, line).ratio() for line in lines if time and _parts(line)[0] == time}
    if alike and max(alike.values()) >= 0.6:
        return max(alike, key=alike.get)
    same = [line for line in lines if _parts(line)[1] == about]
    return same[0] if len(same) == 1 else None


def summary_key(span, day):
    """What a day's, week's, month's or year's summary is called, such as week/2026-W53."""
    year, week, _ = day.isocalendar()
    return f"{span}/" + {"day": f"{day}", "week": f"{year:04}-W{week:02}",
                         "month": f"{day:%Y-%m}", "year": f"{day:%Y}"}[span]


def read_summary(text):
    """A summary's title, its paragraphs, and the points under them as [name, text].

    A paragraph that starts with ### is a heading."""
    fields, body = split_document(text)
    head = {key: load_scalar(raw[0].split(":", 1)[1]) for key, raw in fields.items() if key}
    paragraphs, points = [], []
    for block in re.split(r"\n\s*\n", body.strip()):
        for part in re.split(r"\n(?=[-*] )", block):  # lines can be wrapped by hand
            line = " ".join(part.split())
            point = re.fullmatch(r"[-*] (?:\*\*(.+?):?\*\*:? ?)?(.*)", line)
            if point:
                points.append([point[1] or "", point[2]])
            elif line:
                paragraphs.append(line)
    return {"title": head.get("title", ""), "model": head.get("model", ""), "written": head.get("written", ""),
            "declined": bool(head.get("declined")), "paragraphs": paragraphs, "points": points}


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
        self.left_out = frozenset()  # see without()
        self.kept_ticks = {}  # entry.md path -> (what the file looked like, the lists in it)
        self.root.mkdir(parents=True, exist_ok=True)
        self.activities_path = self.root / "activities.md"
        if not self.activities_path.exists():
            self._write(self.activities_path, DEFAULT_ACTIVITIES)

    @classmethod
    def from_env(cls, env):
        lat, lon = env.get("ABOLETH_LAT"), env.get("ABOLETH_LON")
        location = (float(lat), float(lon)) if lat and lon else None
        return cls(env.get("ABOLETH_DIARY") or Path(__file__).parent / "diary", location)

    def without(self, names):
        """The same diary, but facts() and annotations() leave out these files and any notes on them.

        With "annotations" there are no notes at all."""
        view = copy.copy(self)
        view.left_out = frozenset(names)
        return view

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
                (name, aliases), section = parse_heading(line[3:]), ""
                key = group_key(name)
                groups.append({"name": name, "key": key, "sections": [], "items": [],
                               "aliases": [k for k in map(group_key, aliases) if k and k not in RESERVED]})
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
                      if line.startswith("## ") and group_key(parse_heading(line[3:])[0]) == key), None)
        if start is None:
            return None, None
        return start, next((i for i in range(start + 1, len(lines))
                            if lines[i].startswith("## ")), len(lines))

    def _insert(self, lines, key, section, text, before=""):
        """Put an item before another one, or else at the end of a section, or of the part above them."""
        start, end = self._bounds(lines, key)
        if start is None:
            raise ValueError("That group no longer exists.")
        if section:
            start = next((i for i in range(start + 1, end)
                          if lines[i].startswith("### ") and lines[i][4:].strip() == section), None)
            if start is None:
                raise ValueError("That section no longer exists.")
        end = next((i for i in range(start + 1, end) if lines[i].startswith("### ")), end)
        rows = [i for i in range(start + 1, end) if _ITEM_LINE.match(lines[i])]
        spot = next((i for i in rows if parse_item(lines[i])["name"] == before), None)
        lines.insert(max(rows, default=start) + 1 if spot is None else spot, text)

    @staticmethod
    def _check_free(items, wanted, but=None):
        """Two things in one group can't answer to the same name."""
        for item in items:
            taken = {n.lower() for n in (item["name"], *item["aliases"])}
            clash = next((n for n in wanted if n.lower() in taken), None)
            if clash and item["name"] != but:
                if clash.lower() == item["name"].lower():
                    raise ValueError(f"{item['name']} is already in that group.")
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
        elif op == "hide":
            if label not in rows:
                raise ValueError("That's no longer on the list.")
            lines[rows[label]] = format_item({**parse_item(lines[rows[label]]), "hidden": bool(item["hidden"])})
        elif op == "move":
            if label not in rows:
                raise ValueError("That's no longer on the list.")
            text, target = lines[rows[label]], group_key(item["group"])
            if target != key:
                self._check_move(lines, key, target, [i for i in items if i["name"] == label])
            del lines[rows[label]]
            self._insert(lines, target, item["section"], text, item["before"])
        elif op in ("rename_group", "move_group", "nest_group"):
            lines = getattr(self, f"_{op}")(lines, key, section, item)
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

    def _check_move(self, lines, key, target, items):
        groups = {g["key"]: g for g in self._read_groups(lines)}
        if target not in groups:
            raise ValueError("That group no longer exists.")
        if GOALS in (key, target):
            raise ValueError("Goals can't be mixed with activities.")
        for item in items:
            self._check_free(groups[target]["items"], [item["name"], *item["aliases"]])

    @staticmethod
    def _find_block(blocks, mark, wanted):
        for i, block in enumerate(blocks):
            if block and block[0].startswith(mark):
                text = block[0][len(mark):].strip()
                if (text if mark == "### " else group_key(parse_heading(text)[0])) == wanted:
                    return i
        raise ValueError("That group no longer exists.")

    def _rename_group(self, lines, key, section, change):
        name = " ".join(change["name"].split())
        blocks = split_blocks(lines, "## ")
        block = blocks[self._find_block(blocks, "## ", key)]
        groups = {g["key"]: g for g in self._read_groups(lines)}
        if not name:
            raise ValueError("Type a name first.")
        if section:
            if any(s.lower() == name.lower() != section.lower() for s in groups[key]["sections"]):
                raise ValueError(f"There's already a group called {name} there.")
            block[block.index(next(li for li in block if li.startswith("### ") and li[4:].strip() == section))] = f"### {name}"
            return [li for b in blocks for li in b]
        old, aliases = parse_heading(block[0][3:])
        new = group_key(name)
        if key == GOALS or new == GOALS:
            raise ValueError("Goals has to keep its name, because it works differently.")
        if not new or new in RESERVED or parse_heading(name) != (name, []):
            raise ValueError("That group name can't be used.")
        if any(new in (k, *g["aliases"]) for k, g in groups.items() if k != key):
            raise ValueError(f"There's already a group called {name}, or one that used to be.")
        if new != key:
            aliases = [a for a in aliases if group_key(a) != new] + [old]  # so earlier days still match
        block[0] = format_heading(name, aliases)
        return [li for b in blocks for li in b]

    def _move_group(self, lines, key, section, change):
        blocks = split_blocks(lines, "## ")
        i = self._find_block(blocks, "## ", key)
        step = 1 if change["by"] > 0 else -1
        if section:
            parts = split_blocks(blocks[i], "### ")
            j = self._find_block(parts, "### ", section)
            if 1 <= j + step < len(parts):
                parts[j], parts[j + step] = parts[j + step], parts[j]
            blocks[i] = join_blocks(parts)
        else:
            # Goals, people and games have a place of their own, wherever they are in the file.
            apart = {GOALS, *(g["key"] for g in self._read_groups(lines) if is_list(g))}
            spots = [n for n, b in enumerate(blocks) if b and b[0].startswith("## ")
                     and group_key(parse_heading(b[0][3:])[0]) not in (*apart, "", *RESERVED)]
            j = spots.index(i) + step if i in spots else -1
            if 0 <= j < len(spots):
                blocks[i], blocks[spots[j]] = blocks[spots[j]], blocks[i]
        return [*join_blocks(blocks), ""]

    def _nest_group(self, lines, key, section, change):
        """Put a group inside another one, or a section in another group or on its own."""
        into = group_key(change["into"])
        blocks = split_blocks(lines, "## ")
        i = self._find_block(blocks, "## ", key)
        groups = {g["key"]: g for g in self._read_groups(lines)}
        if GOALS in (key, into):
            raise ValueError("Goals can't be mixed with activities.")
        if into and into not in groups:
            raise ValueError("That group no longer exists.")
        if into and not section and is_list(groups[key]):
            raise ValueError(f"{groups[key]['name']} has a section of its own, so it can't go inside a group.")
        if into == key or not (into or section):
            return lines
        moving = [item for item in groups[key]["items"] if not section or item["section"] == section]
        name = section or groups[key]["name"]
        if into:
            self._check_move(lines, key, into, moving)
            if name.lower() in (s.lower() for s in groups[into]["sections"]):
                raise ValueError(f"There's already a group called {name} there.")
        elif group_key(name) in RESERVED or not group_key(name) or any(
                group_key(name) in (k, *g["aliases"]) for k, g in groups.items()):
            raise ValueError(f"There's already a group called {name}, so rename this one first.")
        if section:
            parts = split_blocks(blocks[i], "### ")
            taken = parts.pop(self._find_block(parts, "### ", section))
            blocks[i] = join_blocks(parts)
        else:
            if groups[key]["sections"]:
                raise ValueError("Groups only go one level deep, so move the groups inside this one first.")
            taken, blocks[i] = blocks[i], []
        if into:
            j = self._find_block(blocks, "## ", into)
            if not section:
                old, aliases = parse_heading(taken[0][3:])
                host, others = parse_heading(blocks[j][0][3:])
                # Earlier days filed these under the old group, so its name leads here now.
                blocks[j][0] = format_heading(host, [*others, *aliases, old])
            blocks[j] = join_blocks([blocks[j], [f"### {name}", *taken[1:]]])
        else:
            blocks.insert(i + 1, [f"## {name}", *taken[1:]])
        return [*join_blocks(blocks), ""]

    # everything else in a day's folder

    def facts(self, day):
        """What was collected for a day: [{name, fields, lines}], one for each file."""
        found = []
        for path in sorted(self.folder(day).glob("*.md")):
            if path.name.startswith(".") or path.stem in ("entry", "day", "summary", "annotations", *self.left_out):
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

    # notes on what was collected, kept apart because the collector writes its own files again

    def annotations(self, day, files=None):
        """[{source, item, line, text}]. The item is the line as it was, and the line is how it is now."""
        if "annotations" in self.left_out:
            return []
        try:
            notes = read_annotations((self.folder(day) / "annotations.md").read_text(encoding="utf-8", errors="replace"))[2]
        except FileNotFoundError:
            return []
        lines = {file["name"]: file["lines"] for file in (self.facts(day) if files is None else files)}
        taken = {(note["source"], note["item"]) for note in notes}
        for note in notes:
            here = lines.get(note["source"], [])
            free = [line for line in here if line == note["item"] or (note["source"], line) not in taken]
            note["line"] = find_line(note["item"], free) or note["item"]
            taken.add((note["source"], note["line"]))
        return [note for note in notes if note["text"] and note["source"] not in self.left_out]

    def annotate(self, day, source, item, was, text):
        """Put a note on a line, or take it off with no text. `was` is the note that the page was showing."""
        if not all(isinstance(value, str) for value in (source, item, was, text)):
            raise ValueError("That note isn't in the right shape.")
        text = "\n".join(line.rstrip() for line in text.splitlines()).strip()
        source, item = source.strip(), item.strip()
        if not source or not item or len((source + item).splitlines()) != 1:
            raise ValueError("That note isn't on anything.")
        if len(text) > NOTE_LENGTH:
            raise ValueError("That note is too long.")
        path = self.folder(day) / "annotations.md"
        try:
            head, loose, notes = read_annotations(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            head, loose, notes = [], [], []
        note = next((note for note in notes if (note["source"], note["item"]) == (source, item)), None)
        now = note["text"] if note else ""
        if now not in (was.strip(), text, ""):  # it was also changed somewhere else, so keep both
            text = now if not text or f"\n{text}\n" in f"\n{now}\n" else f"{now}\n{text}"
        if text == now:
            return self.annotations(day)
        if note:
            note["text"] = text
        else:
            notes.append({"source": source, "item": item, "text": text})
        notes = [note for note in notes if note["text"]]
        if notes or loose:
            self._write(path, write_annotations(head or [f"day: {day.isoformat()}"], loose, notes))
        else:
            path.unlink(missing_ok=True)
        return self.annotations(day)

    # summaries, which summarise.py writes

    def summary_path(self, span, day):
        name = summary_key(span, day).partition("/")[2]
        if span == "week":
            return self.root / name[:4] / "weeks" / f"{name}.md"
        return self.root.joinpath(*name.split("-")) / "summary.md"

    def summary(self, span, day):
        try:
            return read_summary(self.summary_path(span, day).read_text(encoding="utf-8", errors="replace"))
        except FileNotFoundError:
            return None

    # streaks

    @staticmethod
    def _ticks(fields, settle):
        return settle({key: load_list(raw) for key, raw in fields.items() if key in settle.keys})

    def _done(self, day, settle):
        """The goals ticked on a day, and "" if anything at all was written."""
        try:
            text = (self.folder(day) / "entry.md").read_text(encoding="utf-8")
        except FileNotFoundError:
            return set()
        fields, body = split_document(text)
        ticks = self._ticks(fields, settle)
        filled = any(load_list(fields[key]) for key in ("rating", "song") if key in fields)
        return set(ticks.get(GOALS, [])) | ({""} if body.strip() or filled or any(ticks.values()) else set())

    def written(self, day):
        """Whether a day has anything in it that counts towards the diary streak."""
        return "" in self._done(day, settler(self.groups()))

    @staticmethod
    def carried(goals):
        """{goal: (the day before, the last day)} of each streak brought from another app."""
        covered = {}
        for goal in goals:
            match = re.fullmatch(r"(\d+) days? to (\d{4}-\d\d-\d\d)", goal["carried"] or "")
            try:
                if match:
                    until = date.fromisoformat(match[2])
                    covered[goal["name"]] = until - timedelta(days=int(match[1])), until
            except (ValueError, OverflowError):
                pass  # not a real date
        return covered

    def streaks(self, day):
        """How many days in a row each goal was done, up to the day before this one.

        "" is the diary itself: days in a row with anything written. It's all counted from the
        files each time, so days added to the folder later are picked up."""
        groups = self.groups()
        settle = settler(groups)
        goals = [i for g in groups if g["key"] == GOALS for i in g["items"]]
        counts = {"": 0, **{goal["name"]: 0 for goal in goals}}
        covered = self.carried(goals)
        running = set(counts)
        while running and day > date.min:
            day -= timedelta(days=1)
            # Days a carried streak covers count as done, on top of what the files say.
            sure = {name for name in running & covered.keys() if covered[name][0] < day <= covered[name][1]}
            running = sure if sure == running else sure | (running & self._done(day, settle))
            for name in running:
                counts[name] += 1
        return counts

    def _all_ticks(self):
        """(day, {field: names}) for every entry, reading only files that changed since last time."""
        kept = {}
        for path in sorted(self.root.glob("[0-9][0-9][0-9][0-9]/[0-9][0-9]/[0-9][0-9]/entry.md")):
            try:
                stat = path.stat()
                look = stat.st_mtime_ns, stat.st_size
                if self.kept_ticks.get(path, (None,))[0] == look:
                    kept[path] = self.kept_ticks[path]
                    continue
                fields = split_document(path.read_text(encoding="utf-8", errors="replace"))[0]
            except FileNotFoundError:
                continue
            kept[path] = look, {key: load_list(raw) for key, raw in fields.items() if key and key not in RESERVED}
        self.kept_ticks = kept
        return [("-".join(path.parts[-4:-1]), lists) for path, (_, lists) in kept.items()]

    def catalogues(self, keys):
        """{group: {name: how many days it appears on, the last of them, and the last few}}

        Names that aren't on the group's list are in here too, under their latest spelling."""
        groups = self.groups()
        settle = settler(groups)
        listed = {g["key"]: {i["name"] for i in g["items"]} for g in groups}
        found = {key: {} for key in keys}
        for day, lists in self._all_ticks():
            ticks = settle({key: names for key, names in lists.items() if key in settle.keys})
            for key in keys:
                names = {(n if n in listed.get(key, ()) else n.casefold()): n for n in ticks.get(key, [])}
                for spelling, name in names.items():
                    before = found[key].get(spelling, {"days": 0, "latest": []})
                    found[key][spelling] = {"name": name, "days": before["days"] + 1, "last": day,
                                            "latest": [*before["latest"], day][-LATEST:]}
        return {key: {seen.pop("name"): seen for seen in names.values()} for key, names in found.items()}

    def catalogue(self, key):
        return self.catalogues([key])[key]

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
            "activities": self._ticks(fields, settler(self.groups())),
        }

    def memories(self, day):
        """What was written on this date in earlier years, latest first: [{day, rating, text}].

        The text is cut short. With none, it's what was ticked, or else the song."""
        found = []
        for path in sorted(self.root.glob(f"[0-9][0-9][0-9][0-9]/{day:%m/%d}/entry.md"), reverse=True):
            year = int(path.parts[-4])
            if not 0 < year < day.year:
                continue
            entry = self.read(day.replace(year=year))
            ticked = [name for names in entry["activities"].values() for name in names]
            text = " ".join(entry["text"].split()) or ", ".join(ticked) or entry["song"]
            if text or entry["rating"]:
                found.append({"day": entry["day"], "rating": entry["rating"], "text": text[:MEMORY_LENGTH]})
        return found

    # what the words were before each edit, for a day: .aboleth/edits/2026-12-25.jsonl

    def _edits(self, day, now):
        """[{at, by, text}] of a day, oldest first. `at` is when the text was replaced, and `by` the device that did it."""
        found = []
        try:
            lines = (self.root / ".aboleth" / "edits" / f"{day}.jsonl").read_text(encoding="utf-8").split("\n")
        except FileNotFoundError:
            return found
        for line in lines:
            try:
                edit = json.loads(line)
            except ValueError:
                continue  # a blank line, or one cut short by a crash
            if now - edit["at"] < KEEP_EDITS:
                found.append(edit)
        return found

    def _keep_edit(self, day, text, by, now):
        folder = self.root / ".aboleth" / "edits"
        folder.mkdir(parents=True, exist_ok=True)
        for path in folder.glob("*.jsonl"):
            if now - path.stat().st_mtime >= KEEP_EDITS:  # nothing added for a day, so it's all too old
                path.unlink(missing_ok=True)
        path = folder / f"{day}.jsonl"
        try:
            with path.open(encoding="utf-8") as handle:
                first = json.loads(handle.readline())["at"]
            if now - first >= KEEP_EDITS:
                self._write(path, "".join(json.dumps(edit, ensure_ascii=False) + "\n" for edit in self._edits(day, now)))
        except (FileNotFoundError, ValueError):
            pass
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({"at": now, "by": by, "text": text}, ensure_ascii=False) + "\n")

    def edits(self, day, device, now):
        """What other devices replaced in the last day: [{at, text}], with `at` in milliseconds.

        The device keeps its own edits. The page saves after every few words, so a version whose
        words are all in the one before or after it is left out."""
        kept, found = "", self._edits(day, now)
        following = [edit["text"] for edit in found[1:]] + [self.read(day)["text"]]
        steps = []
        for edit, after in zip(found, following):
            if edit["text"] in after or edit["text"] in kept:
                continue
            kept = edit["text"]
            if edit["by"] != device:
                steps.append({"at": round(edit["at"] * 1000), "text": kept})
        return steps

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
        settle = settler(groups)
        # A page opened before a group existed doesn't know about it: leave that one alone.
        ticks = settle({**current["activities"], **activities})
        for group in groups:
            if ticks.get(group["key"]):
                out.append(f"{group['key']}: {dump_list(ticks[group['key']])}")
        for key, raw in old.items():
            if key not in RESERVED and key not in settle.keys:
                out += raw
        if current["text"] != body:
            self._keep_edit(day, current["text"], entry.get("by", ""), moment.timestamp())
        self._write(path, "---\n" + "\n".join(out) + "\n---\n\n" + body + "\n")
        return self.read(day)
