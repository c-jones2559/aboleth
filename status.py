"""Where life was on a day: the few lines that make an old "just a normal day" worth reading.

It's worked out from the timeline, that day's files and the weeks around it, each time it's asked
for. It only reads, and a line with nothing behind it is left out."""

from collections import Counter
from datetime import timedelta

from stats import days_between
from store import is_list, settler
from timeline import NOW, Timeline, span

BEFORE, AFTER = 13, 14  # the four weeks around a day
OFTEN = 3  # days in those weeks before someone counts as being around
PLAYED = 60  # minutes of a game
PLAYS = 15  # songs by an artist
RATED = 5  # rated days before a month has an average
LOOK_AHEAD = 21  # days
ROUTINE = 60  # days to look back for the same event, which makes it a habit and not news
MOST_PLACES = 6


def listed(names):
    return f"{', '.join(names[:-1])} and {names[-1]}" if len(names) > 1 else "".join(names)


def upper_first(text):
    return text[:1].upper() + text[1:]


def as_length(minutes):
    return f"{minutes // 60}h {minutes % 60}m" if minutes >= 60 else f"{minutes}m"


def degrees(value):
    return f"{round(value)}°".replace("-", "−")


def month_name(day, near):
    """"September", with the year if it isn't obvious from the day it's near."""
    return f"{day:%B}" if abs((near - day).days) < 330 else f"{day:%B %Y}"


def how_long(period, day):
    if period.end != NOW and day >= span(period.end)[0]:  # in the year, the month or on the day it ended
        exact = period.end.count("-")
        return f"until {period.end if exact == 0 else f'{period.last:%B}' if exact == 1 else 'that day'}"
    exact = period.start.count("-")
    if exact == 0:
        return f"since {period.start}"
    return f"since {f'{period.first.day} ' if exact == 2 else ''}{month_name(period.first, day)}"


def away(days):
    return "tomorrow" if days == 1 else f"in {days} days" if days < 21 else f"in {round(days / 7)} weeks"


class Status:
    def __init__(self, stats, collector=None):
        self.stats = stats
        self.collector = collector

    def markdown(self, day, today):
        rows = self.rows(day, today)
        return "\n".join(["## Where life was", *(f"- **{name}:** {text}" for name, text in rows)]) if rows else ""

    def rows(self, day, today):
        """[(name, text)] for one day."""
        return self.many([day], today)[day]

    def many(self, days, today):
        """{day: rows}, reading each file only once however much the weeks around them overlap."""
        timeline = Timeline(self.stats.diary.root)
        born, periods, groups = timeline.born(), timeline.periods(), self.stats.diary.groups()
        read = {}

        def found(day):
            if day not in read:
                read[day] = self.stats.day(day)
            return read[day]

        return {day: self._rows(day, today, born, periods, groups, found) for day in days}

    def _rows(self, day, today, born, periods, groups, found):
        rows = []
        if born and born <= day:
            age = day.year - born.year - ((day.month, day.day) < (born.month, born.day))
            birthday = (day.month, day.day) == (born.month, born.day) and age
            rows.append(("Age", f"{age}, today" if birthday else f"{age}"))
        rows += self._timeline(day, periods)
        if day <= today:
            facts = found(day)
            # Four whole weeks, so for a recent day it's more of the ones before it.
            last = min(day + timedelta(days=AFTER), today)
            weeks = [found(d) for d in days_between(last - timedelta(days=BEFORE + AFTER), last)]
            settle = settler(groups)
            ticks = [settle({k: v for k, v in f.get("ticked", {}).items() if k in settle.keys}) for f in weeks]
            here = settle({k: v for k, v in facts.get("ticked", {}).items() if k in settle.keys})
            rows += [
                ("That day", self._places(facts, here, groups, weeks)),
                ("Weather", self._weather(facts)),
                ("Around then", self._people(ticks, groups)),
                ("Into", self._into(weeks, ticks, groups)),
                ("Mood lately", self._mood(day, found)),
                ("Body", self._body(facts)),
            ]
        rows.append(("Next up", self._next(day, today, periods, found)))
        return [(name, text) for name, text in rows if text]

    @staticmethod
    def _timeline(day, periods):
        """Living and Doing come first, then the other kinds in the order they first come up."""
        kinds = {"living": ("Living", []), "doing": ("Doing", [])}
        for period in periods:
            _, texts = kinds.setdefault(period.kind.casefold(), (upper_first(period.kind), []))
            if period.covers(day):
                texts.append(period.text if period.event else f"{period.text}, {how_long(period, day)}")
        return [(name, "; ".join(texts)) for name, texts in kinds.values() if texts]

    @staticmethod
    def _home(weeks):
        """The place most of these days ended at. Failing that, one that's called Home."""
        ends = Counter(f["stops"][-1][1] for f in weeks if f.get("stops") and f["stops"][-1][1])
        name, nights = ends.most_common(1)[0] if ends else (None, 0)
        return name if nights >= 5 and nights > ends.total() / 2 else "Home"

    def _places(self, facts, here, groups, weeks):
        stops = facts.get("stops") or []
        names = list(dict.fromkeys(name for _, name in stops if name))
        if not names:  # from before locations were collected, or stops without a name
            ticked = [name for g in groups if "places" in (g["key"], *g["aliases"]) for name in here.get(g["key"], [])]
            return listed(ticked) if ticked else ""
        home = self._home(weeks)
        shown = ["home" if name == home else name for name in names[:MOST_PLACES]]
        if len(names) > MOST_PLACES:
            shown.append(f"{len(names) - MOST_PLACES} more")
        text = upper_first(listed(shown))
        if len(stops) > 1 and stops[-1][1] == home and any(name != home for _, name in stops):
            text += f". Home by {stops[-1][0]}"
        return text

    @staticmethod
    def _weather(facts):
        low, high = facts.get("low"), facts.get("high")
        heat = f"{degrees(low)} to {degrees(high)}" if low is not None and high is not None else ""
        return ", ".join(part for part in (heat, facts.get("weather")) if part)

    @staticmethod
    def _often(ticks, groups, kind):
        """[(name, days)] from the people or the games, most days first."""
        keys = [g["key"] for g in groups if is_list(g) and kind in (g["key"], *g["aliases"])]
        days = Counter(name for tick in ticks for name in {n for key in keys for n in tick.get(key, [])})
        return sorted(((name, n) for name, n in days.items() if n >= OFTEN), key=lambda row: (-row[1], row[0].casefold()))

    def _people(self, ticks, groups):
        names = [name for name, _ in self._often(ticks, groups, "people")[:3]]
        return f"mostly seeing {listed(names)}" if names else ""

    def _into(self, weeks, ticks, groups):
        minutes, artists = Counter(), Counter()
        for f in weeks:
            minutes.update(f.get("games", {}))
            for name, plays in f.get("music", {}).items():
                if " by " in name:
                    artists[name.rpartition(" by ")[2]] += plays
        games = [f"{name} ({time // 60} {'hour' if time < 120 else 'hours'})"
                 for name, time in minutes.most_common() if time >= PLAYED]
        timed = {name.casefold() for name in minutes}
        games += [f"{name} ({days} days)" for name, days in self._often(ticks, groups, "games")
                  if name.casefold() not in timed]
        heard = [f"{name} ({plays} plays)" for name, plays in artists.most_common(2) if plays >= PLAYS]
        into = games[:2] + heard
        return f"{', '.join(into)} in four weeks" if into else ""

    @staticmethod
    def _mood(day, found):
        def average(last):
            ratings = [r for d in days_between(last - timedelta(days=29), last) if (r := found(d).get("rating")) is not None]
            return sum(ratings) / len(ratings) if len(ratings) >= RATED else None

        lately, before = average(day), average(day - timedelta(days=30))
        if lately is None:
            return ""
        text = f"{lately:.1f} average"
        if before is None:
            return text
        if abs(lately - before) < 0.25:
            return f"{text}, about the same as the month before"
        return f"{text}, {'up' if lately > before else 'down'} from {before:.1f} the month before"

    @staticmethod
    def _body(facts):
        parts = []
        if facts.get("sleep"):
            parts.append(f"{as_length(facts['sleep'])} sleep")
        if facts.get("steps"):
            parts.append(f"{int(facts['steps']):,} steps")
        return ", ".join(parts)

    def _next(self, day, today, periods, found):
        """The next change on the timeline, and the next thing in the calendar that isn't routine."""
        rows = []
        for period in periods:
            days = (period.first - day).days
            if 0 < days <= 92 and "-" in period.start:
                name = period.text if period.event else f"{period.text} ({period.kind.lower()})"
                when = away(days) if period.start.count("-") == 2 else f"in {period.first:%B}"
                rows.append(f"{name} {when}")
                break
        event = self._event(day, today, found)
        return "; ".join([event, *rows] if event else rows)

    def _event(self, day, today, found):
        ahead = {}  # the days that haven't come aren't in the diary yet
        if self.collector and day + timedelta(days=LOOK_AHEAD) > today:
            ahead = self.collector.coming(today)
        habits = Counter(title for d in days_between(day - timedelta(days=ROUTINE), day)
                         for title in set(found(d).get("events", ())))
        for n in range(1, LOOK_AHEAD + 1):
            then = day + timedelta(days=n)
            for title in (found(then).get("events", ()) if then <= today else ahead.get(then, ())):
                # One that's already going on isn't next, and nor is one there has been before lately.
                if not habits[title]:
                    return f"{title} {away(n)}"
        return ""
