#!/usr/bin/env python3
"""Brings in the messages from a Discord data package, which Discord sends when you ask for your data.

    python3 discord_import.py import/package.zip

Run it on the server, in aboleth's folder. It reads the zip as it is and opens only the messages
part and the list of server names. What was written is never saved: only when, and to who or where.
Running it twice changes nothing.
"""

import argparse
import json
import re
import sqlite3
import sys
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from discord_history import person, sent, web
from store import Diary

WANTED = re.compile(r"(?:.*/)?(messages/(?:index|c?(\d+)/(channel|messages))|servers/index)\.json", re.IGNORECASE)
WITH = "Direct Message with "


def read(path):
    """(titles, server names, {channel id: channel}, {channel id: [message ids]}) from the package."""
    titles, servers, channels, messages = {}, {}, {}, {}
    with zipfile.ZipFile(path) as package:
        for item in package.infolist():
            match = WANTED.fullmatch(item.filename)
            if not match:
                continue
            found = json.loads(package.read(item).decode("utf-8-sig"))
            if match[3] is None:
                (titles if match[1].lower().startswith("messages") else servers).update(found)
            elif match[3].lower() == "channel":
                channels[match[2]] = found
            else:  # everything but the ids is let go of here
                messages[match[2]] = [int(message["ID"]) for message in found]
    return titles, servers, channels, messages


def conversation(path, number, start, end):
    """Someone's own messages in one channel between two times, or nothing if the package isn't there."""
    try:
        with zipfile.ZipFile(path) as package:
            for item in package.infolist():
                match = WANTED.fullmatch(item.filename)
                if match and match[2] == number and match[3].lower() == "messages":
                    found = json.loads(package.read(item).decode("utf-8-sig"))
                    break
            else:
                return []
    except (OSError, ValueError, zipfile.BadZipFile):
        return []
    found = sorted((m for m in found if start <= sent(m["ID"]) < end), key=lambda m: int(m["ID"]))
    return [{"at": sent(m["ID"]), "who": "", "mine": True, "text": str(m.get("Contents") or ""),
             "files": [{"name": url.partition("?")[0].rpartition("/")[2] or "file", "url": url}
                       for url in str(m.get("Attachments") or "").split() if web(url)]} for m in found]


def owner(channels):
    """The account the package is about: the one that's in the direct chats."""
    chats = [c.get("recipients") or [] for c in channels.values() if c.get("type") == "DM"]
    seen = Counter(number for people in chats for number in set(people) if str(number).isdigit()).most_common(2)
    if not seen or (len(seen) > 1 and seen[0][1] == seen[1][1]):
        return None
    return seen[0][0]


def place(number, channel, title, me, servers):
    """([kind, id], names) for where a channel's messages went."""
    title = " ".join((title or "").split())
    if channel.get("type") == "DM":
        name = person({"username": re.sub(r"#\d{1,4}$", "", title.removeprefix(WITH))}) if title.startswith(WITH) else "Someone"
        others = [p for p in channel.get("recipients") or [] if p != me and str(p).isdigit()]
        to = ["Friend", others[0] if len(others) == 1 else number]
        return to, [(*to, name, None)]
    if channel.get("type") == "GROUP_DM":
        name = channel.get("name") or (title if title and not title.startswith("Unknown channel") else "Group chat")
        return ["Group", number], [("Group", number, name, None)]
    name, _, server = title.rpartition(" in ")
    guild = channel.get("guild") or {}
    server, name = guild.get("name") or server, channel.get("name") or name
    if not server:
        return ["Server", "unknown"], [("Server", "unknown", "Unknown server", None)]
    same = [i for i, title in servers.items() if title == server]
    server_id = guild.get("id") or (same[0] if len(same) == 1 else f"called {server}")
    names = [("Server", server_id, server, None)]
    if not name:
        return ["Server", server_id], names
    return ["Channel", number], [*names, ("Channel", number, name, server_id)]


def bring_in(collector, path):
    """Save everything in one go. Returns (messages, places, first, last)."""
    titles, servers, channels, messages = read(path)
    notes = collector._discord_notes()
    me = owner(channels)
    if not any(messages.values()):
        raise ValueError("there are no messages in it")
    if me is None:
        raise ValueError("it doesn't say whose it is")
    if notes.get("me", me) != me:
        raise ValueError("it's from a different account than the one already read")
    rows, names, chats = [], [], {}
    for number, ids in messages.items():
        if not ids:
            continue
        to, called = place(number, channels.get(number, {}), titles.get(number), me, servers)
        names += called
        if to[0] == "Friend":
            chats[to[1]] = number
        rows += [("discord message", str(i), sent(i), sent(i), {"to": to}) for i in ids]
    first, last = min(int(row[1]) for row in rows), max(int(row[1]) for row in rows)
    collector._save_discord(rows, {**notes, "me": me, "from": max(last, notes.get("from", 0))}, names, newest=False,
                            chats={**chats, **collector.discord_chats()})
    return len(rows), sum(1 for ids in messages.values() if ids), sent(first), sent(last)


def main():
    from collect import Collector  # here, because it uses the part above

    parser = argparse.ArgumentParser(description="Import the messages from a Discord data package.")
    parser.add_argument("package", type=Path)
    parser.add_argument("--diary", type=Path, default=Path(__file__).parent / "diary")
    wanted = parser.parse_args()
    if not (wanted.diary / "activities.md").is_file():
        sys.exit(f"There's no diary in {wanted.diary}.")
    try:
        count, places, first, last = bring_in(Collector(Diary(wanted.diary), {}), wanted.package)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, sqlite3.Error) as error:
        # Only the kind of a surprise, since its words could quote a message.
        plain = type(error) is ValueError or isinstance(error, (OSError, sqlite3.Error, zipfile.BadZipFile))
        sys.exit(f"Nothing was imported: {error if plain else type(error).__name__}")

    def day(moment):
        return f"{datetime.fromtimestamp(moment, timezone.utc):%-d %B %Y}"

    print(f"{count:,} messages in {places:,} chats and channels, from {day(first)} to {day(last)}.")
    print("They show up in the diary within ten minutes of aboleth running. The token is only used for what's newer.")


if __name__ == "__main__":
    main()
