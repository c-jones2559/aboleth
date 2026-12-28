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


class Closed(Exception):
    """One chat or server can't be read. The others still can."""


def sent(message_id):
    """When a message was sent, which its id says."""
    return (int(message_id) >> 22) / 1000 + EPOCH


def id_at(moment):
    return max(0, int((moment - EPOCH) * 1000)) << 22


def person(user):
    return " ".join((user.get("global_name") or user.get("username") or "Someone").split())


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

    A row is (kind, id, start, end, data), where the kind is "discord message" or "discord call".
    """

    def __init__(self, token, load, save, zone, done=lambda: None):
        self.token = token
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

    def visit(self):
        """Read everything that's new, saving as it goes, so stopping halfway loses nothing."""
        notes = self.load()
        me = self._account("/users/@me")["id"]
        if notes.get("me") != me:  # a different account, or the first time
            notes = {"me": me, "read": {}, "done": 0}
        chats = [c for c in self._account("/users/@me/channels") if c["type"] in (DIRECT, GROUP)]
        servers = self._account("/users/@me/guilds")
        closed = 0
        for n, (read, place) in enumerate([*((self._chat, c) for c in chats), *((self._server, s) for s in servers)]):
            if not notes["done"]:
                self.status = f"working, reading the history: {n} of {len(chats) + len(servers)} chats and servers so far"
            try:
                read(me, place, notes)
            except Closed:
                closed += 1
        if closed and closed == len(chats) + len(servers):
            raise Trouble("it wouldn't show any chats or servers")
        notes["done"] = time.time()
        self.save([], notes)
        return f"working, {len(chats)} chats and {len(servers)} servers" + (f", {closed} couldn't be read" if closed else "")

    def _chat(self, me, chat, notes):
        """Direct messages and calls. The other people's messages come too, and are dropped here."""
        after = notes["read"].get(chat["id"], 0)
        if int(chat.get("last_message_id") or 0) <= after:
            return
        names = {user["id"]: person(user) for user in chat.get("recipients") or []}
        label, going = chat_name(chat), None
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
                    others = [names.get(user, "Someone") for user in who if user != me]
                    if me in who and others:
                        rows.append(("discord call", message["id"], began, datetime.fromisoformat(ended).timestamp(),
                                     {"with": others}))
                elif message["type"] in WRITTEN and message["author"]["id"] == me:
                    rows.append(("discord message", message["id"], began, began, {"to": label}))
            after = max([after, *(int(m["id"]) for m in page)])
            notes["read"][chat["id"]] = after if going is None else going
            self.save(rows, notes)
            if len(page) < 100:
                return

    def _server(self, me, server, notes):
        """What this person wrote in a server. Searching for it leaves everyone else's messages alone."""
        path, newest = f"/guilds/{server['id']}", notes["read"].get(server["id"], 0)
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
            rows = []
            for message in found.values():
                if message["type"] in WRITTEN:
                    began, channel = sent(message["id"]), names.get(message["channel_id"])
                    place = f"{channel} in {server['name']}" if channel else server["name"]
                    rows.append(("discord message", message["id"], began, began, {"to": " ".join(place.split())}))
            after = max(map(int, found))
            notes["read"][server["id"]] = max(newest, after)
            self.save(rows, notes)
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
