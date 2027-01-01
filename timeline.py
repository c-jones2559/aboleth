"""The life timeline: where the writer lived, what they were doing and so on, and from when to when.

It's kept in timeline.md in the diary folder, one line for each period:

    Born: 2000-01-31

    - 2023-09 to 2024-06: Living: student house, Leeds
    - 2023-09 to now: Doing: university
    - 2024-06-14: Milestone: passed the driving test

A date can be a year, a month or a day. Lines this can't read are left alone.

summarise.py adds to it too, when an entry says that something big changed. Those lines end in
"(added automatically)". It never changes a line without that, and asks about it on the page instead."""

import json
import re
from dataclasses import dataclass
from datetime import date, timedelta

from store import Diary

START = "# Life timeline\n"
NOW = "now"
MARK = "(added automatically)"
ASK_AGAIN = 60  # days before something the writer said hasn't ended can be asked about again
SAME_MOVE = 31  # days between two dates for what's probably the same move
_LINE = re.compile(r"\s*(?:[-*]\s+)?([\d-]+)(?:\s+to\s+([\d-]+|now))?\s*:\s*([^:]+?)\s*:\s*(\S.*?)\s*", re.IGNORECASE)
_BORN = re.compile(r"\s*(?:[-*]\s+)?born\s*:\s*(.*?)\s*", re.IGNORECASE)
_DATE = re.compile(r"(\d{4})(?:-(\d\d)(?:-(\d\d))?)?")


def span(text):
    """The first and last day of a date that can be a year, a month or a day."""
    match = _DATE.fullmatch(text)
    if not match:
        raise ValueError("Dates look like 2023, 2023-09 or 2023-09-14.")
    year, month, day = (int(part) if part else None for part in match.groups())
    try:
        if day:
            return date(year, month, day), date(year, month, day)
        if month:
            first = date(year, month, 1)
            return first, (first + timedelta(days=31)).replace(day=1) - timedelta(days=1)
        return date(year, 1, 1), date(year, 12, 31)
    except (ValueError, OverflowError):
        raise ValueError(f"{text} isn't a real date.") from None


@dataclass(frozen=True)
class Period:
    line: str  # as it is in the file
    start: str  # as written, so "2023-09" stays a month
    end: str  # as written, or "now". The same as the start for a one-off event
    kind: str
    text: str
    auto: bool = False  # found in an entry, not put there by the writer

    @property
    def first(self):
        return span(self.start)[0]

    @property
    def last(self):
        return date.max if self.end == NOW else span(self.end)[1]

    @property
    def event(self):
        return self.start == self.end

    def covers(self, day):
        return self.first <= day <= self.last


def parse_line(line):
    """The period on a line, or None if it isn't one."""
    match = _LINE.fullmatch(line)
    if not match:
        return None
    start, end, kind, text = match.groups()
    end = NOW if (end or "").lower() == NOW else end or start
    bare = text.removesuffix(MARK).rstrip()
    auto = text.endswith(MARK) and bool(bare)
    period = Period(line, start, end, kind, bare if auto else text, auto)
    try:
        return period if period.first <= period.last else None
    except ValueError:
        return None


def format_line(start, end, kind, text, auto=False):
    """The line for a period, or a ValueError that says what's wrong with it."""
    start, end, kind, text = (" ".join(str(part).split()) for part in (start, end, kind, text))
    if not kind or not text:
        raise ValueError("Fill in what it's about and what it was.")
    if ":" in kind:
        raise ValueError(f"“{kind}” can't have a colon in it.")
    if span(start)[0] > (date.max if end == NOW else span(end)[1]):
        raise ValueError("It ends before it starts.")
    return f"- {start}{'' if start == end else f' to {end}'}: {kind}: {text}{f' {MARK}' if auto else ''}"


class Timeline:
    def __init__(self, root):
        self.path = root / "timeline.md"
        self.notes_path = root / ".aboleth" / "timeline.json"

    def _lines(self):
        try:
            return self.path.read_text(encoding="utf-8", errors="replace").split("\n")
        except FileNotFoundError:
            return START.split("\n")

    def _save(self, lines):
        Diary._write(self.path, "\n".join(lines).rstrip("\n") + "\n")

    def born(self):
        for match in filter(None, map(_BORN.fullmatch, self._lines())):
            try:
                return date.fromisoformat(match[1])
            except ValueError:
                pass
        return None

    def periods(self):
        """Every period, in the order they began."""
        return sorted(filter(None, map(parse_line, self._lines())), key=lambda p: p.first)

    def read(self):
        """What the page needs, including the lines that look like periods but couldn't be read."""
        born = self.born()
        unread = [line for line in self._lines() if re.match(r"\s*[-*]\s", line)
                  and not parse_line(line) and not (born and _BORN.fullmatch(line))]
        periods, added = self.periods(), self.notes()["added"]
        source = {(note["kind"], note["text"]): note["day"] for note in added}
        return {"born": born.isoformat() if born else "", "unread": unread, "asks": self.asks(), "periods": [
            {"line": p.line, "from": p.start, "to": p.end, "kind": p.kind, "text": p.text, "auto": p.auto,
             "day": source.get((p.kind, p.text), "") if p.auto else ""} for p in periods]}

    def set_born(self, text):
        if text and date.fromisoformat(text) > date.today():
            raise ValueError("That birthday hasn't happened yet.")
        lines = self._lines()
        spot = next((i for i, line in enumerate(lines) if _BORN.fullmatch(line)), None)
        if spot is not None:
            lines[spot:spot + 1] = [f"Born: {text}"] if text else []
        elif text:
            after = 1 if lines[0].startswith("# ") else 0
            lines[after:after] = [*([""] if after else []), f"Born: {text}", *([] if after else [""])]
        self._save(lines)

    def add(self, start, end, kind, text, ends=""):
        """Add a period. `ends` is the line of an ongoing one that stops where this one starts."""
        new, lines = format_line(start, end, kind, text), None
        if ends:
            lines = self._lines()
            old = parse_line(ends)
            if ends not in lines or not old:
                raise ValueError("The one it takes over from has changed, so open this again.")
            lines[lines.index(ends)] = format_line(old.start, start, old.kind, old.text)
        self._save(self._with(new, lines))

    def _with(self, new, lines=None):
        """The lines of the file with one more after the other periods."""
        lines = lines or self._lines()
        if new not in lines:
            rows = [i for i, line in enumerate(lines) if parse_line(line)]
            if rows:
                lines.insert(rows[-1] + 1, new)
            else:
                while lines and not lines[-1].strip():
                    lines.pop()
                lines += ["", new]
        return lines

    def change(self, line, start, end, kind, text):
        self._replace(line, [format_line(start, end, kind, text)])

    def remove(self, line):
        self._replace(line, [])

    def _replace(self, line, new):
        lines = self._lines()
        if line not in lines or not parse_line(line):
            raise ValueError("That's no longer on the timeline.")
        spot = lines.index(line)
        lines[spot:spot + 1] = new
        self._save(lines)

    # what's found in the entries

    def notes(self):
        """What was added automatically, and what's being asked: {added: [{day, kind, text, from}], asks, answered: [{line, end, day}]}"""
        try:
            found = json.loads(self.notes_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            found = {}
        return {"added": [], "asks": [], "answered": [], **found}

    def _note(self, notes):
        Diary._write(self.notes_path, json.dumps(notes, ensure_ascii=False, indent=1) + "\n")

    def asks(self):
        """Whether these of the writer's own lines have ended. One they've changed since isn't asked about."""
        lines = self._lines()
        return [{**ask, "text": parse_line(ask["line"]).text} for ask in self.notes()["asks"] if ask["line"] in lines]

    def answer(self, line, ended):
        notes = self.notes()
        ask = next((ask for ask in notes["asks"] if ask["line"] == line), None)
        if not ask:
            raise ValueError("That was already answered.")
        if ended:
            old = parse_line(line)
            self.change(line, old.start, ask["end"], old.kind, old.text)
        notes["asks"].remove(ask)
        notes["answered"].append(ask)
        self._note(notes)

    def gone(self):
        """What was added automatically and isn't there as it was, because the writer removed or changed it."""
        there = {(p.kind, p.text) for p in self.periods()}
        return [note for note in self.notes()["added"] if (note["kind"], note["text"]) not in there]

    def found(self, kind, text, start, end=NOW, day=""):
        """Add something found in an entry, unless it's there or the writer took it away. Returns whether it was added.

        `day` is the day whose entry it's from. What the writer put there themselves always wins."""
        periods, notes = self.periods(), self.notes()
        kind = next((p.kind for p in periods if p.kind.casefold() == kind.casefold()), kind)
        format_line(start, end, kind, text)  # so that nothing is kept of one that's wrong
        first, same = span(start)[0], [p for p in periods if p.kind == kind]
        before = [note for note in notes["added"] if note["kind"] == kind]
        if text.casefold() in {p.text.casefold() for p in same} | {note["text"].casefold() for note in before}:
            return False
        if day and any(note["day"] == day for note in before):
            return False  # the same day's entry was read again
        if kind.casefold() == "living":  # one place at a time
            moves = [p.first for p in same] + [span(note["from"])[0] for note in before]
            if any(abs((first - move).days) <= SAME_MOVE for move in moves):
                return False
            if any(p.first < first and p.last != date.max and span(p.end)[0] > first for p in same):
                return False  # the timeline says they lived somewhere else
            after = min((p for p in same if p.first > first), key=lambda p: p.first, default=None)
            if after and (end == NOW or span(end)[1] > after.first):
                end = after.start
        self._save(self._with(format_line(start, end, kind, text, auto=True)))
        notes["added"].append({"day": day, "kind": kind, "text": text, "from": start})
        self._note(notes)
        return True

    def ended(self, line, end, day=""):
        """End an ongoing period, or ask the writer about it if it's one of their own. Returns whether there was anything to do."""
        old, notes = parse_line(line), self.notes()
        if line not in self._lines() or not old or old.end != NOW or span(end)[1] < old.first:
            return False
        if old.auto:
            self._replace(line, [format_line(old.start, end, old.kind, old.text, auto=True)])
            return True
        when = span(end)[0]
        if any(ask["line"] == line for ask in notes["asks"]) or any(
                ask["line"] == line and (when - span(ask["end"])[0]).days < ASK_AGAIN for ask in notes["answered"]):
            return False
        notes["asks"].append({"line": line, "end": end, "day": day})
        self._note(notes)
        return True
