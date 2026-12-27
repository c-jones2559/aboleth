"""The life timeline: where the writer lived, what they were doing and so on, and from when to when.

It's kept in timeline.md in the diary folder, one line for each period:

    Born: 2000-01-31

    - 2023-09 to 2024-06: Living: student house, Leeds
    - 2023-09 to now: Doing: university
    - 2024-06-14: Milestone: passed the driving test

A date can be a year, a month or a day. Lines this can't read are left alone."""

import re
from dataclasses import dataclass
from datetime import date, timedelta

from store import Diary

START = "# Life timeline\n"
NOW = "now"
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
    period = Period(line, start, end, kind, text)
    try:
        return period if period.first <= period.last else None
    except ValueError:
        return None


def format_line(start, end, kind, text):
    """The line for a period, or a ValueError that says what's wrong with it."""
    start, end, kind, text = (" ".join(str(part).split()) for part in (start, end, kind, text))
    if not kind or not text:
        raise ValueError("Fill in what it's about and what it was.")
    if ":" in kind:
        raise ValueError(f"“{kind}” can't have a colon in it.")
    if span(start)[0] > (date.max if end == NOW else span(end)[1]):
        raise ValueError("It ends before it starts.")
    return f"- {start}{'' if start == end else f' to {end}'}: {kind}: {text}"


class Timeline:
    def __init__(self, root):
        self.path = root / "timeline.md"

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
        return {"born": born.isoformat() if born else "", "unread": unread, "periods": [
            {"line": p.line, "from": p.start, "to": p.end, "kind": p.kind, "text": p.text} for p in self.periods()]}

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
        new, lines = format_line(start, end, kind, text), self._lines()
        if ends:
            old = parse_line(ends)
            if ends not in lines or not old:
                raise ValueError("The one it takes over from has changed, so open this again.")
            lines[lines.index(ends)] = format_line(old.start, start, old.kind, old.text)
        if new not in lines:
            rows = [i for i, line in enumerate(lines) if parse_line(line)]
            if rows:
                lines.insert(rows[-1] + 1, new)
            else:
                while lines and not lines[-1].strip():
                    lines.pop()
                lines += ["", new]
        self._save(lines)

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
