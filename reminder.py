"""A nudge through ntfy (https://ntfy.sh, or your own server) when nothing has been written yet.

It's switched on, and its time picked, on the Settings page. The message says nothing about what's in the diary,
because anyone who knows the topic's name can read it.
"""

import http.client
import json
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from datetime import time as clock
from zoneinfo import ZoneInfo

from settings import Settings

EVERY = 20  # seconds between looks at the clock
LATE = 2 * 3600  # after the server was off, or ntfy was, a reminder this late is still worth sending
AGAIN = 300  # how long to wait after ntfy couldn't be reached
NUDGE = "You haven't written anything today yet."


class NotSent(Exception):
    """The message didn't go, with the reason in words."""


class _StayPut(urllib.request.HTTPRedirectHandler):
    """Following a redirect would turn the message into a plain look at a page, and seem to have worked."""

    def redirect_request(self, *args):
        return None


def send(reminder, text):
    message = {"topic": reminder["topic"], "title": "aboleth", "message": text}
    if reminder["page"]:
        message["click"] = reminder["page"]
    request = urllib.request.Request(reminder["address"], json.dumps(message).encode(),
                                     {"User-Agent": "aboleth", "Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.build_opener(_StayPut).open(request, timeout=10) as reply:
            answer = json.load(reply)
    except urllib.error.HTTPError as error:
        if 300 <= error.code < 400:
            raise NotSent("that address sends visitors on to another one, so use that one") from None
        hint = {401: ", so it wants a password", 403: ", so it doesn't allow this topic", 429: ", so it's too busy"}
        raise NotSent(f"ntfy answered with error {error.code}{hint.get(error.code, '')}") from None
    except (OSError, http.client.HTTPException) as error:
        raise NotSent(f"couldn't reach ntfy ({type(error).__name__})") from None
    except ValueError:
        answer = None
    if not isinstance(answer, dict) or answer.get("event") != "message":
        raise NotSent("what answered wasn't ntfy, so check the address")


class Reminder:
    def __init__(self, diary, zone_name="UTC"):
        self.diary = diary
        self.zone_name, self.zone = zone_name, ZoneInfo(zone_name)
        self.path = diary.root / ".aboleth" / "reminder.json"
        self.problem = ""
        self.wait_until = 0

    def _notes(self):
        try:
            notes = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            notes = None
        return notes if isinstance(notes, dict) else {}

    def _note(self, notes):
        self.diary._write(self.path, json.dumps(notes) + "\n")

    def look(self, now):
        """Send the reminder if it's time, `now` being seconds since 1970. Returns whether it went."""
        reminder, notes = Settings(self.diary).read()["reminder"], self._notes()
        ready = reminder["on"] and reminder["address"] and reminder["topic"]
        wanted = reminder["time"] if ready else None
        if notes.get("time") != wanted:
            # Picking a time that's already gone today means from tomorrow. The minute is for picking this very one.
            notes = {"time": wanted, "since": now - 60}
            self._note(notes)
            self.problem, self.wait_until = "", 0
        if not ready:
            return False

        moment = datetime.fromtimestamp(now, self.zone)
        due = datetime.combine(moment.date(), clock.fromisoformat(wanted), self.zone)
        if due.timestamp() > now:
            due = datetime.combine(moment.date() - timedelta(days=1), due.time(), self.zone)
        if due.timestamp() < notes["since"] or now - due.timestamp() > LATE or notes.get("sent") == due.isoformat():
            return False
        # A time after midnight is for the day before. If that's over, because of sleep or dawn, it's too late.
        day = due.date() - timedelta(days=due < self.diary.dawn(due.date(), self.zone))
        if self.diary.now(moment)["day"] != day.isoformat() or self.diary.written(day) or now < self.wait_until:
            return False
        try:
            send(reminder, NUDGE)
        except NotSent as error:
            self.problem, self.wait_until = str(error), now + AGAIN
            print(f"Reminder: {error}", flush=True)
            return False
        self.problem = ""
        self._note({**notes, "sent": due.isoformat()})
        return True

    def test(self):
        """Send one now, whatever has been written. Returns what went wrong, or nothing."""
        reminder = Settings(self.diary).read()["reminder"]
        if not reminder["address"] or not reminder["topic"]:
            return "there's no ntfy address yet"
        try:
            send(reminder, "This is a test. Reminders will look like this.")
        except NotSent as error:
            return str(error)
        self.problem, self.wait_until = "", 0
        return ""

    def forever(self):
        while True:
            try:
                self.look(time.time())
            except Exception as error:  # one bad round must never end the reminders
                print(f"Reminder: not working: {type(error).__name__}: {error}", flush=True)
            time.sleep(EVERY)

    def start(self):
        try:
            Settings(self.diary).make_topic()
        except OSError as error:
            print(f"Reminder: couldn't save a topic ({type(error).__name__})", flush=True)
        threading.Thread(target=self.forever, daemon=True).start()
