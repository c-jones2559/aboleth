"""The numbers for a week, month or year, counted from the diary folder. It only reads."""

import copy
import os
import re
from collections import Counter
from datetime import date, timedelta

from store import GOALS, RESERVED, load_list, load_scalar, settler, split_document

SOURCES = ("sleep", "health", "music", "watching", "games", "github", "files", "places", "calendar",
           "reminders", "weather", "spending", "discord", "whatsapp", "instagram")
# What each file that can be left out adds to a day.
ADDS = {"sleep": ("sleep",), "health": ("steps", "heart", "workouts"), "spending": ("shops", "kinds"),
        "discord": ("discord", "calls", "called"), "whatsapp": ("whatsapp",),
        "instagram": ("instagram",)}
AVERAGED = ("rating", "sleep", "steps", "heart")
SHAPE = 7  # goes up when the answer changes, so phones drop the old ones they kept
LONGEST = 30  # how much of a ranking to send: a year can hold thousands of songs

_LENGTH = re.compile(r"(?:(\d+)h )?(\d+)m")
_NUMBER = re.compile(r"-?\d+(\.\d+)?")
# "- 20:10 Some Film (1h 42m)", as collect.py writes them. Other brackets belong to the name.
_LINE = re.compile(r"[-*] (?:\d\d:\d\d )?(.+?)(?: \(((?:\d+h )?\d+m)\b[^()]*\))?\s*")

# "- 18:00 to 19:10 Some Cafe (1h 10m)" in places.md, where a place can have no name.
_PLACE = re.compile(r"[-*] \d\d:\d\d to \d\d:\d\d (?!Unnamed place \()(.+) \((?:\d+h )?\d+m\)\s*")


# "- 18:00 to 19:10 " and "- all day: ", which come before the name in places.md and calendar.md.
_STOP = re.compile(r"[-*] (\d\d:\d\d) to \d\d:\d\d (.+) \((?:\d+h )?\d+m\)\s*")
_EVENT = re.compile(r"[-*] (?:all day: |\d\d:\d\d(?: to \d\d:\d\d)? )(.+?)\s*")

# "- 12:31 to 14:02 general in Book Club: 12 messages" in discord.md, and the same in whatsapp.md and instagram.md.
_CHAT = re.compile(r"[-*] \d\d:\d\d (?:to \d\d:\d\d )?(.+): (\d+) messages?\s*")

# "- 19:00 Call with Robin, Alex (1h 20m)" in discord.md.
_CALL = re.compile(r"[-*] \d\d:\d\d Call with (.+) \(((?:\d+h )?\d+m)\)\s*")

# "- 12:31 £4.50 Some Cafe (eating out)" in spending.md. A refund is -£4.50.
_SPENT = re.compile(r"[-*] \d\d:\d\d (-?)£(\d+)\.(\d\d) (.+) \(([^()]+)\)\s*")


def period(span, day):
    """The first and last day of the week, month or year a day is in. Weeks start on Monday."""
    try:
        if span == "week":
            first = day - timedelta(days=day.weekday())
            return first, first + timedelta(days=6)
        if span == "month":
            first = day.replace(day=1)
            return first, (first + timedelta(days=31)).replace(day=1) - timedelta(days=1)
        if span == "year":
            return date(day.year, 1, 1), date(day.year, 12, 31)
    except OverflowError:
        raise ValueError("That's too far away.") from None
    raise ValueError("Choose a week, month or year.")


def days_between(first, last):
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def minutes(text):
    match = _LENGTH.fullmatch(text or "")
    return int(match[1] or 0) * 60 + int(match[2]) if match else None


def number(text):
    return float(text) if _NUMBER.fullmatch(text or "") else None


def sky(words):
    """The kind of weather behind collect.py's words for it."""
    for kind, signs in (("snow", ("snow",)), ("drizzle", ("drizzle",)), ("rain", ("rain", "shower", "thunder")),
                        ("clear", ("clear", "partly")), ("cloudy", ("overcast", "fog", "cloud"))):
        if any(sign in words for sign in signs):
            return kind
    return None


def ranked(counts):
    return [[name, n] for name, n in Counter(counts).most_common(LONGEST)]


class Stats:
    def __init__(self, diary):
        self.diary = diary
        self.kept = {}  # day -> (what its files looked like, what was in them)

    def of(self, diary):
        """The same numbers for a view of the diary that leaves some files out, sharing what's been read."""
        view = copy.copy(self)
        view.diary = diary
        return view

    # one day

    def day(self, day):
        """What a day's files say, but for any the diary leaves out."""
        found = self._day(day)
        dropped = {fact for name in self.diary.left_out for fact in ADDS.get(name, ())}
        return {name: value for name, value in found.items() if name not in dropped} if dropped else found

    def _day(self, day):
        """What a day's files say, read again only if one of them has changed."""
        stamp = []
        try:
            with os.scandir(self.diary.folder(day)) as files:
                for file in files:
                    name = file.name.removesuffix(".md")
                    if name != file.name and name in ("entry", *SOURCES):
                        try:
                            stat = file.stat()
                        except FileNotFoundError:
                            continue  # the collector took it away just now
                        stamp.append((name, stat.st_mtime_ns, stat.st_size))
        except (FileNotFoundError, NotADirectoryError):
            pass
        if not stamp:
            self.kept.pop(day, None)
            return {}
        stamp.sort()
        if day not in self.kept or self.kept[day][0] != stamp:
            self.kept[day] = stamp, self._read(day, [name for name, _, _ in stamp])
        return self.kept[day][1]

    def _read(self, day, names):
        found = {}
        for name in names:
            try:
                text = (self.diary.folder(day) / f"{name}.md").read_text(encoding="utf-8", errors="replace")
            except FileNotFoundError:
                continue
            raw, body = split_document(text)
            if name == "entry":
                found.update(self._entry(raw, body))
                continue
            fields = {key: load_scalar(lines[0].split(":", 1)[1]) for key, lines in raw.items() if key}
            lines = [match.groups() for match in map(_LINE.fullmatch, body.split("\n")) if match]
            if name == "sleep":
                found["sleep"] = minutes(fields.get("slept"))
            elif name == "health":
                found["steps"] = number(fields.get("steps"))
                found["heart"] = number(fields.get("resting_heart_rate"))
                found["workouts"] = Counter(title for title, _ in lines)
            elif name in ("watching", "games"):
                times = Counter()
                for title, length in lines:
                    times[title] += minutes(length) or 0
                found[name] = times
            elif name == "places":
                found["distance"] = number(fields.get("distance_km"))
                found["places"] = Counter({match[1]: 1 for match in map(_PLACE.fullmatch, body.split("\n")) if match})
                found["stops"] = [(match[1], None if match[2] == "Unnamed place" else match[2])
                                  for match in map(_STOP.fullmatch, body.split("\n")) if match]
            elif name == "weather":
                found["sky"] = sky(fields.get("weather", ""))
                found["weather"] = fields.get("weather", "")
                found["high"], found["low"] = number(fields.get("high_c")), number(fields.get("low_c"))
            elif name == "files":  # one line can stand for a lot of them
                found["files"] = int(number(fields.get("files")) or 0)
            elif name == "spending":
                shops, kinds = Counter(), Counter()
                for match in filter(None, map(_SPENT.fullmatch, body.split("\n"))):
                    pence = int(match[2] + match[3]) * (-1 if match[1] else 1)
                    shops[match[4]] += pence
                    kinds[match[5]] += pence
                found["shops"], found["kinds"] = shops, kinds
            elif name == "github":
                found["github"] = Counter(title.split(": ", 1)[0] for title, _ in lines)
            elif name == "discord":
                found["discord"], found["calls"] = Counter(), Counter()  # messages to each, and minutes with each
                found["called"] = minutes(fields.get("in_calls")) or 0
                for match in filter(None, map(_CALL.fullmatch, body.split("\n"))):
                    found["calls"].update({name: minutes(match[2]) for name in match[1].split(", ")})
                for match in filter(None, map(_CHAT.fullmatch, body.split("\n"))):
                    found["discord"][match[1]] += int(match[2])
            elif name in ("whatsapp", "instagram"):
                found[name] = Counter()
                for match in filter(None, map(_CHAT.fullmatch, body.split("\n"))):
                    found[name][match[1]] += int(match[2])
            elif name == "music":
                # A length in brackets here is part of the song's name.
                found["music"] = Counter(re.sub(r"^[-*] (\d\d:\d\d )?", "", line).strip()
                                         for line in body.split("\n") if line.startswith(("- ", "* ")))
            else:
                found[name] = len(lines)
                if name == "calendar":
                    found["events"] = [match[1] for match in map(_EVENT.fullmatch, body.split("\n")) if match]
        return found

    @staticmethod
    def _entry(raw, body):
        def scalar(key):
            return load_scalar(raw[key][0].split(":", 1)[1]) if key in raw else ""

        rating = number(scalar("rating"))
        return {
            "rating": rating if rating is not None and 0 <= rating <= 10 else None,
            "song": " ".join(scalar("song").split()),
            "words": len(body.split()),
            "filled": bool(body.strip() or scalar("rating") or scalar("song")),
            "ticked": {key: load_list(lines) for key, lines in raw.items() if key and key not in RESERVED},
        }

    # many days

    def first_entry(self):
        for year in sorted(self.diary.root.glob("[0-9][0-9][0-9][0-9]")):
            for path in sorted(year.glob("[0-9][0-9]/[0-9][0-9]/entry.md")):
                try:
                    return date(*map(int, path.parts[-4:-1]))
                except ValueError:
                    pass  # not a real date
        return None

    @staticmethod
    def _averages(found):
        averages = {}
        for name in AVERAGED:
            values = [day[name] for day in found if day.get(name) is not None]
            averages[name] = sum(values) / len(values) if values else None
        return averages

    def overview(self, span, day, today):
        """Everything the Overview tab shows for the week, month or year that a day is in."""
        first, last = period(span, day)
        until = min(last, today)
        days = days_between(first, until)
        found = [self.day(d) for d in days]

        groups = self.diary.groups()
        settle = settler(groups)
        ticks = [settle({k: v for k, v in f.get("ticked", {}).items() if k in settle.keys}) for f in found]
        written = {d for d, f, t in zip(days, found, ticks) if f.get("filled") or any(t.values())}
        # Days before the diary began don't count against it, and nor does today until it's written.
        began = self.first_entry()
        counted = {d for d in days if began and d >= began and (d != today or d in written)}

        done = {group["key"]: Counter() for group in groups}
        moods = {}  # (group, name) -> the ratings of the days it was on
        for tick, f in zip(ticks, found):
            for key, names in tick.items():
                done[key].update(names)
                if f.get("rating") is not None:
                    for name in names:
                        moods.setdefault((key, name), []).append(f["rating"])

        def mood(key, name):
            ratings = moods.get((key, name), ())
            return sum(ratings) / len(ratings) if len(ratings) >= 3 else None

        goals = next((g["items"] for g in groups if g["key"] == GOALS), [])
        carried = self.diary.carried(goals)
        reached = done.pop(GOALS, Counter())
        for name, (after, end) in carried.items():
            reached[name] = sum(1 for d, t in zip(days, ticks) if d in counted
                                and (after < d <= end or name in t.get(GOALS, [])))
        listed = [g["name"] for g in goals if not g["hidden"] or reached[g["name"]]]
        listed += [name for name in reached if reached[name] and name not in {g["name"] for g in goals}]

        songs, spelled = Counter(), {}
        for f in found:
            if f.get("song"):
                songs[f["song"].casefold()] += 1
                spelled[f["song"].casefold()] = f["song"]

        def total(name):
            counts = Counter()
            for f in found:
                counts.update(f.get(name, {}))
            return {"total": sum(counts.values()), "top": ranked(counts)}

        # In pence, with refunds taken off.
        shops, kinds = Counter(), Counter()
        for f in found:
            shops.update(f.get("shops", {}))
            kinds.update(f.get("kinds", {}))

        plays, artists = Counter(), Counter()
        for f in found:
            for name, n in f.get("music", {}).items():
                plays[name] += n
                artists[name.rpartition(" by ")[2]] += n

        try:
            before = [self.day(d) for d in days_between(*period(span, first - timedelta(days=1)))]
        except (ValueError, OverflowError):
            before = []
        return {
            "shape": SHAPE, "span": span, "from": first.isoformat(), "to": last.isoformat(),
            "days": len(counted), "written": len(written),
            "words": sum(f.get("words", 0) for f in found),
            "averages": self._averages(found), "before": self._averages(before),
            "series": {name: [f.get(name) for f in found] for name in ("rating", "sleep", "steps", "sky")},
            "groups": [{"key": g["key"], "name": g["name"], "top": [[n, c, mood(g["key"], n)] for n, c in done[g["key"]].most_common()]}
                       for g in groups if g["key"] != GOALS and done[g["key"]]],
            "goals": [[name, reached[name]] for name in listed],
            "songs": ranked({spelled[key]: n for key, n in songs.items()}),
            "music": {"total": sum(plays.values()), "top": ranked(plays), "artists": ranked(artists)},
            **{name: total(name) for name in ("games", "watching", "github", "workouts", "places", "discord", "whatsapp", "instagram")},
            "spending": {"total": sum(shops.values()), "shops": ranked(+shops), "kinds": ranked(+kinds)},
            "called": sum(f.get("called", 0) for f in found),
            "distance": sum(f.get("distance") or 0 for f in found),
            **{name: sum(f.get(name, 0) for f in found) for name in ("calendar", "reminders", "files")},
        }
