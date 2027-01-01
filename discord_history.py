"""Reads who someone wrote to on Discord, and when, with their own account's token.

It only ever asks to read. Nothing here can send, react, join or mark anything as read. What was written
goes into the file that chats.py keeps, and the diary itself only gets times, names and how many messages.

Discord's rules don't allow programs to use a person's account, so this goes slowly, says what it is,
and stops as soon as Discord objects. https://docs.discord.com/developers has the details.
"""

import http.client
import json
import os
import re
import sqlite3
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

API = "https://discord.com/api/v10"
PACE = 2  # seconds between requests, at the very least
SHARE = 0.75  # how much of the speed Discord allows to use
SLOWEST = 60  # the longest it gets between requests from being told to slow down
PATIENCE = 600  # longest wait Discord can ask for before it's left until later
TRIES = 3  # how often to ask for the same thing when told to wait
HOUR = 3600
NIGHT = 4  # the hour from which reading counts for the day before
FALLBACK = 10  # the hour to look for new messages if a summary hasn't asked for them since then
AGAIN = 86400  # how much of a server to look at again, because its search can lag behind
TAPPED = 3  # seconds that someone waiting at the page can be held up by other reading
UNFINISHED = 2 * 86400  # how long a call can go on before it's taken to have no end
WRITTEN = (0, 19)  # messages and replies. The other types are notices, such as someone joining
CALL = 3
SPOKEN = (*WRITTEN, 20, 23)  # what to keep of a conversation. The last two are bots answering
DIRECT, GROUP = 1, 3
SHUT, LOST = 1, 2  # a chat that isn't open any more: read to its end, or not shown by Discord
EPOCH = 1420070400  # Discord's ids count milliseconds from the start of 2015
CHECK_ACCOUNT, BLOCKED = 40002, 40333


class Trouble(Exception):
    """Discord can't be read right now, with the reason in words."""

    wait = HOUR


class Later(Trouble):
    """Discord asked for a long wait."""

    def __init__(self, text, wait):
        super().__init__(text)
        self.wait = max(60, wait)


class Stopped(Trouble):
    """Discord objected, so nothing more is asked until aboleth is restarted or gets a new token."""


class Refused(Stopped):
    """The token isn't any good."""


class Waiting(Trouble):
    """Where to start from hasn't been decided. It's looked at again every ten minutes."""


class Closed(Exception):
    """One chat or server can't be read. The others still can."""


def sent(message_id):
    """When a message was sent, which its id says."""
    return (int(message_id) >> 22) / 1000 + EPOCH


def id_at(moment):
    return max(0, int((moment - EPOCH) * 1000)) << 22


def person(user):
    # Without commas, because they come between the names of the people in a call.
    return " ".join((user.get("global_name") or user.get("username") or "").replace(",", " ").split()) or "Someone"


def chat_name(chat):
    people = [person(user) for user in chat.get("recipients") or []]
    return " ".join((chat.get("name") or "").split()) or ", ".join(people) or "Someone"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Following one could hand the token to somewhere else."""

    def redirect_request(self, *args):
        return None


class Token:
    """The token that was put in on the Settings page. It's in the keys folder, apart from the diary, and only we can read it."""

    def __init__(self, folder):
        self.path = Path(folder) / "discord.json"

    def read(self):
        try:
            return str(json.loads(self.path.read_text(encoding="utf-8"))["token"])
        except (OSError, ValueError, KeyError, TypeError):
            return ""

    @staticmethod
    def tidy(text):
        """A token however it was pasted. What's wrong with it is said without repeating it."""
        text = text.strip().strip("\"'").strip() if isinstance(text, str) else ""
        if not re.fullmatch(r"[!-~]{20,300}", text):
            raise ValueError("That doesn't look like a Discord token. It's one long word, with no spaces.")
        return text

    def save(self, token):
        """Swaps in the new file whole."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(dir=self.path.parent, prefix=".saving-")  # only we can read these
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump({"token": token}, handle)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, self.path)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise

    def forget(self):
        self.path.unlink(missing_ok=True)


OPENER = urllib.request.build_opener(NoRedirect)


def web(address):
    return str(address).startswith("https://")


class Discord:
    """`load` gives back the notes from last time, and `save` keeps rows and notes together.

    A row is (kind, id, start, end, data), where the kind is "discord message" or "discord call". A
    message's data is where it went, as [kind of place, id], and a call's is the ids of the others in it.
    Names go to `save` separately, as (kind, id, name, server's id, another name). `chats` is where the
    messages themselves go, along with how far each chat and server has been read. `known` gives the
    chats there have been: {person's id: the direct chat with them} and the ids of the groups.

    `begin` is DISCORD_FROM: a date to start from, or "everything". Without it, nothing is read until a
    data package has been imported, which notes where it ends.
    """

    def __init__(self, token, chats, load, save, known, zone, done=lambda: None, begin=""):
        self.token, self.begin, self.chats, self.known = token, begin, chats, known
        self.load, self.save, self.zone, self.done = load, save, zone, done
        self.status = "working, starting"
        self.stop = threading.Event()
        self.ended = False  # another one took over, so this one asks nothing more
        self.turn = threading.Lock()  # one request at a time, whoever it's for
        self.quiet = None  # when Discord said it can be asked again. That and the next are kept on disk
        self.pace = PACE  # seconds between requests, which grows each time Discord says it's too fast
        self.allowed = PACE  # the same, from the limits Discord gives with its answers
        self.windows = {}  # {one of Discord's limits: the seconds it's counted over}
        self.wanted = None  # the time that someone is waiting for it to have read up to
        self.nudge = threading.Event()  # ends the wait between rounds, but never one that Discord asked for
        self.objected = ""  # what Discord said when it refused, after which nothing more is asked

    # asking

    def _once(self, path, params, timeout=30):
        """(status, headers, body) for one request, always a GET."""
        address = f"{API}{path}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
        request = urllib.request.Request(address, headers={"Authorization": self.token, "User-Agent": "aboleth"})
        try:
            with OPENER.open(request, timeout=timeout) as reply:
                return reply.status, reply.headers, reply.read()
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.headers, error.read()

    def get(self, path, tapped=False, **params):
        """`tapped` is for someone waiting at the page. It gives up sooner, but goes no faster."""
        if not self.turn.acquire(timeout=TAPPED + min(self.pace, 10) if tapped else -1):
            raise Trouble("aboleth is in the middle of reading Discord. Try again in a minute")
        try:
            if self.objected:
                raise Stopped(self.objected)
            return self._ask(path, params, tapped)
        except Stopped as error:
            self.objected = str(error)
            self.status = f"not working: {error}"
            raise
        finally:
            self.turn.release()
            if not tapped:
                time.sleep(0.02)  # so that someone at the page gets a turn

    def _ask(self, path, params, tapped):
        for _ in range(TRIES):
            left = self.paused()
            if tapped and max(self.pace, self.allowed) > 10:
                raise Trouble("aboleth is going slowly because Discord asked it to. Try again later")
            if tapped and left > TAPPED:
                raise Trouble("Discord asked to slow down. Try again in a minute" if left < 60 else
                              f"Discord asked to slow down. Try again after {self._clock(self.quiet)}")
            if left > PATIENCE:
                raise Later(f"Discord asked to slow down, so the rest comes after {self._clock(self.quiet)}", left)
            self.stop.wait(max(self.pace, self.allowed, left))
            if self.ended:
                raise Trouble("it was switched off")
            try:
                status, headers, body = self._once(path, params, *([7] if tapped else []))
            except ValueError:  # a line break or an odd letter in the token. The error would show it
                raise Refused("the token has something in it that can't be part of one") from None
            except (OSError, http.client.HTTPException) as error:
                raise Trouble(f"couldn't reach it ({type(error).__name__})") from None
            try:
                reply = json.loads(body)
            except ValueError:
                reply = None
            said = reply if isinstance(reply, dict) else {}
            if status == 200 and reply is not None:
                self._note_limits(headers)
                return reply
            if status in (202, 429):  # still getting its search ready, or asked too often
                waits = [value for value in (said.get("retry_after"), headers.get("Retry-After")) if value is not None]
                wait = max(map(self._seconds, waits or [None])) + 1
                if status == 429:  # that was too fast, so go at a share of it from now on
                    self.pace = min(max(self.pace, self.allowed) / SHARE, SLOWEST)
                self._pause(wait)
                if wait > PATIENCE:
                    raise Later("Discord asked for a long wait, so the rest comes later", wait)
                continue
            if status == 401:
                raise Refused("Discord didn't accept the token. Put in a new one in Settings")
            if said.get("captcha_key") or said.get("code") == CHECK_ACCOUNT:
                raise Stopped("Discord wants to check the account. Open Discord yourself before turning this on again")
            if status == 403 and (reply is None or said.get("code") == BLOCKED):
                raise Stopped("Discord is blocking these requests")
            if status in (400, 403, 404):
                raise Closed(f"error {status}")
            raise Trouble(f"it answered with error {status}")
        if status == 202:
            raise Closed("its search isn't ready")
        self._pause(HOUR)
        raise Later("Discord keeps asking to slow down, so the rest comes later", HOUR)

    def _note_limits(self, headers):
        """Go at a share of the speed that an answer's headers allow: so many requests in so many seconds."""
        if headers.get("X-RateLimit-Remaining") == "0":
            self.quiet = max(self.quiet, time.time() + min(self._seconds(headers.get("X-RateLimit-Reset-After")), PATIENCE))
        try:
            limit, left, resets = (float(headers[f"X-RateLimit-{name}"]) for name in ("Limit", "Remaining", "Reset-After"))
        except (KeyError, TypeError, ValueError):  # it doesn't always say
            self.allowed = PACE
            return
        # The headers say when the count starts again, so the longest that's been is how long it's counted over.
        bucket = headers.get("X-RateLimit-Bucket") or ""
        self.windows[bucket] = max(resets, self.windows.get(bucket, 0))
        self.allowed = max(PACE, min(self.windows[bucket] / (max(limit, 1) * SHARE), PATIENCE))
        if limit - left >= max(1, int(limit * SHARE)):  # the share is used up
            self.quiet = max(self.quiet, time.time() + min(resets, PATIENCE))

    def paused(self):
        """How many more seconds Discord wants to be left alone. A restart doesn't change it."""
        if self.quiet is None:
            self.quiet, pace = self.chats.pause()
            self.pace = max(PACE, pace)
        return self.quiet - time.time()

    def _pause(self, seconds):
        self.quiet = max(self.quiet, time.time() + seconds)
        self.chats.set_pause(self.quiet, self.pace)

    def _clock(self, moment):
        return f"{datetime.fromtimestamp(moment, self.zone):%H:%M}"

    @staticmethod
    def _seconds(value):
        try:
            return max(0.0, float(value))
        except (TypeError, ValueError):
            return 5.0

    def _account(self, path):
        """Something every account has, so not being allowed to see it means that something is wrong."""
        try:
            return self.get(path)
        except Closed as error:
            raise Trouble(f"it answered with {error}") from None

    # reading

    def start_id(self, notes):
        """Where to start, or None if that hasn't been decided."""
        if self.begin.lower() == "everything":
            return 0
        if self.begin:
            try:
                return id_at(datetime.strptime(self.begin, "%Y-%m-%d").replace(tzinfo=self.zone).timestamp())
            except ValueError:
                raise Stopped("DISCORD_FROM has to be a date like 2025-03-01, or everything") from None
        return notes.get("from")

    def visit(self):
        """Read everything that's new, saving as it goes, so stopping halfway loses nothing."""
        began = time.time()
        notes = self.load()
        start = self.start_id(notes)
        if start is None:
            raise Waiting("waiting for your data package, or for DISCORD_FROM in .env. The README says more")
        me = self._account("/users/@me")["id"]
        if notes.get("me", me) != me:
            raise Stopped("the token is for a different account than before")
        self.chats.ready(me)
        first = not self.chats.done
        chats = [c for c in self._account("/users/@me/channels") if c["type"] in (DIRECT, GROUP)]
        servers = self._account("/users/@me/guilds")
        self.save([], {**notes, "me": me}, [name for chat in chats for name in self._names(chat, me)]
                  + [("Server", server["id"], server["name"]) for server in servers], chats=self._whose(chats), only_known=True)
        shut = self._shut({chat["id"] for chat in chats})
        # A data package has their own messages only, so chats are read from the start for the other side.
        places = [*((self._chat, c, start if self.begin else 0) for c in chats), *((self._server, s, start) for s in servers),
                  *((self._chat, c, start if self.begin else 0) for c in shut)]
        closed = 0
        for n, (read, place, begin) in enumerate(places):
            if first:
                self.status = f"working, reading the history: {n} of {len(places)} chats and servers so far"
            try:
                read(me, place, max(begin, self.chats.reading(place["id"])[0]))
            except Closed:
                if place in shut:  # no use asking again
                    self.chats.add([], place["id"], shut=LOST)
                else:
                    closed += 1
        if closed and closed == len(chats) + len(servers):
            raise Trouble("it wouldn't show any chats or servers")
        self.chats.finished(began)  # what was written since could have been missed
        self.pace = PACE  # a night's worth is small, so it can start afresh
        self.chats.set_pause(self.quiet, self.pace)
        return f"working, {len(chats)} chats and {len(servers)} servers" + (f", {closed} couldn't be read" if closed else "")

    def _shut(self, seen):
        """Chats that aren't in the list any more. Each is read to its end once, if Discord still shows it."""
        direct, groups = self.known()
        chats = [{"id": chat, "type": DIRECT, "recipients": [{"id": user}], "shut": True} for user, chat in direct.items()]
        chats += [{"id": chat, "type": GROUP, "shut": True} for chat in groups]
        return [chat for chat in chats if chat["id"] not in seen and not self.chats.reading(chat["id"])[2]]

    @staticmethod
    def _whose(chats):
        """{person's id: id of the direct chat with them}"""
        return {c["recipients"][0]["id"]: c["id"] for c in chats if c["type"] == DIRECT and c.get("recipients")}

    # one conversation, for someone who tapped on it

    def conversation(self, kind, number, me, start, end, after=0):
        """(one page of messages, the id to go on from or None). In a server it's only their own."""
        after = max(after, id_at(start) - 1)
        if kind == "Channel":
            server, number = number
            reply = self.get(f"/guilds/{server}/messages/search", tapped=True, author_id=me, channel_id=number,
                             sort_by="timestamp", sort_order="asc", include_nsfw="true", limit=25, min_id=after, max_id=id_at(end))
            page = [m for hit in reply["messages"] for m in hit if m["author"]["id"] == me]
            whole = reply.get("total_results", 0) <= len(page)
        else:
            page = self.get(f"/channels/{number}/messages", tapped=True, limit=100, after=after)
            whole = len(page) < 100
        page = sorted(page, key=lambda m: int(m["id"]))
        inside = [m for m in page if after < int(m["id"]) and sent(m["id"]) < end]
        return inside, None if whole or len(inside) < len(page) or not inside else int(inside[-1]["id"])

    @staticmethod
    def people(users, me):
        """Names for everyone but them. A chat that isn't in the list any more has no name to go by."""
        return [("Friend", user["id"], person(user), None, user.get("username")) for user in users
                if user["id"] != me and (user.get("username") or user.get("global_name"))]

    def _names(self, chat, me):
        named = chat["type"] == GROUP and not chat.get("shut")
        return self.people(chat.get("recipients") or [], me) + ([("Group", chat["id"], chat_name(chat))] if named else [])

    def _chat(self, me, chat, after):
        """Direct messages and calls, from everyone in the chat."""
        shut = SHUT if chat.get("shut") else 0
        if not shut and int(chat.get("last_message_id") or 0) <= after:
            self.chats.add([], chat["id"], until=time.time())
            return
        going, people = None, chat.get("recipients") or []
        to = ["Group", chat["id"]] if chat["type"] == GROUP or not people else ["Friend", people[0]["id"]]
        while True:
            asked = time.time()
            page = sorted(self.get(f"/channels/{chat['id']}/messages", limit=100, after=after), key=lambda m: int(m["id"]))
            rows = []
            for message in page:
                began = sent(message["id"])
                if message["type"] == CALL:
                    call = message.get("call") or {}
                    ended = call.get("ended_timestamp")
                    if not ended:
                        if time.time() - began < UNFINISHED and going is None:
                            going = int(message["id"]) - 1  # start from here next time
                        continue
                    who = call.get("participants") or []
                    others = [user for user in who if user != me]
                    if me in who and others:
                        rows.append(("discord call", message["id"], began, datetime.fromisoformat(ended).timestamp(),
                                     {"with": others}))
                elif message["type"] in WRITTEN and message["author"]["id"] == me:
                    rows.append(("discord message", message["id"], began, began, {"to": to}))
            after = max([after, *(int(m["id"]) for m in page)])
            if page:
                self.save(rows, None, self._names(chat, me) + self.said_by(page, me))
            last = len(page) < 100
            self.chats.add_page([(m, to) for m in page], chat["id"], after if going is None else going,
                           asked if last else None, shut if last else 0)
            if last:
                return

    def said_by(self, page, me):
        """Names for whoever wrote or was mentioned in some messages."""
        return self.people([user for m in page for user in (m["author"], *(m.get("mentions") or []))], me)

    def _server(self, me, server, newest):
        """What this person wrote in a server. Searching for it leaves everyone else's messages alone."""
        path = f"/guilds/{server['id']}"
        after = id_at(sent(newest) - AGAIN) if newest else 0
        names = None
        while True:
            asked = time.time()
            reply = self.get(f"{path}/messages/search", author_id=me, sort_by="timestamp", sort_order="asc",
                             include_nsfw="true", limit=25, min_id=after)
            found = {m["id"]: m for hit in reply["messages"] for m in hit
                     if m["author"]["id"] == me and int(m["id"]) > after}
            if not found:
                self.chats.add([], server["id"], until=asked)
                return
            if names is None:
                try:
                    names = {c["id"]: c["name"] for c in self.get(f"{path}/channels")}
                except Closed:
                    names = {}
            names.update({t["id"]: t["name"] for t in reply.get("threads") or []})
            rows, kept, used = [], [], {}
            for message in found.values():
                began, channel = sent(message["id"]), message["channel_id"]
                if channel in names:
                    used[channel] = "Channel", channel, names[channel], server["id"]
                to = ["Channel", channel] if channel in names else ["Server", server["id"]]
                kept.append((message, to))
                if message["type"] in WRITTEN:
                    rows.append(("discord message", message["id"], began, began, {"to": to}))
            after = max(map(int, found))
            last = reply.get("total_results", 0) <= len(found)
            self.save(rows, None, [("Server", server["id"], server["name"]), *used.values(), *self.said_by(found.values(), me)])
            self.chats.add_page(kept, server["id"], after, asked if last else None)
            if last:
                return

    # a new token

    def follow(self, old):
        """Carry on from another one of these, so that a new token doesn't get round what Discord asked of the last."""
        self.turn, self.quiet, self.pace, self.wanted = old.turn, old.quiet, old.pace, old.wanted

    def check(self):
        """Ask who the token is for. Refused and Stopped mean it's no use, and any other Trouble that it can't be known now."""
        try:
            me = self.get("/users/@me", tapped=True)["id"]
        except Closed as error:
            raise Trouble(f"it answered with {error}") from None
        if self.load().get("me", me) != me:
            raise Stopped("it's for a different account than before")

    def end(self):
        self.ended = True
        self.stop.set()
        self.nudge.set()

    # running

    def due(self, now):
        """The first time, when a summary is waiting for it, and otherwise once a day."""
        done = self.chats.done
        if self.wanted is not None and done < self.wanted:
            return True
        day = datetime.fromtimestamp(now, self.zone)
        if day.hour < FALLBACK:
            day -= timedelta(days=1)
        return done < day.replace(hour=NIGHT, minute=0, second=0, microsecond=0).timestamp()

    def catch_up(self, until):
        """Read everything up to a time soon. `wanted` is None again when that's done, or can't be done now."""
        # The first read can take hours, which is too long to wait for.
        if not self.objected and 0 < self.chats.done < until:
            self.wanted = until
            self.nudge.set()

    def _settle(self, gave_up):
        if self.wanted is not None and (gave_up or self.chats.done >= self.wanted):
            self.wanted = None
            self.done()

    def forever(self):
        while not self.stop.is_set():
            wait, gave_up = HOUR / 6, True
            self.nudge.clear()
            try:
                left = self.paused()
                if left > PATIENCE:
                    raise Later(f"Discord asked to slow down, so it carries on after {self._clock(self.quiet)}", left)
                if self.due(time.time()):
                    self.status = self.visit()
                    self.done()
                elif self.status.endswith("starting"):
                    self.status = "working"
                gave_up = False
            except Waiting as error:
                self.status = f"not working: {error}"
            except Stopped as error:
                self.status = f"not working: {error}"
                self.objected = str(error)
                self._settle(True)
                return
            except Trouble as error:
                self.status, wait = f"not working: {error}", error.wait
            except (OSError, sqlite3.Error) as error:
                self.status, wait = f"not working: couldn't save to the chats folder ({type(error).__name__})", HOUR
            except Exception as error:  # only its kind, since the words could hold part of a message
                self.status, wait = f"not working: {type(error).__name__}", HOUR
            self._settle(gave_up)
            self.nudge.wait(wait)

    def start(self):
        threading.Thread(target=self.forever, daemon=True).start()
