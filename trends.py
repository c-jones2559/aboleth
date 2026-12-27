"""What tends to go with better and worse days, worked out from the diary folder. It only reads.

Ratings drift over the years, and so does what gets written down. So days are only ever compared
with other days in the same month, and the months are then added up. With hundreds of things to
compare, some would look linked by luck alone, so only links that stand out from luck are kept.
"""

import math
from collections import Counter
from datetime import timedelta

from stats import days_between
from store import GOALS, settler

RANGES = {"all": None, "year": 365, "season": 91}  # how many days to look back
FEWEST = 15  # days something needs to have happened on before it's worth comparing
SMALLEST_BAR = 10  # days behind each bar of a chart
LUCK = 0.02  # the share of what's shown that may still be luck
SMALLEST_GAP = 0.2  # a difference in rating too small to care about
MOST_ROWS = 12
MOST_PAIRS = 12
PAIRS_EACH = 3  # so that one group of friends doesn't fill the whole list

SKIES = ("clear", "cloudy", "drizzle", "rain", "snow")
SLEEP = ((0, "under 5h"), (300, "5 to 6h"), (360, "6 to 7h"), (420, "7 to 8h"), (480, "8 to 9h"), (540, "9h or more"))
STEPS = ((0, "under 2,000"), (2000, "2,000 to 5,000"), (5000, "5,000 to 8,000"), (8000, "8,000 to 12,000"),
         (12000, "over 12,000"))
HEAT = ((-99, "under 5°"), (5, "5 to 10°"), (10, "10 to 15°"), (15, "15 to 20°"), (20, "20 to 25°"), (25, "over 25°"))
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def band(value, bands):
    return None if value is None else next(name for least, name in reversed(bands) if value >= least)


def chance(z):
    """How often luck alone would give a result at least this far from nothing."""
    return math.erfc(abs(z) / math.sqrt(2))


def stand_out(rows):
    """The rows that luck doesn't explain, allowing for how many were tried (Benjamini-Hochberg)."""
    rows = sorted(rows, key=lambda row: row["chance"])
    last = max((i for i, row in enumerate(rows, 1) if row["chance"] <= LUCK * i / len(rows)), default=0)
    return rows[:last]


def compare(ratings, having, blocks):
    """Ratings on days with something against days without it, inside each block of days.

    Three lists with one item per day. Returns None if there's too little to go on."""
    sums = {}
    for rating, has, block in zip(ratings, having, blocks):
        both = sums.setdefault(block, ([0, 0.0, 0.0], [0, 0.0, 0.0]))[1 if has else 0]
        both[0] += 1
        both[1] += rating
        both[2] += rating * rating
    # Blocks where it always or never happened have nothing to compare.
    usable = [pair for pair in sums.values() if pair[0][0] and pair[1][0]]
    days = sum(with_[0] for _, with_ in usable)
    others = sum(without[0] for without, _ in usable)
    if days < FEWEST or others < FEWEST or len(usable) < 2:
        return None
    weight = gap = usual = spread = 0
    for without, with_ in usable:
        w = with_[0] * without[0] / (with_[0] + without[0])
        weight += w
        usual += w * without[1] / without[0]
        gap += w * (with_[1] / with_[0] - without[1] / without[0])
        spread += sum(squares - total * total / n for n, total, squares in (without, with_))
    freedom = days + others - 2 * len(usable)
    if freedom < 10 or spread <= 0:
        return None
    gap, usual = gap / weight, usual / weight
    return {"days": days, "others": others, "usual": usual, "rated": usual + gap,
            "chance": chance(gap * math.sqrt(weight * freedom / spread))}


def bars(ratings, names, blocks, order):
    """How far each kind of day is from the average of the days around it."""
    known = [(r, n, b) for r, n, b in zip(ratings, names, blocks) if n is not None]
    counts = Counter(name for _, name, _ in known)
    known = [row for row in known if counts[row[1]] >= SMALLEST_BAR]
    kinds = [name for name in order if counts[name] >= SMALLEST_BAR]
    if len(kinds) < 2:
        return None
    totals = {}
    for rating, _, block in known:
        total = totals.setdefault(block, [0, 0.0])
        total[0] += 1
        total[1] += rating
    gaps, squares = Counter(), 0
    for rating, name, block in known:
        gap = rating - totals[block][1] / totals[block][0]
        gaps[name] += gap
        squares += gap * gap
    spread = squares / max(1, len(known) - len(totals))
    clear = False
    if spread:
        # Chi-squared, by the Wilson-Hilferty approximation.
        size = sum(gaps[name] ** 2 / counts[name] for name in kinds) / spread
        free = len(kinds) - 1
        clear = ((size / free) ** (1 / 3) - 1 + 2 / (9 * free)) / math.sqrt(2 / (9 * free)) > 2.33
    return {"clear": clear, "bars": [[name, counts[name], gaps[name] / counts[name]] for name in kinds]}


class Togetherness:
    """Counts how often two things share a day, against how often luck would put them together."""

    def __init__(self, blocks):
        places = {}
        for i, block in enumerate(blocks):
            places.setdefault(block, []).append(i)
        self.sizes = [len(found) for found in places.values()]
        self.masks = [sum(1 << i for i in found) for found in places.values()]

    def split(self, bits):
        return [(bits & mask).bit_count() for mask in self.masks]

    def compare(self, a, b):
        """`a` and `b` are (bits, bits counted by block)."""
        shared = (a[0] & b[0]).bit_count()
        expected = sum(x * y / n for x, y, n in zip(a[1], b[1], self.sizes))
        spread = sum(x * y * (n - x) * (n - y) / (n * n * (n - 1))
                     for x, y, n in zip(a[1], b[1], self.sizes) if n > 1)
        if not spread or max(shared, expected) < FEWEST:
            return None
        return {"days": shared, "times": shared / expected, "chance": chance((shared - expected) / math.sqrt(spread))}


def spaced_out(rows):
    kept, used = [], Counter()
    for row in rows:
        ends = [tuple(row["a"]), tuple(row["b"])]
        if len(kept) < MOST_PAIRS and all(used[end] < PAIRS_EACH for end in ends):
            used.update(ends)
            kept.append(row)
    return kept


def timeline(days, ratings, weekly):
    """The average rating of each month, or each week, that has at least three."""
    found = {}
    for day, rating in zip(days, ratings):
        found.setdefault(day - timedelta(days=day.weekday()) if weekly else day.replace(day=1), []).append(rating)
    return [[start.isoformat(), sum(r) / len(r), len(r)] for start, r in sorted(found.items()) if len(r) >= 3]


def trends(stats, span, today):
    """Everything the Trends tab shows."""
    if span not in RANGES:
        raise ValueError("Choose all, year or season.")
    began = stats.first_entry()
    if not began or began > today:
        return {"range": span, "rated": 0}
    if RANGES[span]:
        began = max(began, today - timedelta(days=RANGES[span] - 1))
    settle = settler(stats.diary.groups())
    days, found, ticks = [], [], []
    for day in days_between(began, today):
        facts = stats.day(day)
        ticked = settle({k: v for k, v in facts.get("ticked", {}).items() if k in settle.keys})
        # A day with nothing ticked says nothing about what was or wasn't done.
        if any(ticked.values()):
            days.append(day)
            found.append(facts)
            ticks.append({(key, name) for key, names in ticked.items() for name in names})
    months = [(day.year, day.month) for day in days]
    everything = Counter(tick for ticked in ticks for tick in ticked)
    common = [tick for tick, n in everything.items() if n >= FEWEST]

    # What goes with better and worse days.
    rated = [i for i, facts in enumerate(found) if facts.get("rating") is not None]
    ratings = [found[i]["rating"] for i in rated]
    in_month = [months[i] for i in rated]
    extra = {("places", name) for facts in found for name in facts.get("places", ())}
    seen = Counter(name for facts in found for name in facts.get("places", ()))
    results = []

    def test(tick, when, having, blocks, rows):
        result = compare([ratings[j] for j in rows], having, blocks)
        if result:
            results.append({"key": tick[0], "name": tick[1], "when": when, **result})

    position = {day: i for i, day in enumerate(days)}
    everyone = range(len(rated))
    # To look at the day after, the day before has to be known too.
    before = [position.get(days[i] - timedelta(days=1)) for i in rated]
    followed = [j for j in everyone if before[j] is not None]
    for tick in common:
        has = [tick in ticks[i] for i in rated]
        test(tick, "same", has, in_month, everyone)
        # Things done two days running would show up here twice, so days are only compared with
        # others where it was, or wasn't, done again.
        test(tick, "after", [tick in ticks[before[j]] for j in followed],
             [(in_month[j], has[j]) for j in followed], followed)
    for tick in sorted(extra):
        if seen[tick[1]] >= FEWEST:
            # Only days with any places: on the rest, nobody knows.
            known = [j for j in everyone if found[rated[j]].get("places")]
            test(tick, "same", [tick[1] in found[rated[j]]["places"] for j in known], [in_month[j] for j in known], known)
    results = [row for row in stand_out(results) if abs(row["rated"] - row["usual"]) >= SMALLEST_GAP]
    results.sort(key=lambda row: -abs(row["rated"] / row["usual"] - 1))

    def lifts(when, better):
        return [row for row in results if row["when"] == when and (row["rated"] > row["usual"]) == better][:MOST_ROWS]

    # What goes together.
    def bits(test_day):
        return sum(1 << i for i in range(len(days)) if test_day(i))

    together = Togetherness(months)
    sets = {}
    for tick in common:
        if tick[0] != GOALS:
            mask = bits(lambda i: tick in ticks[i])
            sets[tick] = mask, together.split(mask)
    pairs = []
    names = list(sets)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            result = together.compare(sets[a], sets[b])
            if result:
                pairs.append({"a": list(a), "b": list(b), **result})
    pairs = stand_out(pairs)

    # What gets done in which weather, only looking at days when the weather is known.
    outside = [i for i, facts in enumerate(found) if facts.get("sky")]
    weather = Togetherness([months[i] for i in outside])
    kinds = {
        "clear": lambda f: f["sky"] == "clear", "rain": lambda f: f["sky"] == "rain", "snow": lambda f: f["sky"] == "snow",
        "hot": lambda f: (f["high"] or 0) >= 22, "cold": lambda f: f["high"] is not None and f["high"] <= 5,
    }
    habits = []
    skies = {kind: sum(1 << n for n, i in enumerate(outside) if test_day(found[i])) for kind, test_day in kinds.items()}
    for tick in sets:
        mask = sum(1 << n for n, i in enumerate(outside) if tick in ticks[i])
        done = mask, weather.split(mask)
        for kind, sky in skies.items():
            result = weather.compare(done, (sky, weather.split(sky)))
            if result:
                habits.append({"sky": kind, "key": tick[0], "name": tick[1], **result})
    habits = [row for row in stand_out(habits) if not 0.8 < row["times"] < 1.25]

    def chart(name_of, order, blocks=in_month):
        return bars(ratings, [name_of(i) for i in rated], blocks, order)

    years = [days[i].year for i in rated]
    rated_days = [days[i] for i in rated]
    return {
        "range": span, "from": began.isoformat(), "rated": len(rated),
        "average": sum(ratings) / len(ratings) if ratings else None,
        "timeline": timeline(rated_days, ratings, span == "season"),
        "better": lifts("same", True), "worse": lifts("same", False),
        "after": [row for row in results if row["when"] == "after"][:MOST_ROWS],
        "together": spaced_out([row for row in pairs if row["times"] >= 1.3]),
        "apart": spaced_out([row for row in pairs if row["times"] <= 0.6])[:6],
        "weather": habits[:MOST_ROWS],
        "charts": {name: made for name, made in {
            "sky": chart(lambda i: found[i].get("sky"), SKIES),
            "heat": chart(lambda i: band(found[i].get("high"), HEAT), [name for _, name in HEAT], years),
            "sleep": chart(lambda i: band(found[i].get("sleep"), SLEEP), [name for _, name in SLEEP]),
            "steps": chart(lambda i: band(found[i].get("steps"), STEPS), [name for _, name in STEPS]),
            "weekday": chart(lambda i: WEEKDAYS[days[i].weekday()], WEEKDAYS),
            "month": chart(lambda i: MONTHS[days[i].month - 1], MONTHS, years) if span == "all" else None,
        }.items() if made},
    }
