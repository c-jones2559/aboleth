"""The collected data, sorted into the topics of the Trends tab: what can be measured about a day,
and what can be on it. trends.py compares these with the ratings. It only reads."""

import re
from bisect import bisect_right
from datetime import timedelta

NEAR = timedelta(days=14)
SMALLEST_BAND = 10  # days

_EPISODE = re.compile(r"\s+-\s+s\d+e\d+\b.*", re.IGNORECASE)


def _artists(facts):
    return {name.rpartition(" by ")[2] for name in facts["music"]} - {""}


def _paid(name):
    return lambda facts: {item for item, pence in facts[name].items() if pence > 0}


# What can be on a day: {key: (the fact that has it, what that fact names)}. The @ keeps these apart
# from the groups in activities.md, which can be called anything.
KINDS = {
    "@workouts": ("workouts", lambda facts: set(facts["workouts"])),
    "@artists": ("music", _artists),
    "@watched": ("watching", lambda facts: {_EPISODE.sub("", name) for name in facts["watching"]}),
    "@played": ("games", lambda facts: set(facts["games"])),
    "@places": ("places", lambda facts: set(facts["places"])),
    "@kinds": ("kinds", _paid("kinds")),
    "@shops": ("shops", _paid("shops")),
    "@events": ("events", lambda facts: set(facts["events"])),
    "@repos": ("github", lambda facts: set(facts["github"])),
    "@chats": ("discord", lambda facts: {*facts["discord"], *facts["calls"]}),
    "@whatsapp": ("whatsapp", lambda facts: set(facts["whatsapp"])),
    "@instagram": ("instagram", lambda facts: set(facts["instagram"])),
}

# How much of something there was: {name: (the fact it's from, how much, how to say it)}.
AMOUNTS = {
    "exercise": ("workouts", lambda facts: sum(facts["workouts"].values()), "{}"),
    "heart": ("heart", lambda facts: facts["heart"], "{} bpm"),
    "plays": ("music", lambda facts: sum(facts["music"].values()), "{}"),
    "watched": ("watching", lambda facts: sum(facts["watching"].values()), "minutes"),
    "played": ("games", lambda facts: sum(facts["games"].values()), "minutes"),
    "distance": ("distance", lambda facts: facts["distance"], "{} km"),
    "visited": ("places", lambda facts: len(facts["places"]), "{}"),
    "spent": ("shops", lambda facts: max(0, sum(facts["shops"].values())) / 100, "£{}"),
    "events": ("calendar", lambda facts: facts["calendar"], "{}"),
    "reminders": ("reminders", lambda facts: facts["reminders"], "{}"),
    "commits": ("github", lambda facts: sum(facts["github"].values()), "{}"),
    "files": ("files", lambda facts: facts["files"], "{}"),
    "messages": ("discord", lambda facts: sum(facts["discord"].values()), "{}"),
    "chats": ("discord", lambda facts: len(facts["discord"]), "{}"),
    "calls": ("calls", lambda facts: sum(facts["calls"].values()), "minutes"),
    "whatsapp_messages": ("whatsapp", lambda facts: sum(facts["whatsapp"].values()), "{}"),
    "whatsapp_chats": ("whatsapp", lambda facts: len(facts["whatsapp"]), "{}"),
    "instagram_messages": ("instagram", lambda facts: sum(facts["instagram"].values()), "{}"),
    "instagram_chats": ("instagram", lambda facts: len(facts["instagram"]), "{}"),
}
# On a day with no file, these are unknown and not nothing.
MEASURED = {"heart", "distance", "places"}

# {topic: (charts of trends.py's own, amounts, kinds)}
TOPICS = {
    "when": (("weekday", "month"), (), ()),
    "weather": (("sky", "heat"), (), ()),
    "sleep": (("sleep",), (), ()),
    "body": (("steps",), ("exercise", "heart"), ("@workouts",)),
    "music": ((), ("plays",), ("@artists",)),
    "watching": ((), ("watched",), ("@watched",)),
    "games": ((), ("played",), ("@played",)),
    "places": ((), ("distance", "visited"), ("@places",)),
    "spending": ((), ("spent",), ("@kinds", "@shops")),
    "discord": ((), ("messages", "chats", "calls"), ("@chats",)),
    "whatsapp": ((), ("whatsapp_messages", "whatsapp_chats"), ("@whatsapp",)),
    "instagram": ((), ("instagram_messages", "instagram_chats"), ("@instagram",)),
    "plans": ((), ("events", "reminders"), ("@events",)),
    "work": ((), ("commits", "files"), ("@repos",)),
}
# The facts that show a topic has something collected.
FACTS = {"weather": ("sky", "high"), "sleep": ("sleep",), "body": ("steps", "heart", "workouts"), "music": ("music",),
         "watching": ("watching",), "games": ("games",), "places": ("places", "distance"), "spending": ("shops",),
         "discord": ("discord",), "whatsapp": ("whatsapp",), "instagram": ("instagram",), "plans": ("calendar", "reminders"), "work": ("github", "files")}


def covered(days, found, fact):
    """For each day, whether it's known what there was of something.

    Nothing gets written on a day with no music, so a missing file can mean none, or that nothing
    was collecting yet. It counts as none only with a file in the two weeks before and after."""
    there = [day for day, facts in zip(days, found) if facts.get(fact) is not None]
    if fact in MEASURED:
        return [bool(facts.get(fact)) if fact == "places" else facts.get(fact) is not None for facts in found]
    known = []
    for day in days:
        after = bisect_right(there, day)
        known.append(bool(after) and (there[after - 1] == day or
                                      (day - there[after - 1] <= NEAR and after < len(there) and there[after] - day <= NEAR)))
    return known


def things(days, found, key):
    """For each day, the names of this kind that were on it. None if nobody knows."""
    fact, names = KINDS[key]
    return [None if not known else names(facts) if facts.get(fact) is not None else set()
            for known, facts in zip(covered(days, found, fact), found)]


def amounts(days, found, name):
    fact, amount, _ = AMOUNTS[name]
    return [None if not known else amount(facts) if facts.get(fact) is not None else 0
            for known, facts in zip(covered(days, found, fact), found)]


def _round(value):
    """To two figures, as a number that's easy to read."""
    if value < 100:
        return round(value)
    size = 10 ** (len(str(int(value))) - 2)
    return round(value / size) * size


def _say(value, words):
    if words == "minutes":
        return f"{value // 60}h" + (f" {value % 60}m" if value % 60 else "") if value >= 60 else f"{value}m"
    return words.format(f"{value:,}")


def bands(values, words):
    """Sorts amounts into none, and about a third each of a little, some and a lot.

    Returns ([the band of each value], [the bands in order])."""
    some = sorted(value for value in values if value)
    if not some:
        return [None] * len(values), []
    cuts = []
    if len(some) >= 3 * SMALLEST_BAND:
        cuts = sorted({_round(some[len(some) * n // 3]) for n in (1, 2)})
        cuts = [cut for cut in cuts if cut > some[0]]
    names = []
    if not cuts:
        names = ["any"]
    else:
        if words == "{}":  # whole things can be counted: 1 to 3, 4, 5 or more
            edges = list(zip([some[0], *cuts], cuts))
            names = [f"{a:,}" if a == b - 1 else f"{a:,} to {b - 1:,}" for a, b in edges] + [f"{cuts[-1]:,} or more"]
        said = [_say(cut, words) for cut in cuts]
        names = names or [f"under {said[0]}", *(f"{a} to {b}" for a, b in zip(said, said[1:])), f"{said[-1]} or more"]
    # With only a few days of none, they'd be too few for a bar, so they go with the lowest.
    none = sum(value == 0 for value in values) >= SMALLEST_BAND or not cuts
    order = ["none", *names] if none else names
    return [None if value is None else "none" if not value and none else names[bisect_right(cuts, value)]
            for value in values], order
