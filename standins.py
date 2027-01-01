"""Stands in for the people and groups on Discord, WhatsApp and Instagram, and the servers, when a summary is written by Claude.

The collector gives each a name such as Friend-3, and keeps who's who in the diary's .aboleth folder.
That list is never sent. A name that isn't on it is sent as "someone". Ask sends the real names, with Names.
"""

import json
import re
from collections import Counter

FILE = "discord_names.json"  # WhatsApp's and Instagram's are in it too, with an @ in their ids
KINDS = ("Friend", "Group", "Channel", "Server")
STAND_IN = re.compile(rf"\b(?:{'|'.join(KINDS)})-\d+\b")
UNKNOWN = "someone"
NAMELESS = (UNKNOWN, "group chat", "unknown server")  # what the collector calls things without a name
_CHAT = re.compile(r"(\d\d:\d\d (?:to \d\d:\d\d )?)(.+)(: \d+ messages?)")
_CALL = re.compile(r"(\d\d:\d\d Call with )(.+)( \((?:\d+h )?\d+m\))")
_WORD, _LETTER = re.compile(r"\w+|[^\w\s]"), re.compile(r"\w")
_CODE = re.compile(r"<(?:(@!?|#|@&)(\d+)|a?:(\w+):\d+|t:\d+(?::\w)?|/[^:>]+:\d+)>")
_LINK = re.compile(r"\b(?:https?://|www\.)([^\s/<>?#]+)[^\s<>]*", re.IGNORECASE)
_MENTION = re.compile(r"(?<![\w.])@(\d{6,})\b")  # someone on WhatsApp
_SPOT = re.compile(r"-?\d{1,3}\.\d{3,}°?\s*[NSns]?\s*[,;/ ]\s*-?\d{1,3}\.\d{3,}°?")
# Words that are given names too. They only count as a name when written just like it.
GIVEN = frozenset("art bill dawn drew faith frank grace grant hope jack joy king mark max may mike miss pat ray rich rob rose star sue "
                  "summer will".split())
# Words that people call themselves and that say nothing about who it is. They never count.
ORDINARY = GIVEN | frozenset("""\
a am an and are as at be big bot boy but can cat cool dark day did do dog dr for from game gamer games general get girl go good
guy had has have he her here hi him his how i if in is it just lad lady little lol lord love me mr mrs my new nice no not now of
ok old on one or our out queen real red she sky so sir some someone that the their them then there they this to true up us we
well what when who why with yes you your""".split())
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

    `known` is {"ids": {kind and the id on Discord, WhatsApp or Instagram: stand-in}, "names": {stand-in: real name},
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
        """What to call it in discord.md, whatsapp.md or instagram.md."""
        stand_in = self.known["ids"].get(f"{kind} {number}")
        return label(self.known, stand_in) if stand_in else UNKNOWN


def link(known, contacts):
    """What a register knows, with the names that were chosen on the Contacts page in place of the ones in the apps.

    `contacts` is what Contacts.read() gives. The accounts of one person go by one stand-in, "same" says which
    stand-ins those were, and every name they went by is still looked for in what's sent to Claude."""
    found = {key: dict(value) for key, value in known.items()}
    found["same"], chosen = {}, {}
    for contact in contacts:
        name = " ".join(contact["name"].replace(",", " ").split())  # a comma would make it two people in a call
        ids = [account["id"] for accounts in contact["accounts"].values() for account in accounts]
        theirs = {s for number in ids if (s := known["ids"].get(f"Friend {number}"))} - chosen.keys()
        if not theirs or not name:
            continue
        first = min(theirs, key=lambda s: int(s.partition("-")[2]))
        chosen.update(dict.fromkeys(theirs, name))
        found["same"].update(dict.fromkeys(theirs, first))
        names = [name, *contact["aliases"], *(n for s in sorted(theirs) for n in (known["names"][s], *known["also"].get(s, ())))]
        found["also"][first] = [n for n in dict.fromkeys(names) if n not in (name, UNKNOWN)]
    taken = {name.casefold() for name in chosen.values()}
    for stand_in, name in known["names"].items():
        if stand_in in chosen:
            found["names"][stand_in] = chosen[stand_in]
        elif name.casefold() in taken and stand_in.startswith(("Friend", "Group")):  # someone else, who can't look like them
            other = next((n for n in known["also"].get(stand_in, ()) if n.casefold() != name.casefold() and "," not in n), None)
            found["names"][stand_in] = f"{name} ({other or 'someone else'})"
    found["ids"] = {key: found["same"].get(s, s) for key, s in known["ids"].items()}
    return found


def app_of(number):
    """Which app an id is from."""
    return "instagram" if number.endswith("instagram") else "whatsapp" if "@" in number else "discord"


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
        self.names, self.ids, self.servers = known["names"], known["ids"], known["servers"]
        self.also = known.get("also", {})  # stand-in: the other names it goes by
        self.same = known.get("same", {})  # stand-in: the one that's used for all of that person's accounts
        # {app: {name in its file: stand-in}}. The first of a name wins, and the same name on another app is someone else.
        there = {}
        for key, s in self.ids.items():
            there.setdefault(app_of(key), set()).add(s)
        self.labels = {app: {label(known, s): self._whole(s) for s in reversed(self.names) if s in found} for app, found in there.items()}
        self.me = None  # their own id, which has no stand-in
        self._said = None  # what to take out of messages, worked out when it's first needed

    def _whole(self, stand_in):
        """With the server that it's in, if there is one."""
        return " in ".join(filter(None, [stand_in, self.servers.get(stand_in)]))

    def place(self, kind, number):
        """The stand-in for something by its id."""
        return self._whole(self.ids.get(f"{kind} {number}", UNKNOWN))

    def called(self, stand_in):
        """Every name something goes by."""
        return [self.names[stand_in], *self.also.get(stand_in, ())]

    def find(self, name, pattern=None):
        """The stand-ins for a name: itself, any of the names it goes by or, for a person, the start of one."""
        if match := STAND_IN.match(name):
            return self._merged([match[0]] if match[0] in self.names else [])
        same = [s for s in self.names if any(n.casefold() == name.casefold() for n in self.called(s))]
        return self._merged(same or [s for s in self.names if s.startswith("Friend") and pattern
                                     and any(pattern.match(n.replace("’", "'")) for n in self.called(s))])

    def _merged(self, found):
        """With one stand-in for each person, however many accounts they have."""
        return list(dict.fromkeys(self.same.get(s, s) for s in found))

    def label(self, name, app="discord"):
        return self.labels.get(app, {}).get(name, UNKNOWN)

    def lines(self, lines, app="discord"):
        """The lines of a discord.md, whatsapp.md or instagram.md. Any that aren't in the shape aboleth writes are left out."""
        found = []
        for line in lines:
            if match := _CHAT.fullmatch(line):
                found.append(f"{match[1]}{self.label(match[2], app)}{match[3]}")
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
        pairs = self.every_name() if names is None else {name: stand_in for stand_in, name in names.items()}
        return swap(text, {name: stand_in for name, stand_in in pairs.items() if not self._just_a_word(name)})

    def every_name(self):
        """{name: stand-in}, with the other names of anyone who's a contact, since what was written before can have those."""
        others = {name: s for s in set(self.same.values()) for name in self.also.get(s, ())}
        return {**others, **{name: self.same.get(s, s) for s, name in self.names.items()}}

    @staticmethod
    def _just_a_word(name):
        """Someone who was once mentioned may well go by "the"."""
        return name.casefold() in ORDINARY - GIVEN

    def _names_said(self):
        """{first word: [(name, stand-in, whether any case will do)]}, the longest first, for taking names out of messages.

        People also go by the first word of their name. A name that two people share is sent as "someone"."""
        whole, first = {}, {}
        for stand_in in self.names:
            if stand_in.startswith("Channel"):
                continue  # these are ordinary words, and the ones that are linked to have a code
            one = self.same.get(stand_in, stand_in)
            for name in self.called(stand_in):
                if name.casefold() in NAMELESS or len(name) < 2 or self._just_a_word(name):
                    continue
                whole.setdefault(name, set()).add(one)
                part = re.match(r"[^\W\d_]{3,}", name)
                if stand_in.startswith("Friend") and part and part[0] != name and part[0].casefold() not in ORDINARY:
                    first.setdefault(part[0], set()).add(one)
        found_in = {}
        for names in (first, whole):  # so that a whole name wins
            for name, found in names.items():
                # A server called Minecraft doesn't make every mention of the game one of it.
                loose = len(name) > 2 and name.casefold() not in ORDINARY and (" " in name or any(s.startswith("Friend") for s in found))
                new = next(iter(found)) if len(found) == 1 else UNKNOWN
                found_in.setdefault(_WORD.match(name)[0].casefold(), {})[name] = new, loose
        return {word: sorted(((name, *how) for name, how in names.items()), key=lambda n: -len(n[0]))
                for word, names in found_in.items()}

    def plain(self, text, show=str):
        """What someone wrote in a chat, on one line, with whoever is mentioned as a stand-in that's put through `show`.

        Links are cut down to the site, since the rest can hold names, places and keys."""
        def code(match):
            if match[2] and match[2] == self.me and match[1] in ("@", "@!"):
                return "you"
            if match[1]:
                kind = {"#": "Channel", "@&": "Role"}.get(match[1], "Friend")
                known = self.ids.get(f"{kind} {match[2]}")
                return show(known) if known else {"Friend": UNKNOWN, "Channel": "somewhere"}.get(kind, "a role")
            return f":{match[3]}:" if match[3] else "[a time or command]"

        text = _CODE.sub(code, _LINK.sub(lambda match: f"[link to {match[1].rpartition('@')[2]}]", text))
        text = _MENTION.sub(lambda match: show(s) if (s := self.ids.get(f"Friend {match[1]}@s.whatsapp.net")) else UNKNOWN, text)
        return _SPOT.sub("[coordinates]", " ".join(text.split()))

    def said(self, text):
        """The same with stand-ins for all the names that aboleth knows."""
        if self._said is None:
            self._said = self._names_said()
        text = self.plain(text)
        parts, done = [], 0
        for match in _WORD.finditer(text):  # word by word, because there can be thousands of names
            start = match.start()
            if start < done or (start and _LETTER.match(text[start - 1]) and _LETTER.match(text[start])):
                continue
            for name, new, loose in self._said.get(match[0].casefold(), ()):
                end = start + len(name)
                here = text[start:end]
                if (here == name or (loose and here.casefold() == name.casefold())) and not (
                        _LETTER.match(text[end:end + 1]) and _LETTER.match(name[-1])):
                    parts += [text[done:start], new]
                    done = end
                    break
        return "".join([*parts, text[done:]])


class Names(StandIns):
    """The reading side for Ask, which shows Claude the real names. Underneath, everyone still has a stand-in of
    their own, so two people with the same name can be told apart."""

    def __init__(self, root):
        super().__init__(root)
        numbers = {match[1] for key in self.ids if (match := re.fullmatch(r"Friend (\d+)@s\.whatsapp\.net", key))}
        self.endings, left = {}, numbers  # {whole phone number: as many of its last digits as it takes to tell it from the others}
        for length in range(4, 16):
            same = Counter(number[-length:] for number in numbers)
            self.endings.update({number: number[-length:] for number in left if same[number[-length:]] == 1})
            left = left - self.endings.keys()
        found = {}
        for stand_in in dict.fromkeys(self._merged(self.names)):
            if not stand_in.startswith("Channel"):
                found.setdefault(self.names[stand_in].casefold(), []).append(stand_in)
        self.real = {s: label({"names": self.names, "servers": self.servers}, s) for s in self.names}
        for name, same in found.items():
            # "You" is what the one who asks is called.
            for stand_in in same if len(same) > 1 or name == "you" else ():
                other = next((n for n in self.also.get(stand_in, ()) if n.casefold() != name), stand_in)
                self.real[stand_in] = f"{self.names[stand_in]} ({other})"
        self.real = {stand_in: self.short(name) for stand_in, name in self.real.items()}
        self.by_real = {name.casefold(): stand_in for stand_in, name in reversed(self.real.items())}

    def short(self, text):
        """With only the end of the phone number of anyone on WhatsApp, which is what they're called without a name."""
        return re.sub(r"\+(\d{6,})", lambda match: f"number ending {end}" if (end := self.endings.get(match[1])) else match[0], text)

    def name(self, place):
        """What to call something that place() gave."""
        return self.real.get(place.partition(" in ")[0], place)

    def find(self, name, pattern=None):
        """As before, with a name just as it was shown going first."""
        exact = self.by_real.get(name.casefold())
        return self._merged([exact]) if exact and name.casefold() != self.names[exact].casefold() else super().find(name, pattern)
