"""Stands in for the people, groups and servers on Discord when something is sent to Claude.

The collector gives each a name such as Friend-3, and keeps who's who in the diary's .aboleth folder.
That list is never sent. A name that isn't on it is sent as "someone".
"""

import json
import re

FILE = "discord_names.json"
KINDS = ("Friend", "Group", "Channel", "Server")
STAND_IN = re.compile(rf"\b(?:{'|'.join(KINDS)})-\d+\b")
UNKNOWN = "someone"
_CHAT = re.compile(r"(\d\d:\d\d (?:to \d\d:\d\d )?)(.+)(: \d+ messages?)")
_CALL = re.compile(r"(\d\d:\d\d Call with )(.+)( \((?:\d+h )?\d+m\))")
RULE = ("Names like Friend-1, Group-2, Channel-3 and Server-4 stand for real ones, which are put back afterwards. "
        "Copy them exactly, and never comment on them.")


def swap(text, pairs, any_case=False):
    """Change whole words and names, all in one go so that nothing is changed twice. `pairs` is {from: to}."""
    fold = str.casefold if any_case else str
    pairs = {fold(name): new for name, new in pairs.items() if name}
    if not pairs:
        return text
    names = "|".join(map(re.escape, sorted(pairs, key=len, reverse=True)))
    either = re.compile(rf"{STAND_IN.pattern}|(?<!\w)(?:{names})(?!\w)", re.IGNORECASE if any_case else 0)
    return either.sub(lambda match: pairs.get(fold(match[0]), match[0]), text)


def empty():
    return {"ids": {}, "names": {}, "servers": {}, "also": {}}


class Register:
    """The collector's side: gives out stand-ins, always the same one for the same thing.

    `known` is {"ids": {kind and Discord's id: stand-in}, "names": {stand-in: real name},
    "servers": {channel's stand-in: its server's}, "also": {stand-in: [other names it goes by]}}.
    """

    def __init__(self, known=None):
        self.known = {**empty(), **(known or {})}
        self.renamed = False  # whether something that already had a name got a new one
        self.counts = {kind: 0 for kind in KINDS}
        for stand_in in self.known["names"]:
            kind, _, n = stand_in.partition("-")
            self.counts[kind] = max(self.counts[kind], int(n))

    def give(self, kind, number, name, server=None, also=None, newest=True):
        """Note what something is called. Old names, with `newest` off, only count if there's no other.

        `also` is another name, such as a username. That and any earlier names are kept too."""
        key, names = f"{kind} {number}", self.known["names"]
        if key not in self.known["ids"]:
            self.counts[kind] += 1
            self.known["ids"][key] = f"{kind}-{self.counts[kind]}"
        stand_in = self.known["ids"][key]
        # Nothing at the start that would make a heading or a list of a line in a summary.
        name = re.sub(r"^[\s#>*-]+", "", " ".join(name.split())) or UNKNOWN
        others = [name, names.get(stand_in), " ".join((also or "").split())]
        if stand_in not in names or (newest and names[stand_in] != name):
            self.renamed = self.renamed or stand_in in names
            names[stand_in] = name
        known = self.known["also"].get(stand_in, [])
        new = {other for other in others if other and other != UNKNOWN} - {*known, names[stand_in]}
        if new:
            self.known["also"][stand_in] = [*known, *sorted(new)]
        if server and f"Server {server}" in self.known["ids"]:
            self.known["servers"][stand_in] = self.known["ids"][f"Server {server}"]

    def has(self, kind, number):
        return f"{kind} {number}" in self.known["ids"]

    def name(self, kind, number):
        """What to call it in discord.md."""
        stand_in = self.known["ids"].get(f"{kind} {number}")
        return label(self.known, stand_in) if stand_in else UNKNOWN


def label(known, stand_in):
    server = known["servers"].get(stand_in)
    return known["names"][stand_in] + (f" in {known['names'][server]}" if server else "")


class StandIns:
    """The reading side, for what goes to Claude and what comes back."""

    def __init__(self, root):
        try:
            known = json.loads((root / ".aboleth" / FILE).read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            known = empty()
        self.names = known["names"]
        self.labels = {label(known, s): " in ".join(filter(None, [s, known["servers"].get(s)])) for s in self.names}

    def label(self, name):
        return self.labels.get(name, UNKNOWN)

    def lines(self, lines):
        """The lines of a discord.md. Any that aren't in the shape aboleth writes are left out."""
        found = []
        for line in lines:
            if match := _CHAT.fullmatch(line):
                found.append(f"{match[1]}{self.label(match[2])}{match[3]}")
            elif match := _CALL.fullmatch(line):
                found.append(f"{match[1]}{', '.join(map(self.label, match[2].split(', ')))}{match[3]}")
        return found

    def used(self, text, material):
        """{stand-in: real name} for what's in the text, if it was in what was sent."""
        sent = set(STAND_IN.findall(material))
        return {s: self.names[s] for s in STAND_IN.findall(text) if s in sent and s in self.names}

    @staticmethod
    def show(text, names):
        """Put real names back."""
        return STAND_IN.sub(lambda match: names.get(match[0], match[0]), text)

    def hide(self, text, names=None):
        """Take real names out of something they were put back into. Every name there is, unless told which."""
        return swap(text, {name: stand_in for stand_in, name in (self.names if names is None else names).items()})
