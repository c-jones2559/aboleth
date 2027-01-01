"""What tends to go with better and worse days, worked out from the diary folder. It only reads.

Ratings drift over the years, and so does what gets written down. So days are only ever compared
with other days in the same month, and the months are then added up. With hundreds of things to
compare, some would look linked by luck alone, so only links that stand out from luck are kept.
"""

import math
from collections import Counter
from datetime import timedelta
from itertools import combinations

from stats import days_between
from store import GOALS, settler
from topics import AMOUNTS, FACTS, KINDS, TOPICS, amounts, bands, things

RANGES = {"all": None, "year": 365, "season": 91}  # how many days to look back
FEWEST = 15  # days something needs to have happened on before it's worth comparing
SMALLEST_BAR = 10  # days behind each bar of a chart
LUCK = 0.02  # the share of what's shown that may still be luck
SMALLEST_GAP = 0.2  # a difference in rating too small to care about
SHAPE = 4  # goes up when the answer changes, so phones drop the old one they kept
MOST_ROWS = 12
MOST_OF_A_KIND = 100  # how many artists, chats and so on to compare
MOST_PAIRS = 12
PAIRS_EACH = 3  # so that one group of friends doesn't fill the whole list
MOST_GROUPS = 8
BIGGEST_GROUP = 8
MOST_TRIOS = 1000  # how many to test, likeliest first, so a crowded diary doesn't take many seconds
LINKED = 1.3  # how many times more often than by luck counts as turning up together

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
    return weigh(sums)


def weigh(sums):
    """compare(), from {block: (without, with)}, each [days, sum of ratings, sum of their squares]."""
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


class Usual:
    """Compares many things with the same days, by only going through the days each one was on."""

    def __init__(self, ratings, blocks):
        self.ratings, self.blocks = ratings, blocks
        self.totals = self.add_up(range(len(ratings)))

    def add_up(self, rows):
        totals = {}
        for i in rows:
            total = totals.setdefault(self.blocks[i], [0, 0.0, 0.0])
            total[0] += 1
            total[1] += self.ratings[i]
            total[2] += self.ratings[i] ** 2
        return totals

    def compare(self, rows):
        return weigh({block: ([a - b for a, b in zip(self.totals[block], with_)], with_)
                      for block, with_ in self.add_up(rows).items()})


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
    z = -9
    if spread:
        # Chi-squared, by the Wilson-Hilferty approximation.
        size = sum(gaps[name] ** 2 / counts[name] for name in kinds) / spread
        free = len(kinds) - 1
        z = ((size / free) ** (1 / 3) - 1 + 2 / (9 * free)) / math.sqrt(2 / (9 * free))
    return {"chance": math.erfc(z / math.sqrt(2)) / 2, "bars": [[name, counts[name], gaps[name] / counts[name]] for name in kinds]}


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
        expected = spread = 0
        for x, y, n in zip(a[1], b[1], self.sizes):
            if x and y:
                likely = x * y / n
                expected += likely
                if n > 1:
                    spread += likely * (n - x) * (n - y) / (n * (n - 1))
        if not spread or max(shared, expected) < FEWEST:
            return None
        return {"days": shared, "times": shared / expected, "chance": chance((shared - expected) / math.sqrt(spread))}


class Groups:
    """Three or more things that turn up on the same days.

    Two people who both come to parties are linked to the party and, through it, to each other.
    That isn't a group unless there's more to it. So each two of a trio have to go together even
    with the third allowed for, or all three have to be on most of the days any of them is."""

    def __init__(self, blocks, masks):
        self.blocks, self.masks = blocks, masks
        self.together = Togetherness(blocks)
        self.splits = {tick: self.together.split(mask) for tick, mask in masks.items()}

    def pairs(self):
        """Every two that luck doesn't explain, more or less often than it would."""
        rows = []
        for a, b in combinations(self.masks, 2):
            result = self.together.compare((self.masks[a], self.splits[a]), (self.masks[b], self.splits[b]))
            if result:
                rows.append({"a": a, "b": b, **result})
        return stand_out(rows)

    def days(self, group):
        found = -1
        for tick in group:
            found &= self.masks[tick]
        return found

    def rarely_apart(self, group):
        return 2 * self.days(group).bit_count() >= max(self.masks[tick].bit_count() for tick in group)

    def linked_beyond(self, a, b, third):
        """How likely luck is to put `a` and `b` together this often, once `third` is allowed for.

        Days with it are only compared with each other, and so are days without it."""
        with_a, with_b, with_third = self.masks[a], self.masks[b], self.masks[third]
        both = with_a & with_b
        shared = expected = spread = 0
        for month, x, y, z, n in zip(self.together.masks, self.splits[a], self.splits[b], self.splits[third], self.together.sizes):
            if not x or not y:
                continue
            on = month & with_third
            x1, y1 = (on & with_a).bit_count(), (on & with_b).bit_count()
            for days, m, p, q in ((on, z, x1, y1), (month ^ on, n - z, x - x1, y - y1)):
                if p and q and m > 1:
                    shared += (days & both).bit_count()
                    expected += p * q / m
                    spread += p * q * (m - p) * (m - q) / (m * m * (m - 1))
        return chance((shared - expected) / math.sqrt(spread)) if spread and shared > expected else 1

    def all_at_once(self, trio):
        """Whether each one turns up more on days with the other two than it does usually."""
        days, total = self.days(trio).bit_count(), len(self.blocks)
        return days >= FEWEST and all(
            days * total >= LINKED * self.masks[one].bit_count() * self.days([t for t in trio if t != one]).bit_count()
            for one in trio)

    def by_luck(self, group):
        """On how many days they'd all turn up if none had anything to do with the others."""
        return sum(math.prod(counts) / n ** (len(group) - 1)
                   for n, *counts in zip(self.together.sizes, *(self.splits[tick] for tick in group)))

    def strength(self, group, days):
        """How surprising it is, so that a big group on many days comes before a rare one."""
        return days * math.log(days / self.by_luck(group))

    def trio_chance(self, trio):
        """How likely luck is to explain a trio, going by the weakest link in it."""
        a, b, c = trio
        if self.rarely_apart(trio):
            return max(self.odds[frozenset(two)] for two in combinations(trio, 2))
        worst = 0
        for x, y, z in ((a, b, c), (a, c, b), (b, c, a)):
            worst = max(worst, self.linked_beyond(x, y, z))
            if worst > LUCK:  # it can't be kept now, and this is the slow part
                break
        return worst

    def trios(self):
        """{trio: whether luck doesn't explain it}, for the likeliest ones."""
        order = {tick: i for i, tick in enumerate(self.masks)}
        likely = []
        for a in self.masks:
            later = [tick for tick in self.friends.get(a, ()) if order[tick] > order[a]]
            for b, c in combinations(sorted(later, key=order.get), 2):
                if c in self.friends[b] and self.all_at_once((a, b, c)):
                    likely.append((a, b, c))
        if len(likely) > MOST_TRIOS:
            likely = sorted(likely, key=lambda trio: self.strength(trio, self.days(trio).bit_count()))[-MOST_TRIOS:]
        rows = [{"group": trio, "chance": self.trio_chance(trio)} for trio in likely]
        kept = stand_out(rows)
        self.cutoff = kept[-1]["chance"] if kept else 0
        kept = {frozenset(row["group"]) for row in kept}
        return {group: group in kept for group in (frozenset(row["group"]) for row in rows)}

    def is_trio(self, trio):
        if trio not in self.known:  # it wasn't among the likeliest
            members = sorted(trio)
            self.known[trio] = self.all_at_once(members) and self.trio_chance(members) <= self.cutoff
        return self.known[trio]

    def grow(self, group):
        """The group with one more in it, or None if nobody else belongs.

        Whoever joins has to be linked to everyone there, and make a trio with at least half of
        the twos, so a thing that others only meet through stays out. They have to be there more
        than usual when the rest are, on at least a third of those days."""
        days = self.days(group)
        least = max(FEWEST, days.bit_count() / 3)
        sizes = {tick: (days & self.masks[tick]).bit_count() for tick in set.intersection(*(self.friends[t] for t in group))}
        twos = [frozenset(two) for two in combinations(group, 2)]
        for tick in sorted((t for t in sizes if sizes[t] >= least), key=lambda t: (-sizes[t], t)):
            if 2 * sum(self.is_trio(two | {tick}) for two in twos) < len(twos):
                continue
            result = self.together.compare((days, self.together.split(days)), (self.masks[tick], self.splits[tick]))
            if result and result["times"] >= LINKED and result["chance"] <= LUCK / len(sizes):
                return group | {tick}
        return None

    def find(self, pairs):
        """All the groups, strongest first. Some are nearly the same as others."""
        self.friends, self.odds = {}, {}
        for row in pairs:
            if row["times"] > 1:  # all_at_once() asks for more, but of the three together
                self.friends.setdefault(row["a"], set()).add(row["b"])
                self.friends.setdefault(row["b"], set()).add(row["a"])
                self.odds[frozenset((row["a"], row["b"]))] = row["chance"]
        self.known = self.trios()
        grown, found = {}, set()  # different trios soon grow into the same group
        for group in [trio for trio, holds in self.known.items() if holds]:
            while group:
                if group not in grown:
                    grown[group] = self.grow(group) if len(group) < BIGGEST_GROUP else None
                last, group = group, grown[group]
            found.add(last)
        # Part of a bigger group isn't shown by itself.
        found = {group for group in found if not any(group < other for other in found)}
        rows = []
        for group in found:
            members = sorted(group, key=lambda tick: (-self.masks[tick].bit_count(), tick))
            days = self.days(group).bit_count()
            rows.append({"group": members, "mask": self.days(group), "days": days, "luck": self.by_luck(members),
                         "strength": self.strength(members, days)})
        return sorted(rows, key=lambda row: (-row["strength"], row["group"]))


def distinct(rows):
    """The strongest groups, leaving out any that's mostly the same as a stronger one."""
    kept, used = [], Counter()
    for row in rows:
        group = set(row["group"])
        if len(kept) < MOST_GROUPS and all(used[tick] < PAIRS_EACH for tick in group) \
                and all(2 * len(group & set(k["group"])) <= min(len(group), len(k["group"])) for k in kept):
            used.update(group)
            kept.append(row)
    return kept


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


_links = {}  # what Log.links() last found


class Log:
    """The days worth comparing, and what was on them."""

    def __init__(self, stats, span, today):
        if span not in RANGES:
            raise ValueError("Choose all, year or season.")
        self.days, self.found, self.ticks = [], [], []
        self.began = stats.first_entry()
        if not self.began or self.began > today:
            self.began = None
        elif RANGES[span]:
            self.began = max(self.began, today - timedelta(days=RANGES[span] - 1))
        self.spread = Counter()  # how many days got each rating, whether or not anything was ticked
        settle = settler(stats.diary.groups())
        for day in days_between(self.began, today) if self.began else ():
            facts = stats.day(day)
            if facts.get("rating") is not None:
                self.spread[facts["rating"]] += 1
            ticked = settle({k: v for k, v in facts.get("ticked", {}).items() if k in settle.keys})
            # A day with nothing ticked says nothing about what was or wasn't done.
            if any(ticked.values()):
                self.days.append(day)
                self.found.append(facts)
                self.ticks.append({(key, name) for key, names in ticked.items() for name in names})
        self.months = [(day.year, day.month) for day in self.days]
        self.rated = [i for i, facts in enumerate(self.found) if facts.get("rating") is not None]
        self.ratings = [self.found[i]["rating"] for i in self.rated]
        position = {day: i for i, day in enumerate(self.days)}
        self.before = [position.get(day - timedelta(days=1)) for day in self.days]
        self.counts = Counter(tick for ticked in self.ticks for tick in ticked)
        self.kinds = {}

    def on(self, key):
        """For each day, what was on it of a kind in topics.py."""
        if key not in self.kinds:
            self.kinds[key] = things(self.days, self.found, key)
        return self.kinds[key]

    def has(self, tick):
        """For each day, whether it had this. None if nobody knows, as on days with no places at all."""
        key, name = tick
        if key in KINDS:
            return [None if names is None else name in names for names in self.on(key)]
        return [tick in ticked for ticked in self.ticks]

    def same_day(self, has):
        rows = [(rating, has[i], self.months[i]) for rating, i in zip(self.ratings, self.rated) if has[i] is not None]
        return compare(*zip(*rows)) if rows else None

    def day_after(self, has):
        """How the next day is rated. To look at that, the day before has to be known too.

        Things done two days running would show up here twice, so days are only compared with
        others where it was, or wasn't, done again."""
        rows = [(rating, has[self.before[i]], (self.months[i], has[i])) for rating, i in zip(self.ratings, self.rated)
                if self.before[i] is not None and has[self.before[i]] is not None]
        return compare(*zip(*rows)) if rows else None

    def masks(self):
        """{what was ticked on enough days: the days it was on, as bits}. Goals are left out."""
        found = {tick: 0 for tick, n in self.counts.items() if n >= FEWEST and tick[0] != GOALS}
        for i, ticked in enumerate(self.ticks):
            for tick in ticked & found.keys():
                found[tick] |= 1 << i
        return found

    def links(self):
        """What turns up together, or apart, too often for luck: (pairs, pairs that avoid each other, groups).

        This is the slow part, so it's only worked out again when something it uses has changed."""
        places = (frozenset(facts.get("places", ())) for facts in self.found)
        key = hash((tuple(self.days), tuple(map(frozenset, self.ticks)), tuple(places)))
        if key not in _links:
            while len(_links) >= len(RANGES):
                del _links[next(iter(_links))]
            _links[key] = self.find_links()
        return _links[key]

    def find_links(self):
        everything = Groups(self.months, self.masks())
        pairs = everything.pairs()
        groups = [{**row, "rows": list(range(len(self.days)))} for row in everything.find(pairs)]
        # Places are only known on some days, so groups with a place in them only look at those.
        known = [i for i, facts in enumerate(self.found) if facts.get("places")]
        masks = Counter()
        for n, i in enumerate(known):
            for tick in self.ticks[i]:
                if tick[0] != GOALS:
                    masks[tick] |= 1 << n
            for name in self.found[i]["places"]:
                masks["@places", name] |= 1 << n
        masks = {tick: mask for tick, mask in masks.items() if mask.bit_count() >= FEWEST}
        if any(tick[0] == "@places" for tick in masks):
            outings = Groups([self.months[i] for i in known], masks)
            groups += [{**row, "rows": known} for row in outings.find(outings.pairs())
                       if any(tick[0] == "@places" for tick in row["group"])]
        groups.sort(key=lambda row: (-row["strength"], row["group"]))
        return ([row for row in pairs if row["times"] >= LINKED], [row for row in pairs if row["times"] <= 0.6], groups)

    def show_groups(self, groups):
        """The ones worth showing, with how their days are rated if there are enough of them."""
        shown = []
        for row in distinct(groups):
            has = [None] * len(self.days)
            for n, i in enumerate(row["rows"]):
                has[i] = bool(row["mask"] >> n & 1)
            shown.append({"group": row["group"], "days": row["days"], "luck": row["luck"], "rating": self.same_day(has)})
        clear = stand_out([row["rating"] for row in shown if row["rating"]])
        for row in shown:
            if row["rating"]:
                gap = abs(row["rating"]["rated"] - row["rating"]["usual"])
                row["rating"] = {**row["rating"], "clear": row["rating"] in clear and gap >= SMALLEST_GAP}
        return shown

    def charts(self, rows, values, span):
        """How `values`, one for each of the days in `rows`, change with the weather, sleep and so on."""
        months = [self.months[i] for i in rows]
        years = [self.days[i].year for i in rows]

        def chart(name_of, order, blocks=months):
            return bars(values, [name_of(self.days[i], self.found[i]) for i in rows], blocks, order)

        made = {
            "sky": chart(lambda day, facts: facts.get("sky"), SKIES),
            "heat": chart(lambda day, facts: band(facts.get("high"), HEAT), [name for _, name in HEAT], years),
            "sleep": chart(lambda day, facts: band(facts.get("sleep"), SLEEP), [name for _, name in SLEEP]),
            "steps": chart(lambda day, facts: band(facts.get("steps"), STEPS), [name for _, name in STEPS]),
            "weekday": chart(lambda day, facts: WEEKDAYS[day.weekday()], WEEKDAYS),
            "month": chart(lambda day, facts: MONTHS[day.month - 1], MONTHS, years) if span == "all" else None,
        }
        return {name: found for name, found in made.items() if found}

    def amount_chart(self, name):
        values = amounts(self.days, self.found, name)
        names, order = bands([values[i] for i in self.rated], AMOUNTS[name][2])
        return bars(self.ratings, names, [self.months[i] for i in self.rated], order)

    def compare_kind(self, key):
        """[(name, how days with it are rated)] for the commonest of a kind."""
        on = self.on(key)
        known = [j for j, i in enumerate(self.rated) if on[i] is not None]
        days = {}
        for row, j in enumerate(known):
            for name in on[self.rated[j]]:
                days.setdefault(name, []).append(row)
        common = sorted((name for name in days if len(days[name]) >= FEWEST), key=lambda name: (-len(days[name]), name))
        usual = Usual([self.ratings[j] for j in known], [self.months[self.rated[j]] for j in known])
        return [(name, usual.compare(days[name])) for name in common[:MOST_OF_A_KIND]]

    def coverage(self, topic):
        """Since when there's anything on a topic, and on how many rated days."""
        there = [any(facts.get(fact) is not None for fact in FACTS[topic]) for facts in self.found]
        first = next((day for day, had in zip(self.days, there) if had), None)
        return {"from": first.isoformat() if first else None, "rated": sum(there[i] for i in self.rated)}


def trends(stats, span, today):
    """Everything the Trends tab shows."""
    log = Log(stats, span, today)
    if not log.began:
        return {"shape": SHAPE, "range": span, "rated": 0}
    ratings = log.ratings

    # Everything that's compared with ratings goes in one list, whatever its topic, because the more
    # that's tried, the more turns up by luck.
    results = []

    def note(topic, key, name, when, result):
        if result:
            results.append({"topic": topic, "key": key, "name": name, "when": when, **result})

    for tick in [tick for tick, n in log.counts.items() if n >= FEWEST]:
        has = log.has(tick)
        note("doing", *tick, "same", log.same_day(has))
        note("doing", *tick, "after", log.day_after(has))
    own_charts = log.charts(log.rated, ratings, span)
    topics = {}
    for topic, (own, measured, kinds) in TOPICS.items():
        charts = {name: own_charts[name] for name in own if name in own_charts}
        charts.update((name, made) for name in measured if (made := log.amount_chart(name)))
        topics[topic] = {"charts": charts, **(log.coverage(topic) if topic in FACTS else {"from": log.began.isoformat(), "rated": len(ratings)})}
        for key in kinds:
            for name, result in log.compare_kind(key):
                note(topic, key, name, "same", result)
    charts = [chart for found in topics.values() for chart in found["charts"].values()]
    kept = {id(row) for row in stand_out([*results, *charts])}
    for chart in charts:
        chart["clear"] = id(chart) in kept
    results = [row for row in results if id(row) in kept and abs(row["rated"] - row["usual"]) >= SMALLEST_GAP]
    results.sort(key=lambda row: -abs(row["rated"] / row["usual"] - 1))

    def lifts(topic, better):
        return [row for row in results if row["topic"] == topic and row["when"] == "same"
                and (row["rated"] > row["usual"]) == better][:MOST_ROWS]

    topics = {"doing": {"charts": {}, "from": log.began.isoformat(), "rated": len(ratings)}, **topics}
    for topic, found in topics.items():
        found.update(better=lifts(topic, True), worse=lifts(topic, False))

    masks = log.masks()
    together, apart, groups = log.links()

    # What gets done in which weather, only looking at days when the weather is known.
    outside = [i for i, facts in enumerate(log.found) if facts.get("sky")]
    weather = Togetherness([log.months[i] for i in outside])
    kinds = {
        "clear": lambda f: f["sky"] == "clear", "rain": lambda f: f["sky"] == "rain", "snow": lambda f: f["sky"] == "snow",
        "hot": lambda f: (f["high"] or 0) >= 22, "cold": lambda f: f["high"] is not None and f["high"] <= 5,
    }
    habits = []
    skies = {kind: sum(1 << n for n, i in enumerate(outside) if test_day(log.found[i])) for kind, test_day in kinds.items()}
    for tick in masks:
        mask = sum(1 << n for n, i in enumerate(outside) if tick in log.ticks[i])
        done = mask, weather.split(mask)
        for kind, sky in skies.items():
            result = weather.compare(done, (sky, weather.split(sky)))
            if result:
                habits.append({"sky": kind, "key": tick[0], "name": tick[1], **result})
    habits = [row for row in stand_out(habits) if not 0.8 < row["times"] < 1.25]

    listed = [[*tick, n] for tick, n in log.counts.items()]
    for key in KINDS:
        counts = Counter(name for names in log.on(key) for name in names or ())
        listed += [[key, name, n] for name, n in counts.most_common(MOST_OF_A_KIND) if n >= FEWEST]
    return {
        "shape": SHAPE, "range": span, "from": log.began.isoformat(), "rated": len(ratings),
        "average": sum(ratings) / len(ratings) if ratings else None,
        "spread": sorted(log.spread.items()),
        "timeline": timeline([log.days[i] for i in log.rated], ratings, span == "season"),
        "topics": topics,
        "after": [row for row in results if row["when"] == "after"][:MOST_ROWS],
        "groups": log.show_groups(groups), "together": spaced_out(together), "apart": spaced_out(apart)[:6],
        "weather": habits[:MOST_ROWS],
        "things": sorted(listed, key=lambda row: (-row[2], row[1])),
    }


def trends_of(stats, span, today, key, name):
    """The same for one activity, person, game, goal, or anything of a kind in topics.py."""
    log = Log(stats, span, today)
    tick = key, name
    has = log.has(tick)
    known = [i for i, had in enumerate(has) if had is not None]
    on = [log.days[i] for i in known if has[i]]
    weekly = span == "season"
    often = Counter(day - timedelta(days=day.weekday()) if weekly else day.replace(day=1) for day in on)
    logged = Counter(log.days[i] - timedelta(days=log.days[i].weekday()) if weekly else log.days[i].replace(day=1) for i in known)
    answer = {
        "range": span, "key": key, "name": name, "fewest": FEWEST, "days": len(on), "known": len(known),
        "first": on[0].isoformat() if on else None, "last": on[-1].isoformat() if on else None,
        "often": [[start.isoformat(), often[start], n] for start, n in sorted(logged.items())],
        "same": None, "after": None, "groups": [], "together": [], "apart": [], "charts": {},
    }
    if not FEWEST <= len(on) < len(known):  # too few, or every single day, so there's nothing to compare
        return answer
    for when, result in (("same", log.same_day(has)), ("after", log.day_after(has))):
        if result:
            # Only one thing is being looked at here, so there's nothing to allow for.
            clear = result["chance"] <= LUCK and abs(result["rated"] - result["usual"]) >= SMALLEST_GAP
            answer[when] = {**result, "clear": clear}

    def about_this(rows):
        return [{**row, "a": row["b"], "b": row["a"]} if row["b"] == tick else row
                for row in rows if tick in (row["a"], row["b"])]

    # These have to stand out among everything, so they agree with the full lists.
    together, apart, groups = log.links()
    together, apart = about_this(together), about_this(apart)
    groups = log.show_groups([row for row in groups if tick in row["group"]])
    usual = len(on) / len(known)
    charts = log.charts(known, [int(has[i]) for i in known], span)
    for chart in charts.values():
        chart["clear"] = chart["chance"] <= 0.01  # there are only a few of these
        chart["bars"] = [[label, n, min(1, max(0, usual + gap))] for label, n, gap in chart["bars"]]
    return {**answer, "groups": groups, "together": together[:MOST_ROWS], "apart": apart[:MOST_ROWS], "usual": usual, "charts": charts}
