"""Reads who someone wrote to on Discord, and when, with their own account's token.

It only ever asks to read. Nothing here can send, react, join or mark anything as read. What anyone
wrote is thrown away as soon as it arrives: only times, names and how many messages are kept.

Discord's rules don't allow programs to use a person's account, so this goes slowly, says what it is,
and stops as soon as Discord objects. https://docs.discord.com/developers has the details.
"""

import http.client
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

API = "https://discord.com/api/v10"
PACE = 2  # seconds between requests
PATIENCE = 600  # longest wait Discord can ask for before it's left until later
TRIES = 5  # how often to ask again for the same thing when told to wait
HOUR = 3600
NIGHT = 4  # the hour to look for new messages
AGAIN = 86400  # how much of a server to look at again, because its search can lag behind
UNFINISHED = 2 * 86400  # how long a call can go on before it's taken to have no end
WRITTEN = (0, 19)  # messages and replies. The other types are notices, such as someone joining
CALL = 3
DIRECT, GROUP = 1, 3
EPOCH = 1420070400  # Discord's ids count milliseconds from the start of 2015
CHECK_ACCOUNT, BLOCKED = 40002, 40333


class Trouble(Exception):
    """Discord can't be read right now, with the reason in words."""

    wait = HOUR


class Later(Trouble):
    """Discord asked for a long wait."""

    def __init__(self, text, wait):
        super().__init__(text)
        self.wait = max(HOUR, wait)


class Stopped(Trouble):
    """Discord objected, so nothing more is asked until aboleth is restarted."""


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


OPENER = urllib.request.build_opener(NoRedirect)


class Discord:
    """`load` gives back the notes from last time, and `save` keeps rows and notes together.

    A row is (kind, id, start, end, data), where the kind is "discord message" or "discord call". A
    message's data is where it went, as [kind of place, id], and a call's is the ids of the others in it.
    Names go to `save` separately, as (kind, id, name, server's id).

    `begin` is DISCORD_FROM: a date to start from, or "everything". Without it, nothing is read until a
    data package has been imported, which notes where it ends.
    """

    def __init__(self, token, load, save, zone, done=lambda: None, begin=""):
        self.token, self.begin = token, begin
        self.load, self.save, self.zone, self.done = load, save, zone, done
        self.status = "working, starting"
        self.stop = threading.Event()

    # asking

    def _once(self, path, params):
        """(status, headers, body) for one request, always a GET."""
        address = f"{API}{path}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
        request = urllib.request.Request(address, headers={"Authorization": self.token, "User-Agent": "aboleth"})
        try:
            with OPENER.open(request, timeout=30) as reply:
                return reply.status, reply.headers, reply.read()
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.headers, error.read()

    def get(self, path, **params):
        for _ in range(TRIES):
            self.stop.wait(PACE)
            try:
                status, headers, body = self._once(path, params)
            except ValueError:  # a line break or an odd letter in the token. The error would show it
                raise Stopped("DISCORD_TOKEN has something in it that can't be part of a token") from None
            except (OSError, http.client.HTTPException) as error:
                raise Trouble(f"couldn't reach it ({type(error).__name__})") from None
            try:
                reply = json.loads(body)
            except ValueError:
                reply = None
            said = reply if isinstance(reply, dict) else {}
            if status == 200 and reply is not None:
                if headers.get("X-RateLimit-Remaining") == "0":
                    self.stop.wait(min(self._seconds(headers.get("X-RateLimit-Reset-After")), PATIENCE))
                return reply
            if status in (202, 429):  # still getting its search ready, or asked too often
                wait = self._seconds(said.get("retry_after", headers.get("Retry-After"))) + 1
                if wait > PATIENCE:
                    raise Later("Discord asked for a long wait, so the rest comes later", wait)
                self.stop.wait(wait)
                continue
            if status == 401:
                raise Stopped("Discord didn't accept DISCORD_TOKEN. Put a new one in .env, then restart aboleth")
            if said.get("captcha_key") or said.get("code") == CHECK_ACCOUNT:
                raise Stopped("Discord wants to check the account. Open Discord yourself before turning this on again")
            if status == 403 and (reply is None or said.get("code") == BLOCKED):
                raise Stopped("Discord is blocking these requests")
            if status in (400, 403, 404):
                raise Closed(f"error {status}")
            raise Trouble(f"it answered with error {status}")
        if status == 202:
            raise Closed("its search isn't ready")
        raise Later("Discord keeps asking to slow down, so the rest comes later", HOUR)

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
        notes = self.load()
        if self.start_id(notes) is None:
            raise Waiting("waiting for your data package, or for DISCORD_FROM in .env. The README says more")
        me = self._account("/users/@me")["id"]
        if notes.get("me", me) != me:
            raise Stopped("DISCORD_TOKEN is for a different account than before")
        notes = {"read": {}, "done": 0, **notes, "me": me}
        start = self.start_id(notes)
        chats = [c for c in self._account("/users/@me/channels") if c["type"] in (DIRECT, GROUP)]
        servers = self._account("/users/@me/guilds")
        self.save([], notes, [name for chat in chats for name in self._names(chat)]
                  + [("Server", server["id"], server["name"], None) for server in servers])
        closed = 0
        for n, (read, place) in enumerate([*((self._chat, c) for c in chats), *((self._server, s) for s in servers)]):
            if not notes["done"]:
                self.status = f"working, reading the history: {n} of {len(chats) + len(servers)} chats and servers so far"
            try:
                read(me, place, notes, max(start, notes["read"].get(place["id"], 0)))
            except Closed:
                closed += 1
        if closed and closed == len(chats) + len(servers):
            raise Trouble("it wouldn't show any chats or servers")
        notes["done"] = time.time()
        self.save([], notes, [])
        return f"working, {len(chats)} chats and {len(servers)} servers" + (f", {closed} couldn't be read" if closed else "")

    @staticmethod
    def _names(chat):
        people = [("Friend", user["id"], person(user), None) for user in chat.get("recipients") or []]
        return people + ([("Group", chat["id"], chat_name(chat), None)] if chat["type"] == GROUP else [])

    def _chat(self, me, chat, notes, after):
        """Direct messages and calls. The other people's messages come too, and are dropped here."""
        if int(chat.get("last_message_id") or 0) <= after:
            return
        going, people = None, chat.get("recipients") or []
        to = ["Group", chat["id"]] if chat["type"] == GROUP or not people else ["Friend", people[0]["id"]]
        while True:
            page = self.get(f"/channels/{chat['id']}/messages", limit=100, after=after)
            rows = []
            for message in sorted(page, key=lambda m: int(m["id"])):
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
            notes["read"][chat["id"]] = after if going is None else going
            used = {tuple(data["to"]) for *_, data in rows if "to" in data}
            used |= {("Friend", user) for *_, data in rows for user in data.get("with", ())}
            self.save(rows, notes, [name for name in self._names(chat) if name[:2] in used])
            if len(page) < 100:
                return

    def _server(self, me, server, notes, newest):
        """What this person wrote in a server. Searching for it leaves everyone else's messages alone."""
        path = f"/guilds/{server['id']}"
        after = id_at(sent(newest) - AGAIN) if newest else 0
        names = None
        while True:
            reply = self.get(f"{path}/messages/search", author_id=me, sort_by="timestamp", sort_order="asc",
                             include_nsfw="true", limit=25, min_id=after)
            found = {m["id"]: m for hit in reply["messages"] for m in hit
                     if m["author"]["id"] == me and int(m["id"]) > after}
            if not found:
                return
            if names is None:
                try:
                    names = {c["id"]: c["name"] for c in self.get(f"{path}/channels")}
                except Closed:
                    names = {}
            names.update({t["id"]: t["name"] for t in reply.get("threads") or []})
            rows, used = [], {}
            for message in found.values():
                if message["type"] in WRITTEN:
                    began, channel = sent(message["id"]), message["channel_id"]
                    if channel in names:
                        used[channel] = "Channel", channel, names[channel], server["id"]
                    to = ["Channel", channel] if channel in names else ["Server", server["id"]]
                    rows.append(("discord message", message["id"], began, began, {"to": to}))
            after = max(map(int, found))
            notes["read"][server["id"]] = max(newest, after)
            self.save(rows, notes, [("Server", server["id"], server["name"], None), *used.values()])
            if reply.get("total_results", 0) <= len(found):
                return

    # running

    def due(self, now):
        """The first time, and then once a night."""
        done = self.load().get("done", 0)
        local = datetime.fromtimestamp(now, self.zone)
        tonight = local.replace(hour=NIGHT, minute=0, second=0, microsecond=0)
        if local < tonight:
            tonight -= timedelta(days=1)
        return done < tonight.timestamp()

    def forever(self):
        while not self.stop.is_set():
            wait = HOUR / 6
            try:
                if self.due(time.time()):
                    self.status = self.visit()
                    self.done()
                elif self.status.endswith("starting"):
                    self.status = "working"
            except Waiting as error:
                self.status = f"not working: {error}"
            except Stopped as error:
                self.status = f"not working: {error}"
                return
            except Trouble as error:
                self.status, wait = f"not working: {error}", error.wait
            except Exception as error:  # only its kind, since the words could hold part of a message
                self.status, wait = f"not working: {type(error).__name__}", HOUR
            self.stop.wait(wait)

    def start(self):
        threading.Thread(target=self.forever, daemon=True).start()
