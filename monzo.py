"""Reads what was spent from Monzo. Nothing here can move money: the only requests are reading, and
getting, renewing and ending the permission to read.

The keys Monzo gives out are kept in their own folder, apart from the diary, because Monzo has no
read-only kind. https://docs.monzo.com has the details.
"""

import hmac
import http.client
import json
import os
import re
import secrets
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

LOGIN = "https://auth.monzo.com/"
API = "https://api.monzo.com"
PAGE = 100  # the most Monzo sends at once
DAY = 86400
RECENT = 14 * DAY  # looked at every time, since amounts and categories can change
ALLOWED = 88 * DAY  # Monzo stops at 90 days, except in the first five minutes. Looked at once a day.
AT_ONCE = 360 * DAY  # it refuses to be asked for more than about a year
SIGN_IN = 3600  # how long signing in may take: it waits for an email
APPROVAL = 900  # how long to keep checking whether it's been approved in the app


class Trouble(Exception):
    """Monzo can't be read right now, with the reason in words."""


class Waiting(Trouble):
    """Signed in, but not approved in the Monzo app yet."""


class Locked(Trouble):
    """Monzo won't go back this far any more."""


def moment(text):
    """Seconds since 1970, from a time like 2026-01-15T12:31:05.123Z."""
    whole, fraction = re.fullmatch(r"([\d-]+T[\d:]+)(\.\d+)?Z", text).groups()
    return datetime.strptime(whole + "+0000", "%Y-%m-%dT%H:%M:%S%z").timestamp() + float(fraction or 0)


def stamp(seconds):
    return f"{datetime.fromtimestamp(seconds, timezone.utc):%Y-%m-%dT%H:%M:%SZ}"


def spent(transaction, account, own, user):
    """{name, category, pence} for something bought, or a refund as minus pence. Otherwise None.

    Left out: declined payments, card checks, money coming in, moving money to a pot or between
    someone's own accounts, and whatever Monzo itself leaves out of its spending totals.
    """
    t = transaction
    merchant = t.get("merchant") if isinstance(t.get("merchant"), dict) else {}
    other = t.get("counterparty") or {}
    if (not t["amount"] or t.get("decline_reason") or t.get("is_load") or t.get("include_in_spending") is False
            or t.get("scheme") == "uk_retail_pot"
            or (other.get("sort_code"), other.get("account_number")) in own):
        return None
    if t["amount"] > 0 and not merchant:
        return None  # wages, or a friend paying back
    if "joint" in account.get("type", "") and user and t.get("user_id") not in (None, "", user):
        return None  # the other person's
    name = merchant.get("name") or other.get("name") or t.get("description") or "Unknown"
    category = t.get("category") or "general"
    if re.search(r"\d", category):
        category = "other"  # one that was made in the app, which only comes as an id
    return {"name": " ".join(name.split()), "category": category.replace("_", " "), "pence": -t["amount"]}


class Monzo:
    """`save(start, end, rows)` is given everything spent between two times, as [(id, time, data)]."""

    def __init__(self, client, secret, folder, save, finished=lambda: None):
        self.client, self.secret = client, secret
        self.path = Path(folder) / "monzo.json"
        self.save, self.finished = save, finished
        self.lock = threading.RLock()  # for what's in the file
        self.busy = threading.Lock()  # so there's only one round of reading at a time
        self.pending = None
        self.problem = ""
        try:
            self.state = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.state = None

    # the file with the keys

    def _write(self, state):
        """Swap in the new file whole, readable by nobody else. A lost key means connecting again."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(dir=self.path.parent, prefix=".saving-")  # only we can read these
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(state, handle)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, self.path)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise

    def _note(self, connection, **changes):
        """Remember something, unless this has been disconnected or connected again since."""
        with self.lock:
            if not self.state or self.state["connected"] != connection:
                raise Trouble("it was disconnected")
            self.state.update(changes)
            try:
                self._write(self.state)
            except OSError as error:
                raise Trouble(f"couldn't save to the keys folder ({type(error).__name__})") from None

    # asking Monzo

    @staticmethod
    def _send(request):
        for tries in range(5):
            try:
                with urllib.request.urlopen(request, timeout=20) as reply:
                    return json.load(reply)
            except urllib.error.HTTPError as error:
                if error.code == 429 and tries < 4:
                    time.sleep(2)
                    continue
                try:
                    code = str(json.load(error).get("code", ""))
                except (OSError, ValueError, AttributeError, http.client.HTTPException):
                    code = ""
                trouble = Locked if "verification_required" in code else Trouble
                problem = trouble(f"it answered with error {error.code}")
                problem.status = error.code
                raise problem from None
            except (OSError, ValueError, http.client.HTTPException) as error:
                raise Trouble(f"couldn't reach it ({type(error).__name__})") from None

    def _get(self, path, **params):
        """The only way anything but the sign-in is asked for, and it can only read."""
        token = self._access()
        for again in (True, False):
            try:
                return self._send(urllib.request.Request(
                    f"{API}{path}?{urllib.parse.urlencode(params)}",
                    headers={"Authorization": f"Bearer {token}", "User-Agent": "aboleth"}, method="GET"))
            except Trouble as error:
                if getattr(error, "status", 0) != 401 or not again:
                    raise
                token = self._access(refused=token)

    def _token(self, **form):
        """Get or renew the keys."""
        form = {"client_id": self.client, "client_secret": self.secret, **form}
        return self._send(urllib.request.Request(f"{API}/oauth2/token", urllib.parse.urlencode(form).encode(),
                                                 {"User-Agent": "aboleth"}, method="POST"))

    def _access(self, refused=None):
        """A key that works, renewed if it's about to run out. Each renewal ends the keys before it."""
        with self.lock:
            if not self.state:
                raise Trouble("not connected yet")
            state = self.state
            if state["access"] != refused and state["expires"] - time.time() > 900:
                return state["access"]
            try:
                reply = self._token(grant_type="refresh_token", refresh_token=state["refresh"])
            except Trouble as error:
                if getattr(error, "status", 0) in (400, 401, 403):
                    raise Trouble("Monzo ended the connection, so connect it again") from None
                raise
            self._note(state["connected"], access=reply["access_token"],
                       refresh=reply.get("refresh_token") or state["refresh"],
                       expires=time.time() + reply["expires_in"])
            return self.state["access"]

    # connecting

    def begin(self, redirect):
        """The address at Monzo to send the browser to."""
        if not (self.client and self.secret):
            raise ValueError("Put MONZO_CLIENT_ID and MONZO_CLIENT_SECRET in .env first.")
        if not re.fullmatch(r"https?://[\w.:\[\]-]+/monzo/callback", redirect):
            raise ValueError("That address isn't right.")
        try:  # better to find out now than with a key that can't be saved
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tempfile.TemporaryFile(dir=self.path.parent).close()
        except OSError:
            raise ValueError("aboleth can't write to its keys folder, so it couldn't stay connected. "
                             "The README says how to fix that.") from None
        self.pending = secrets.token_urlsafe(32), redirect, time.time()
        self.problem = ""
        return LOGIN + "?" + urllib.parse.urlencode({
            "client_id": self.client, "redirect_uri": redirect, "response_type": "code", "state": self.pending[0]})

    def finish(self, query):
        """Monzo sent the browser back. True if it was us who sent it there.

        The email from Monzo can open in another browser that isn't signed in to aboleth, so the
        random `state` is what shows that this is genuine. It works once.
        """
        with self.lock:
            state, redirect, since = self.pending or ("", "", 0)
            if not state or time.time() - since > SIGN_IN or not hmac.compare_digest(
                    query.get("state", "").encode(), state.encode()):
                return False
            self.pending = None
            if not query.get("code"):
                self.problem = "Monzo didn't give permission. Try connecting again."
                return True
            try:
                reply = self._token(grant_type="authorization_code", redirect_uri=redirect, code=query["code"])
            except Trouble as error:
                self.problem = f"Connecting didn't work: {error}. Check the client ID and secret, then try again."
                return True
            if not reply.get("refresh_token"):
                self.problem = ("Monzo only gave access for a few hours. In Monzo's developer tools, set the "
                                "client's confidentiality to Confidential, then connect again.")
                return True
            now = time.time()
            self.state = {"connected": now, "access": reply["access_token"], "refresh": reply["refresh_token"],
                          "expires": now + reply["expires_in"], "user": reply.get("user_id", ""),
                          "approved": False, "reached": None, "complete": False, "short": False, "deep": 0}
            try:
                self._write(self.state)
            except OSError:
                self.state = None
                self.problem = "Couldn't save the connection in the keys folder."
                return True
        threading.Thread(target=self._follow, args=(now,), daemon=True).start()
        return True

    def _follow(self, connection):
        """Start reading the moment it's approved, as the full history is only there for five minutes."""
        while self.state and self.state["connected"] == connection and time.time() - connection < APPROVAL:
            try:
                if self.sync():
                    break
            except Trouble:
                pass  # the usual round carries on trying after this
            except Exception as error:
                print(f"Monzo: {type(error).__name__} while connecting", flush=True)
            time.sleep(3)
        self.finished()

    def disconnect(self):
        with self.lock:
            state, self.state, self.pending, self.problem = self.state, None, None, ""
            self.path.unlink(missing_ok=True)
        if state:
            try:
                self._send(urllib.request.Request(f"{API}/oauth2/logout", b"", {
                    "Authorization": f"Bearer {state['access']}", "User-Agent": "aboleth"}, method="POST"))
            except Trouble:
                pass  # the key is gone from here, and runs out by itself within hours

    # reading

    def sync(self):
        """Read what's new, and the whole history the first time. False if that's already happening."""
        if not self.busy.acquire(blocking=False):
            return False
        try:
            if not self.state:
                raise Trouble("not connected yet")
            state = dict(self.state)
            connection, now = state["connected"], time.time()
            accounts = self._accounts(state)
            if not state["approved"]:
                self._note(connection, approved=True)
            deep = now - state["deep"] >= DAY
            start = now - (ALLOWED if deep else RECENT)
            try:
                self._read(accounts, state["user"], start, now + 60)
            except Locked:
                raise Trouble("Monzo wants you to approve it again, so connect it again") from None
            if deep:
                self._note(connection, deep=now)
            if not state["complete"]:
                self._history(accounts, state, now)
            return True
        except (KeyError, TypeError, AttributeError, ValueError) as error:
            raise Trouble(f"its answer has changed shape, so aboleth needs updating ({type(error).__name__})") from None
        finally:
            self.busy.release()

    def _accounts(self, state):
        try:
            accounts = self._get("/accounts")["accounts"]
        except Trouble as error:
            if getattr(error, "status", 0) != 403:
                raise
            accounts = []
        if not accounts:
            if state["approved"]:
                raise Trouble("Monzo wants you to approve it again, so connect it again")
            raise Waiting("waiting for you to approve it in the Monzo app")
        return accounts

    def _history(self, accounts, state, now):
        """Go back a year at a time to when the first account was opened, noting how far it got."""
        end = state["reached"] or now - ALLOWED
        first = min(moment(a["created"]) if a.get("created") else moment("2015-01-01T00:00:00Z") for a in accounts)
        while end > first:
            start = max(first - DAY, end - AT_ONCE)
            try:
                self._read(accounts, state["user"], start, end)
            except Locked:
                self._note(state["connected"], reached=end, complete=True, short=True)
                return
            end = start
            self._note(state["connected"], reached=end)
        self._note(state["connected"], reached=first, complete=True)

    def _read(self, accounts, user, start, end):
        own = {(a["sort_code"], a["account_number"]) for a in accounts if a.get("sort_code") and a.get("account_number")}
        found, any_at_all = [], False
        for account in accounts:
            # Loans have no transactions to read, and asking about some of them is refused.
            if account.get("type", "").endswith("loan") or account.get("currency", "GBP") != "GBP":
                continue
            for transaction in self._transactions(account["id"], start, end):
                any_at_all = True
                when = moment(transaction["created"])
                data = spent(transaction, account, own, user)
                if data and start <= when < end:
                    found.append((transaction["id"], when, data))
        if any_at_all:  # nothing whatsoever is more likely a mistake than a change
            self.save(start, end, found)

    def _transactions(self, account, start, end):
        """Everything between two times, oldest first, a page at a time."""
        seen, since = {}, stamp(start)
        while True:
            page = self._get("/transactions", **{"account_id": account, "expand[]": "merchant", "limit": PAGE,
                                                 "since": since, "before": stamp(end)})["transactions"]
            new = [t for t in page if t["id"] not in seen]
            seen.update((t["id"], t) for t in new)
            if len(page) < PAGE:
                return list(seen.values())
            last = max((t["created"] for t in page), key=moment)
            # The next page starts with the last one again. If it's all the same, step past that second.
            since = last if new and last != since else stamp(moment(last) + 1)

    # for the page

    def status(self):
        with self.lock:
            state = self.state or {}
            return {"keys": bool(self.client and self.secret), "connected": bool(state), "problem": self.problem,
                    **{name: state.get(name) for name in ("approved", "complete", "short", "reached")}}

    def check(self):
        """How it's going, without renewing the keys: that's for the running server to do."""
        if not self.state:
            return "not connected yet: open /monzo on your aboleth page"
        if self.state["expires"] < time.time():
            return "connected, and the running aboleth will renew it"
        accounts = self._accounts(self.state)
        return f"working, {len(accounts)} accounts" if self.state["complete"] else "still fetching the history"
