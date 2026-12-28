"""What's chosen on the Settings page, kept in .aboleth/settings.json in the diary folder.

aboleth, in its container, and summarise.py, outside it, both read this file each time they need it, so a
switch counts straight away. No keys or passwords go in it: those stay in .env on the server.
"""

import copy
import json

from stats import Stats

# What Claude can be kept from seeing -> the files in a day's folder that it's in.
SEEN = {
    "spending": ("spending",),
    "health": ("sleep", "health", "heart"),
    "discord": ("discord",),
    "notes": ("annotations",),
}
# The parts of the Day tab that can be put away. Files added by hand always show.
SECTIONS = ("status", "summary", "sleep", "weather", "health", "heart", "calendar", "reminders", "places", "spending",
            "watching", "music", "games", "github", "files", "discord")
MOST_OLD = 500  # old days a night

# How things were before there was a settings page. With no number of old days, the one in crontab counts.
USUAL = {
    "claude": dict.fromkeys(SEEN, True),
    "summaries": {"on": True, "old": None},
    "page": {"hidden": [], "fun_facts": True, "on_this_day": True},
}


def _fits(section, name, value):
    if name == "old":
        return value is None or (type(value) is int and 0 <= value <= MOST_OLD)
    if name == "hidden":
        return isinstance(value, list) and all(part in SECTIONS for part in value)
    return type(value) is bool


class Settings:
    def __init__(self, diary):
        self.diary = diary
        self.path = diary.root / ".aboleth" / "settings.json"

    def read(self):
        """Every setting. If the file can't be made sense of, Claude sees and writes nothing until it's put right."""
        found = copy.deepcopy(USUAL)
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return found
        except (OSError, ValueError):
            saved = None
        if not isinstance(saved, dict):
            saved = {"claude": None, "summaries": None}
        for section, usual in found.items():
            part = saved.get(section, {})
            for name in usual:
                value = part.get(name, usual[name]) if isinstance(part, dict) else None
                if _fits(section, name, value) and isinstance(part, dict):
                    usual[name] = value
                elif section == "claude" or name == "on":
                    usual[name] = False
        return found

    def change(self, changes):
        """Set some of them, such as {"claude": {"spending": False}}, and return them all."""
        if not isinstance(changes, dict):
            raise ValueError("Those settings aren't in the right shape.")
        found = self.read()
        for section, part in changes.items():
            if section not in USUAL or not isinstance(part, dict):
                raise ValueError("There's no such setting.")
            for name, value in part.items():
                if name not in USUAL[section]:
                    raise ValueError("There's no such setting.")
                if not _fits(section, name, value):
                    raise ValueError("That setting can't be that.")
                found[section][name] = value
        self.diary._write(self.path, json.dumps(found, indent=1) + "\n")
        return found

    def kept_back(self):
        """The names of what Claude isn't to see."""
        return frozenset(name for name, seen in self.read()["claude"].items() if not seen)


def for_claude(diary, stats, kept_back):
    """(diary, stats) with nothing in them that's kept from Claude, so that whatever is worked out from them has none."""
    diary = diary.without({file for name in kept_back for file in SEEN[name]})
    return diary, (stats or Stats(diary)).of(diary)
