"""Who's who: which accounts belong to one person, and which name on the list of people is theirs.

It's kept in contacts.md in the diary folder, with a heading for each person:

    ## Robin
    - person: Robin
    - discord: 1234567890 (pixelfox)
    - whatsapp: 1234567890@s.whatsapp.net (Robin B)
    - instagram: 1234567890@instagram (robin)

"person" is a name from the list of people in activities.md. Without one, the heading is only a nickname.
What's in brackets is there for whoever reads the file. Lines this can't read are left alone.

This only says what chats are called. Nothing here ever ticks anyone: that's for people who were talked to for real."""

import re
from collections import Counter

from stats import days_between
from store import Diary, is_list, resolver, settler

START = "# Contacts\n\nWhich accounts belong to who. See the README.\n"
KINDS = ("discord", "whatsapp", "instagram")
LONGEST = 60
LATEST, MOST = 5, 6  # days, and others who were there, on someone's page
_LINK = re.compile(r"\s*[-*]\s+(\w+)\s*:\s*(\S.*?)\s*")
_ACCOUNT = re.compile(r"([\w.+@:-]+)(?:\s+\((.*)\))?")


def one_line(text):
    return " ".join(str(text).split())


def parse(text):
    """(the lines before the first heading, [{name, person, accounts: {kind: [{id, name}]}, rest: [other lines]}])"""
    head, found = [], []
    for line in text.split("\n"):
        if line.startswith("## ") and line[3:].strip():
            found.append({"name": one_line(line[3:]), "person": "", "accounts": {kind: [] for kind in KINDS}, "rest": []})
            continue
        match = _LINK.fullmatch(line) if found else None
        kind = match and match[1].lower()
        account = _ACCOUNT.fullmatch(match[2]) if kind in KINDS else None
        if kind == "person" and not found[-1]["person"]:
            found[-1]["person"] = match[2]
        elif account:
            found[-1]["accounts"][kind].append({"id": account[1], "name": account[2] or ""})
        elif not found:
            head.append(line)
        elif line.strip():
            found[-1]["rest"].append(line)
    return head, found


def write(head, contacts):
    parts = ["\n".join(head).strip("\n")]
    for contact in contacts:
        lines = [f"## {contact['name']}"]
        if contact["person"]:
            lines.append(f"- person: {contact['person']}")
        for kind, accounts in contact["accounts"].items():
            lines += [f"- {kind}: {account['id']}" + (f" ({account['name']})" if account["name"] else "") for account in accounts]
        parts.append("\n".join([*lines, *contact["rest"]]))
    return "\n\n".join(filter(None, parts)) + "\n"


def people_in(groups):
    """The list of people in activities.md, as {name, items}, or None."""
    return next((group for group in groups if is_list(group) and "people" in (group["key"], *group["aliases"])), None)


class Contacts:
    def __init__(self, diary):
        self.diary = diary
        self.path = diary.root / "contacts.md"

    def _load(self):
        try:
            return parse(self.path.read_text(encoding="utf-8", errors="replace"))
        except FileNotFoundError:
            return START.split("\n"), []

    def read(self):
        """Every contact, called what they're called on the list of people now. "aliases" are their other names there."""
        people = people_in(self.diary.groups())
        items = {item["name"]: item for item in people["items"]} if people else {}
        now = resolver(items.values())
        found = []
        for contact in self._load()[1]:
            item = items.get(now([contact["person"]])[0])
            name = item["name"] if item else contact["person"] or contact["name"]
            found.append({"key": contact["name"], "name": name, "person": name if contact["person"] else "",
                          "aliases": list(item["aliases"]) if item else [], "accounts": contact["accounts"]})
        return found

    def name(self, kind, account):
        """What they chose to call an account, such as name("discord", "1234"), or None."""
        return next((c["name"] for c in self.read() if any(a["id"] == account for a in c["accounts"].get(kind, ()))), None)

    def save(self, key, name, person, accounts):
        """Add a contact, or change the one whose heading is `key`. `accounts` is {kind: [{id, name}]}."""
        name, person = (re.sub(r"^[#>*\s-]+", "", one_line(text)) for text in (name, person))
        name = person or name
        if not name:
            raise ValueError("Choose a person, or type a nickname.")
        if len(name) > LONGEST:
            raise ValueError(f"That name is too long. {LONGEST} letters is the most.")
        if not person and "," in name:  # it would be taken for two people in a call
            raise ValueError("A nickname can't have a comma in it.")
        tidy = {kind: [] for kind in KINDS}
        for kind, listed in accounts.items():
            if kind not in KINDS:
                raise ValueError("There's no such kind of account.")
            for account in listed:
                number = str(account["id"])
                if not _ACCOUNT.fullmatch(number) or len(number) > 100:
                    raise ValueError("That account isn't in the right shape.")
                if number not in [a["id"] for a in tidy[kind]]:
                    tidy[kind].append({"id": number, "name": one_line(account.get("name") or "")})
        if not any(tidy.values()):
            raise ValueError("Link at least one account.")
        for other in self.read():
            if other["key"] == key:
                continue
            if name.casefold() in (other["name"].casefold(), other["key"].casefold()):
                raise ValueError(f"There's already a contact called {other['name']}. Add the account to that one.")
            for kind, listed in tidy.items():
                for account in listed:
                    if account["id"] in [a["id"] for a in other["accounts"][kind]]:
                        raise ValueError(f"{account['name'] or 'That account'} is already linked to {other['name']}.")
        head, found = self._load()
        new = {"name": name, "person": person, "accounts": tidy, "rest": []}
        if key:
            spot = self._spot(found, key)
            new["rest"] = found[spot]["rest"]
            found[spot] = new
        else:
            found.append(new)
        Diary._write(self.path, write(head, found))

    def remove(self, key):
        head, found = self._load()
        del found[self._spot(found, key)]
        Diary._write(self.path, write(head, found))

    @staticmethod
    def _spot(found, key):
        for n, contact in enumerate(found):
            if contact["name"] == key:
                return n
        raise ValueError("That contact has changed, so open it again.")


def about(diary, stats, name, today, account=lambda kind, number: None):
    """Everything someone's own page shows, or None if there's nobody by that name.

    `account` is asked with a kind and an id, and gives what's known about the messages with it."""
    groups = diary.groups()
    people = people_in(groups)
    key = people["key"] if people else "people"
    item = next((item for item in (people["items"] if people else ()) if item["name"] == name), None)
    contact = next((c for c in Contacts(diary).read() if c["name"] == name), None)
    settle, began = settler(groups), stats.first_entry()
    with_them, others, ratings, usual, calls = [], Counter(), [], [], {}
    for day in days_between(began, today) if began else ():
        facts = stats.day(day)
        rating = facts.get("rating")
        if rating is not None:
            usual.append(rating)
        if contact and name in facts.get("calls", ()):
            calls[day] = facts["calls"][name] or 0
        there = settle({k: v for k, v in facts.get("ticked", {}).items() if k in settle.keys}).get(key, [])
        if name in there:
            with_them.append([day.isoformat(), rating])
            others.update(other for other in there if other != name)
            if rating is not None:
                ratings.append(rating)
    if not (item or contact or with_them):
        return None
    return {
        "name": name, "person": bool(item or with_them or contact["person"]), "contact": contact, "group": key,
        "aliases": item["aliases"] if item else [],
        "days": len(with_them), "first": with_them[0][0] if with_them else "", "latest": with_them[:-LATEST - 1:-1],
        "rating": sum(ratings) / len(ratings) if len(ratings) >= 3 else None, "usual": sum(usual) / len(usual) if usual else None,
        "others": others.most_common(MOST),
        "calls": {"days": len(calls), "minutes": sum(calls.values()), "last": max(calls).isoformat()} if calls else None,
        "accounts": {kind: [{**a, **(account(kind, a["id"]) or {})} for a in listed]
                     for kind, listed in (contact["accounts"] if contact else {}).items()},
    }
