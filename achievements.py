"""Milestones such as 1,000 days in a row, worked out from the diary folder. It only reads.

Nothing is stored about what has been earned. Every day is gone through in order each time, so days
filled in later count, and each milestone gets the day it was really reached."""

from datetime import date, timedelta

from stats import days_between
from store import GOALS, settler

STREAK = (3, 7, 14, 30, 50, 100, 200, 365, 500, 750, 1000, 1500, 2000, 2500, 3000, 4000, 5000, 7500, 10000)
DAYS = (1, 10, 50, 100, 250, 500, 1000, 1500, 2000, 2500, 3000, 4000, 5000, 7500, 10000)
FEW = (1, 5, 10, 25, 50, 100, 250, 500, 1000)
SOME = (10, 25, 50, 100, 250, 500, 1000, 2500, 5000, 10000)
MANY = (100, 500, 1000, 5000, 10000, 25000, 50000, 100000, 250000, 500000, 1000000)
HOURS = (1, 10, 50, 100, 250, 500, 1000, 2500, 5000, 10000)

# id: (icon, name, what one or more of it is called, the milestones), in the order they're shown.
# SECTIONS below says which heading each goes under.
TRACKS = {
    "streak": ("🔥", "Diary streak", "days in a row", STREAK),
    "written": ("📅", "Days written", "days", DAYS),
    "words": ("✍️", "Words written", "words", (1000, *MANY[3:], 2500000, 5000000)),
    "perfect": ("🌟", "Days rated 10", "days", FEW),
    "people": ("👥", "Different people", "people", SOME),
    "played": ("🎲", "Different games logged", "games", SOME),
    "songs": ("🎵", "Different songs of the day", "songs", SOME),
    "music": ("🎧", "Songs listened to", "plays", MANY),
    "artists": ("🎤", "Different artists", "artists", SOME),
    "games": ("🎮", "Time in games", "hours", HOURS),
    "watching": ("🎬", "Films and TV", "hours", HOURS),
    "steps": ("👟", "Steps", "steps", (10000, 100000, 500000, 1000000, 2500000, 5000000, 10000000, 25000000, 50000000)),
    "best": ("🏃", "Most steps in a day", "steps", (5000, 10000, 15000, 20000, 25000, 30000, 40000, 50000)),
    "workouts": ("💪", "Workouts", "workouts", FEW),
    "distance": ("🧭", "Distance travelled", "km", MANY),
    "places": ("📍", "Different places", "places", SOME),
    "github": ("💻", "GitHub", "commits", SOME),
}

SECTIONS = {
    "Streaks": ("streak",),
    "Writing": ("written", "words", "perfect"),
    "People and places": ("people", "places", "distance"),
    "Music, games and films": ("songs", "music", "artists", "played", "games", "watching"),
    "Moving": ("steps", "best", "workouts"),
    "Making": ("github",),
}
SECTION_OF = {key: section for section, keys in SECTIONS.items() for key in keys}


class Track:
    """One thing that's counted, and the day it got to each of its milestones."""

    def __init__(self, steps):
        self.steps = steps
        self.best = 0
        self.reached = []

    def reach(self, value, day):
        self.best = max(self.best, value)
        while len(self.reached) < len(self.steps) and self.best >= self.steps[len(self.reached)]:
            self.reached.append(day.isoformat())


class Total(Track):
    def add(self, n, day):
        self.reach(self.best + n, day)


class Different(Track):
    def __init__(self, steps):
        super().__init__(steps)
        self.seen = set()

    def add(self, names, day):
        self.seen.update(name.casefold() for name in names)
        self.reach(len(self.seen), day)


class Streak(Track):
    """The longest run of days counts, so breaking a streak doesn't take anything away."""

    def __init__(self, steps):
        super().__init__(steps)
        self.last, self.run = None, 0

    def add(self, day):
        self.run = self.run + 1 if self.last == day - timedelta(days=1) else 1
        self.last = day
        self.reach(self.run, day)

    def current(self, today):
        """Today doesn't break a streak until it's over."""
        return self.run if self.last and self.last >= today - timedelta(days=1) else 0


def recorded_days(root, today):
    """Every day with a folder, up to today."""
    found = set()
    for path in root.glob("[0-9][0-9][0-9][0-9]/[0-9][0-9]/[0-9][0-9]"):
        try:
            found.add(date(*map(int, path.parts[-3:])))
        except ValueError:
            pass  # not a real date
    return {day for day in found if day <= today}


def achievements(stats, today):
    """Each track that has got anywhere: what it's at, and the day each milestone was reached."""
    diary = stats.diary
    groups = diary.groups()
    settle = settler(groups)
    kinds = {kind: {g["key"] for g in groups if kind in (g["key"], *g["aliases"])} for kind in ("people", "games")}

    tracks = {}
    for key, (_, _, unit, steps) in TRACKS.items():
        different = key in ("people", "played", "songs", "artists", "places")
        tracks[key] = Streak(steps) if unit == "days in a row" else Different(steps) if different else Total(steps)
    goals = {g["name"]: g for group in groups if group["key"] == GOALS for g in group["items"]}
    streaks = {name: Streak(STREAK) for name in goals}

    # Days a streak brought from another app covers count as done, as in Diary.streaks.
    covered = {}
    for name, (after, end) in diary.carried(goals.values()).items():
        for day in days_between(after + timedelta(days=1), min(end, today)):
            covered.setdefault(day, set()).add(name)

    minutes = {"games": 0, "watching": 0}
    recorded = recorded_days(diary.root, today)
    for day in sorted(recorded | covered.keys()):
        found = stats.day(day) if day in recorded else {}
        ticks = settle({k: v for k, v in found.get("ticked", {}).items() if k in settle.keys})
        if found.get("filled") or any(ticks.values()):
            tracks["streak"].add(day)
            tracks["written"].add(1, day)
        for name in covered.get(day, set()) | (set(ticks.get(GOALS, [])) & streaks.keys()):
            streaks[name].add(day)
        tracks["words"].add(found.get("words", 0), day)
        tracks["perfect"].add(found.get("rating") == 10, day)
        for track, kind in (("people", "people"), ("played", "games")):
            tracks[track].add([name for key in kinds[kind] for name in ticks.get(key, [])], day)
        tracks["songs"].add([found["song"]] if found.get("song") else [], day)
        music = found.get("music", {})
        tracks["music"].add(sum(music.values()), day)
        tracks["artists"].add([name.rpartition(" by ")[2] for name in music if " by " in name], day)
        for name in minutes:
            minutes[name] += sum(found.get(name, {}).values())
            tracks[name].reach(minutes[name] // 60, day)
        tracks["steps"].add(int(found.get("steps") or 0), day)
        tracks["best"].reach(int(found.get("steps") or 0), day)
        tracks["distance"].add(found.get("distance") or 0, day)
        tracks["places"].add(found.get("places", {}), day)
        for name in ("workouts", "github"):
            tracks[name].add(sum(found.get(name, {}).values()), day)

    def describe(key, icon, name, unit, track):
        streak = isinstance(track, Streak)
        ahead = track.steps[len(track.reached):]
        return {"id": key, "section": SECTION_OF.get(key, "Streaks"), "icon": icon, "name": name, "unit": unit, "value": int(track.best),
                "now": track.current(today) if streak else int(track.best), "streak": streak,
                "reached": [list(pair) for pair in zip(track.steps, track.reached)],
                "next": ahead[0] if ahead else None, "ahead": list(ahead)}

    listed = [describe(key, *TRACKS[key][:3], track) for key, track in tracks.items()]
    # A hidden goal is one that was given up, so it's only here for what it earned.
    listed[1:1] = [describe(f"goal {name}", goals[name]["icon"] or "✅", name, "days in a row", track)
                   for name, track in streaks.items() if track.reached or not goals[name]["hidden"]]
    return [track for track in listed if track["value"] or track["id"] == "streak"]
