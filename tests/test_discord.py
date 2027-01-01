import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent.parent))
import discord_history  # noqa: E402
import discord_import  # noqa: E402
from collect import Collector, NotReady  # noqa: E402
from discord_history import Discord, Later, Stopped, Trouble, id_at, sent  # noqa: E402
from server import make_handler  # noqa: E402
from stats import Stats  # noqa: E402
from store import Diary  # noqa: E402
from summarise import collected  # noqa: E402

LONDON = ZoneInfo("Europe/London")
TOKEN = "made-up.token"
SECRET = "only the chats folder has this"
ME, ROBIN, ALEX = "1", "2", "3"


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=LONDON).timestamp()


def message(when, author=ME, channel="10", kind=0, extra=0, **more):
    return {"id": str(id_at(at(when)) + extra), "type": kind, "channel_id": channel, "content": SECRET,
            "author": author if isinstance(author, dict) else {"id": author}, **more}


class DiscordTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "diary"
        self.now = at("2026-07-20T12:00")
        for name in ("collect.time.time", "discord_history.time.time"):
            clock = mock.patch(name, lambda: self.now)
            clock.start()
            self.addCleanup(clock.stop)
        self.chats = [{"id": "10", "type": 1, "recipients": [{"id": ROBIN, "username": "robin7", "global_name": "Robin"}]}]
        self.servers = [{"id": "50", "name": "Book Club"}]
        self.messages = {"10": [], "50": []}  # everything there is, by chat or server
        self.instead = []  # (status, headers, body) to answer with first
        self.asked = []
        self.token = TOKEN  # the one it should come with
        self.waits = []
        test = self

        class Fake(BaseHTTPRequestHandler):
            def do_GET(self):
                address = urllib.parse.urlsplit(self.path)
                query = dict(urllib.parse.parse_qsl(address.query))
                test.asked.append(address.path)
                test.assertEqual((self.headers["Authorization"], self.headers["User-Agent"]), (test.token, "aboleth"))
                status, headers, body = test.instead.pop(0) if test.instead else (200, {}, test.answer(address.path, query))
                body = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                for name, value in {"Content-Length": str(len(body)), **headers}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        api = mock.patch("discord_history.API", f"http://127.0.0.1:{server.server_port}")
        api.start()
        self.addCleanup(api.stop)
        self.collector = self.make()

    def make(self, begin="everything"):
        collector = Collector(Diary(self.root), {"DISCORD_TOKEN": TOKEN, "ABOLETH_TZ": "Europe/London", "DISCORD_FROM": begin,
                                                     "ABOLETH_CHATS": str(self.root.parent), "ABOLETH_KEYS": str(self.root.parent / "keys")})
        collector.discord.stop = mock.Mock(wait=self.waits.append, is_set=lambda: False)
        collector.discord.nudge = mock.Mock(wait=self.waits.append)
        return collector

    def answer(self, path, query):
        if path == "/users/@me":
            return {"id": ME}
        if path == "/users/@me/channels":
            return [{**c, "last_message_id": max((m["id"] for m in self.messages[c["id"]]), key=int, default=None)}
                    for c in self.chats]
        if path == "/users/@me/guilds":
            return self.servers
        if path == "/guilds/50/channels":
            return [{"id": "51", "name": "general"}]
        place, after = path.split("/")[2], int(query.get("after", query.get("min_id", 0)))
        newer = sorted((m for m in self.messages.get(place, []) if int(m["id"]) > after), key=lambda m: int(m["id"]))
        if path.endswith("/search"):
            self.assertEqual((query["author_id"], query["sort_order"]), (ME, "asc"))
            newer = [m for m in newer if m["author"]["id"] == ME and int(m["id"]) < int(query.get("max_id", 1 << 80))
                     and query.get("channel_id", m["channel_id"]) == m["channel_id"]]
            return {"total_results": len(newer), "messages": [[m] for m in newer[:25]],
                    "threads": [{"id": "52", "name": "July pick"}]}
        return newer[:int(query["limit"])][::-1]

    def file(self, day):
        path = self.root / f"2026/07/{day}/discord.md"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def test_messages_and_calls(self):
        self.messages["10"] = [
            message("2026-07-15T20:00"), message("2026-07-15T20:01", ROBIN), message("2026-07-15T21:30", kind=19),
            message("2026-07-16T03:00"),  # before dawn, so still the 15th
            message("2026-07-16T19:00", ROBIN, kind=3, call={"participants": [ROBIN, ME], "ended_timestamp": "2026-07-16T19:20:00+00:00"}),
            message("2026-07-16T21:00", kind=3, call={"participants": [ME], "ended_timestamp": "2026-07-16T20:01:00+00:00"}),
            message("2026-07-16T21:05", kind=6),
        ]
        self.messages["50"] = [message("2026-07-16T12:00", channel="51"), message("2026-07-16T12:01", ALEX, "51"),
                               message("2026-07-16T12:02", channel="52"), message("2026-07-16T12:03", channel="99"),
                               message("2026-07-16T12:04", channel="51", kind=7)]
        self.assertEqual(self.collector.discord.visit(), "working, 1 chats and 1 servers")
        self.collector.run()
        self.assertEqual(self.file(15), "---\nday: 2026-07-15\nsource: Discord\nmessages: 3\n---\n\n"
                                        "- 20:00 to 03:00 Robin: 3 messages\n")
        self.assertEqual(self.file(16), "---\nday: 2026-07-16\nsource: Discord\nmessages: 3\nin_calls: 1h 20m\n---\n\n"
                                        "- 12:00 general in Book Club: 1 message\n- 12:02 July pick in Book Club: 1 message\n"
                                        "- 12:03 Book Club: 1 message\n- 19:00 Call with Robin (1h 20m)\n")
        stats = Stats(Diary(self.root))
        found = stats.overview("month", datetime(2026, 7, 1).date(), datetime(2026, 7, 20).date())["discord"]
        self.assertEqual((found["total"], found["top"][0]), (6, ["Robin", 3]))
        sent = collected(stats.diary, stats, datetime(2026, 7, 16).date())
        self.assertIn("- 12:00 Channel-1 in Server-1: 1 message\n", sent)
        self.assertIn("- 19:00 Call with Friend-1 (1h 20m)", sent)
        self.assertNotIn(SECRET, sent)
        for path in self.root.rglob("*"):
            if path.is_file():
                saved = path.read_bytes()
                self.assertNotIn(SECRET.encode(), saved)
                self.assertNotIn(TOKEN.encode(), saved)
        self.assertIn("6 messages from you, 9 kept from everyone", self.collector.check()["Discord"])

    def test_only_new_things_are_read(self):
        self.messages["10"] = [message("2026-07-15T20:00", extra=n) for n in range(250)]
        self.messages["50"] = [message("2026-07-15T20:00", channel="51", extra=1000 + n) for n in range(60)]
        self.collector.discord.visit()
        self.assertEqual((self.asked.count("/channels/10/messages"), self.asked.count("/guilds/50/messages/search")), (3, 3))
        self.assertGreaterEqual(self.waits.count(discord_history.PACE), len(self.asked))
        self.collector.run()
        self.assertIn("messages: 310", self.file(15))
        self.asked.clear()
        self.messages["50"].append(message("2026-07-15T19:59", channel="51"))  # its search was behind
        self.collector.discord.visit()
        self.assertNotIn("/channels/10/messages", self.asked)
        self.collector.run()
        self.assertIn("messages: 311", self.file(15))

    def test_a_call_that_is_still_going(self):
        call = message("2026-07-20T11:00", ROBIN, kind=3, call={"participants": [ROBIN, ME], "ended_timestamp": None})
        self.messages["10"] = [call, message("2026-07-20T11:30")]
        self.collector.discord.visit()
        self.collector.run()
        self.assertNotIn("Call", self.file(20))
        call["call"]["ended_timestamp"] = "2026-07-20T11:45:00+00:00"
        self.collector.discord.visit()
        self.collector.run()
        self.assertIn("- 11:00 Call with Robin (1h 45m)", self.file(20))
        self.assertIn("messages: 1\n", self.file(20))

    def test_carries_on_after_stopping_halfway(self):
        self.messages["10"] = [message("2026-07-15T20:00", extra=n) for n in range(150)]
        real, calls = self.collector.discord.get, []

        def get(path, **params):
            calls.append(path)
            if calls.count("/channels/10/messages") == 2:
                raise Trouble("down")
            return real(path, **params)

        with mock.patch.object(self.collector.discord, "get", get), self.assertRaises(Trouble):
            self.collector.discord.visit()
        self.assertTrue(self.collector.discord.due(self.now))
        self.asked.clear()
        self.collector.discord.visit()
        self.assertEqual(self.asked.count("/channels/10/messages"), 1)
        self.collector.run()
        self.assertIn("messages: 150", self.file(15))

    def test_waits_when_told_to(self):
        self.instead = [(429, {}, {"retry_after": 7.5})]
        self.collector.discord.visit()
        self.assertIn(8.5, self.waits)
        self.collector.discord.quiet = 0
        self.instead = [(200, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset-After": "3"}, {"id": ME})]
        self.collector.discord.visit()
        self.assertIn(3.0, self.waits)
        self.instead = [(429, {"Retry-After": "7200"}, b"slow down")]
        with self.assertRaises(Later) as caught:
            self.collector.discord.visit()
        self.assertEqual(caught.exception.wait, 7201)
        self.collector.discord.quiet = 0
        self.instead = [(429, {}, {"retry_after": 1})] * 3
        with self.assertRaises(Later):
            self.collector.discord.visit()
        self.assertEqual(self.collector.discord.paused(), 3600)

    def test_keeps_to_a_share_of_the_limit(self):
        discord = self.collector.discord

        def limits(limit, left, resets):
            return 200, {"X-RateLimit-Limit": str(limit), "X-RateLimit-Remaining": str(left), "X-RateLimit-Reset-After": str(resets)}, []

        self.instead = [limits(4, 3, 30), limits(4, 2, 20), limits(4, 1, 10), limits(100, 99, 10), (200, {}, [])]
        for _ in range(5):
            discord.get("/x")
        # 3 in 30 seconds, and a wait for the count to start again once those are used. Never faster than usual.
        self.assertEqual([wait for wait in self.waits if wait], [2, 10, 10, 10, 10])
        self.assertEqual(discord.allowed, 2)

    def test_slows_down_when_told_to_and_remembers(self):
        self.instead = [(429, {"Retry-After": "90"}, {"retry_after": 1})] * 2
        self.collector.discord.get("/users/@me")
        self.assertEqual([round(wait, 2) for wait in self.waits], [2, 91, 91])
        self.instead = [(429, {}, {"retry_after": 3000})]
        with self.assertRaises(Later):
            self.collector.discord.get("/users/@me")
        self.asked.clear()

        again = self.make()  # as after a restart
        again.discord.stop = mock.Mock(wait=self.waits.append, is_set=mock.Mock(side_effect=[False, True]))
        again.discord.forever()
        self.assertEqual((self.asked, self.waits[-1]), ([], 3001))
        self.assertIn("carries on after 12:50", again.discord.status)
        self.assertRegex(again.check()["Discord"], r"paused until 12:50 .*, 4\.7 seconds between requests")
        self.now += 3002
        again.discord.visit()
        self.assertGreater(self.waits[-1], 4.7)
        self.assertEqual((again.chats.pause()[1], again.discord.pace), (2, 2))  # it's all read

    def test_stops_when_discord_objects(self):
        for status, body in ((401, {"message": "401: Unauthorized", "code": 0}), (403, {"code": 40002}),
                             (400, {"captcha_key": ["captcha-required"]}), (403, b"<html>blocked</html>")):
            self.instead, self.asked, self.collector.discord.objected = [(status, {}, body)], [], ""
            self.collector.discord.forever()  # comes back, because it has given up
            self.assertEqual(len(self.asked), 1)
            self.assertTrue(self.collector.discord.status.startswith("not working: "))
        self.collector.said = self.collector.run()
        self.assertIn("blocking", self.collector.connected()["discord"])

    def test_one_closed_server_doesnt_stop_the_rest(self):
        self.servers.insert(0, {"id": "49", "name": "Shut"})
        self.messages["50"] = [message("2026-07-15T20:00", channel="51")]
        real = self.collector.discord._once

        def once(path, params):
            return (403, {}, b'{"code": 50001}') if "/49/" in path else real(path, params)

        with mock.patch.object(self.collector.discord, "_once", once):
            self.assertIn("1 couldn't be read", self.collector.discord.visit())
        self.collector.run()
        self.assertIn("general in Book Club", self.file(15))

    def test_the_token_is_never_shown(self):
        self.collector.discord.token = f"{TOKEN}\nmore"
        with self.assertRaises(Stopped) as caught:
            self.collector.discord.visit()
        self.assertNotIn(TOKEN, str(caught.exception))
        self.collector.discord.token, self.collector.discord.objected = TOKEN, ""
        self.instead = [(302, {"Location": "http://127.0.0.1:1/elsewhere"}, b"")]
        with self.assertRaisesRegex(Trouble, "error 302"):  # it isn't followed
            self.collector.discord.visit()

    def test_waits_to_be_told_where_to_start(self):
        discord = self.make("").discord
        rounds = []
        discord.nudge = mock.Mock(wait=rounds.append)
        discord.stop = mock.Mock(is_set=lambda: len(rounds) == 2)
        discord.forever()
        self.assertEqual((self.asked, rounds), ([], [600, 600]))
        self.assertIn("waiting for your data package", discord.status)

    def test_starting_from_a_date(self):
        self.messages["10"] = [message("2026-07-14T20:00"), message("2026-07-15T20:00")]
        self.messages["50"] = [message("2026-07-10T20:00", channel="51"), message("2026-07-15T21:00", channel="51")]
        collector = self.make("2026-07-15")
        collector.discord.visit()
        collector.run()
        self.assertEqual((self.file(10), self.file(14)), ("", ""))
        self.assertIn("messages: 2\n", self.file(15))
        with self.assertRaisesRegex(Stopped, "has to be a date"):
            self.make("last week").discord.visit()

    def package(self, **more):
        """A data package in the shape Discord sends, with messages newest first."""
        files = {
            "messages/index.json": {"10": "Direct Message with robin7#0", "51": "general in Book Club", "60": "Unknown channel",
                                    "61": None, "70": "chat in Gone Server", "11": "Direct Message with Unknown Participant"},
            "servers/index.json": {"50": "Book Club"},
            "messages/c10/channel.json": {"id": "10", "type": "DM", "recipients": [ROBIN, ME]},
            "messages/c11/channel.json": {"id": "11", "type": "DM", "recipients": ["Deleted User", ME]},
            "messages/c51/channel.json": {"id": "51", "type": "GUILD_TEXT", "name": "general", "guild": {"id": "50", "name": "Book Club"}},
            "messages/c60/channel.json": {"id": "60", "type": "GROUP_DM"},
            "messages/c61/channel.json": {"id": "61", "type": "PUBLIC_THREAD"},
            "messages/c70/channel.json": {"id": "70", "type": "GUILD_TEXT"},
            "activity/analytics/events.json": "not even json",
            **more}
        for n, when in {"10": "2026-07-14T20:00", "11": "2026-07-14T20:30", "51": "2026-07-14T21:00", "60": "2026-07-14T22:00",
                        "61": "2026-07-14T23:00", "70": "2026-07-15T09:00"}.items():
            files.setdefault(f"messages/c{n}/messages.json", [
                {"ID": id_at(at(when)) + int(n), "Timestamp": "x", "Contents": SECRET, "Attachments": ""}])
        path = self.root.parent / "package.zip"
        with zipfile.ZipFile(path, "w") as package:
            for name, content in files.items():
                package.writestr(name, content if isinstance(content, str) else json.dumps(content))
        return path

    def test_a_data_package_then_the_token(self):
        collector = self.make("")
        path = self.package()
        for _ in range(2):  # twice is the same as once
            count, places, first, last = discord_import.bring_in(collector, path)
            self.assertEqual((count, places), (6, 6))
        collector.run()
        lines = self.file(14).split("---\n\n")[1]
        self.assertEqual(lines, "- 20:00 robin7: 1 message\n- 20:30 Unknown Participant: 1 message\n"
                                "- 21:00 general in Book Club: 1 message\n- 22:00 Group chat: 1 message\n"
                                "- 23:00 Unknown server: 1 message\n")
        self.assertIn("chat in Gone Server", self.file(15))

        # The token reads chats from the start and servers from the end of the package, and people get the names they have now.
        self.messages["10"] = [message("2026-07-01T10:00"), message("2026-07-14T20:00", extra=10), message("2026-07-16T10:00")]
        self.messages["50"] = [message("2026-07-01T10:00", channel="51"), message("2026-07-14T21:00", channel="51", extra=51)]
        collector.discord.visit()
        collector.run()
        self.assertIn("messages: 1\n", self.file("01"))
        self.assertIn("messages: 5\n", self.file(14))
        self.assertIn("- 20:00 Robin: 1 message", self.file(14))
        self.assertIn("- 10:00 Robin: 1 message", self.file(16))
        for saved in self.root.rglob("*"):
            if saved.is_file():
                self.assertNotIn(SECRET.encode(), saved.read_bytes())

    def test_a_package_after_the_token_has_started(self):
        self.messages["10"] = [message("2026-07-14T20:00", extra=10), message("2026-07-16T10:00")]
        self.collector.discord.visit()
        discord_import.bring_in(self.collector, self.package())
        self.collector.run()
        self.assertIn("- 20:00 Robin: 1 message\n", self.file(14))
        self.assertIn("messages: 5\n", self.file(14))

    def test_a_package_from_someone_else(self):
        self.collector.discord.visit()
        path = self.package(**{f"messages/c{n}/channel.json": {"id": n, "type": "DM", "recipients": ["8", other]}
                               for n, other in (("10", ROBIN), ("11", ALEX))})
        with self.assertRaisesRegex(ValueError, "different account"):
            discord_import.bring_in(self.collector, path)

    def talk(self, day, name, after=0, collector=None):
        return (collector or self.collector).conversation(date(2026, 7, day), name, after)

    def test_reading_a_conversation(self):
        robin = {"author": {"id": ROBIN, "global_name": "Robin"}}
        mine = {"author": {"id": ME, "username": "sam"}}
        self.messages["10"] = [
            message("2026-07-15T02:00", **mine),  # still the 14th
            message("2026-07-15T20:00", **{**mine, "content": "hi <@2> <:wave:99>", "mentions": [{"id": ROBIN, "global_name": "Robin"}]}),
            message("2026-07-15T20:01", **{**robin, "content": "<b>look</b> https://example.com/a", "attachments": [
                {"filename": "cat.png", "url": "https://cdn.example/cat.png"}, {"filename": "bad", "url": "javascript:alert(1)"}]}),
            message("2026-07-15T20:02", kind=6, **{**robin, "content": ""}),
            message("2026-07-16T03:00", **{**mine, "content": "night"}),
            message("2026-07-16T09:00", **mine)]
        self.collector.discord.visit()
        self.asked.clear()
        found = self.talk(15, "Robin")
        self.assertEqual([(m["at"], m["who"], m["mine"], m["text"]) for m in found["messages"]], [
            ("20:00", "", True, "hi @Robin :wave:"), ("20:01", "Robin", False, "<b>look</b> https://example.com/a"),
            ("03:00", "", True, "night")])
        self.assertEqual(found["messages"][1]["files"], [{"name": "cat.png", "url": "https://cdn.example/cat.png"}])
        self.assertEqual((found["more"], found["note"], self.asked), (None, "", []))
        self.collector.run()
        for saved in self.root.rglob("*"):
            if saved.is_file():
                for text in (b"look</b>", b"night", SECRET.encode()):
                    self.assertNotIn(text, saved.read_bytes())
        with self.assertRaisesRegex(ValueError, "no chat by that name"):
            self.talk(15, "Alexis")
        with self.assertRaisesRegex(ValueError, "no chat by that name"):
            self.talk(1, "Robin")

    def test_a_long_conversation_comes_in_parts(self):
        self.messages["10"] = [message("2026-07-15T20:00", extra=n) for n in range(350)] + [message("2026-07-18T10:00")]
        self.collector.discord.visit()
        first = self.talk(15, "Robin")
        second = self.talk(15, "Robin", int(first["more"]))
        self.assertEqual([len(first["messages"]), len(second["messages"]), second["more"]], [200, 150, None])

    def test_only_your_side_of_a_server(self):
        self.messages["50"] = [message("2026-07-15T20:00", channel="51"), message("2026-07-15T20:01", ALEX, "51"),
                               message("2026-07-15T20:02", channel="52")]
        self.collector.discord.visit()
        found = self.talk(15, "general in Book Club")
        self.assertEqual((len(found["messages"]), found["note"]), (1, "Only your own messages are kept from servers."))

    def test_the_package_then_the_other_side(self):
        collector = self.make("")
        path = self.package()
        self.root.parent.chmod(0o755)  # as it is after a git pull
        discord_import.bring_in(collector, path)
        self.assertEqual([oct(path.stat().st_mode & 0o777) for path in (collector.chats.path, collector.chats.path.parent)],
                         ["0o600", "0o700"])
        self.messages["10"] = [message("2026-07-01T10:00", ROBIN), message("2026-07-14T20:00", extra=10, content="new words"),
                               message("2026-07-14T20:01", ROBIN, content="hello <@1>")]
        real = collector.discord._once

        def once(path, params, *more):  # the chats that aren't in the list
            return (403, {}, b'{"code": 50001}') if "/channels/1" in path and "/10/" not in path or "/60/" in path else real(path, params, *more)

        with mock.patch.object(collector.discord, "_once", once):
            found = self.talk(14, "robin7", collector=collector)  # before the reading gets there
            self.assertEqual([m["text"] for m in found["messages"]], ["new words", "hello @you"])
            collector.discord.visit()
            self.asked.clear()
            collector.discord.visit()  # the closed ones aren't tried again
        self.assertEqual([path for path in self.asked if path.startswith("/channels")], [])
        self.assertEqual([m["text"] for m in self.talk(14, "Robin", collector=collector)["messages"]], ["new words", "hello @you"])
        lost = self.talk(14, "Unknown Participant", collector=collector)
        self.assertEqual(([m["text"] for m in lost["messages"]], "only your side" in lost["note"]), ([SECRET], True))
        discord_import.bring_in(collector, path)  # what Discord sent stays
        self.assertEqual([m["text"] for m in self.talk(14, "Robin", collector=collector)["messages"]], ["new words", "hello @you"])

    def test_deleted_messages_stay(self):
        self.messages["10"] = [message("2026-07-15T20:00"), message("2026-07-15T20:01", ROBIN, content="oops")]
        self.collector.discord.visit()
        self.messages["10"] = [message("2026-07-16T20:00")]
        self.collector.discord.visit()
        self.assertEqual(self.talk(15, "Robin")["messages"][-1]["text"], "oops")
        self.assertEqual(self.collector.chats.count(), 3)

    def test_reading_the_chats(self):
        chats = self.collector.chats
        self.assertEqual((list(chats.messages(0, self.now)), chats.me, chats.done), ([], None, 0))
        self.assertFalse(chats.path.exists())
        self.messages["10"] = [message("2026-07-15T20:00", extra=n) for n in range(5)] + [
            message("2026-07-16T20:00", {"id": ROBIN, "username": "robin7", "global_name": "Rob"}, content="Straße 50%")]
        self.messages["50"] = [message("2026-07-15T21:00", channel="51")]
        self.collector.discord.visit()
        with mock.patch("chats.CHUNK", 2):
            whole = list(chats.messages(0, self.now))
            self.assertEqual([m.id for m in chats.messages(0, self.now, newest=True)], [m.id for m in whole][::-1])
        self.assertEqual((len(whole), chats.me), (7, ME))
        self.assertEqual([(m.by, m.mine, m.to) for m in chats.messages(0, self.now, words=["STRASSE", "nope"])], [(ROBIN, False, ["Friend", ROBIN])])
        self.assertEqual(len(list(chats.messages(0, self.now, ["Channel", "51"]))), 1)
        self.assertEqual(list(chats.messages(0, self.now, words=["_"])), [])
        known = json.loads((self.root / ".aboleth/discord_names.json").read_text()) if self.collector.run() else {}
        self.assertEqual((known["names"][known["ids"]["Friend 2"]], known["also"][known["ids"]["Friend 2"]]), ("Rob", ["robin7", "Robin"]))

    def test_the_chats_folder_cant_be_written(self):
        discord = self.collector.discord
        discord.chats.path = self.root / "missing" / "discord.db"
        discord.stop = mock.Mock(wait=self.waits.append, is_set=mock.Mock(side_effect=[False, True]))
        discord.forever()
        self.assertIn("couldn't save to the chats folder", discord.status)

    def test_tapping_stops_when_discord_objects(self):
        self.messages["10"] = [message("2026-07-20T11:00")]  # today, so there could be more by now
        self.collector.discord.visit()
        self.instead = [(429, {}, {"retry_after": 60})]
        found = self.talk(20, "Robin")
        self.assertEqual((len(found["messages"]), "slow down" in found["problem"]), (1, True))
        self.collector.discord.quiet = 0
        self.instead = [(401, {}, {})]
        self.asked.clear()
        for _ in range(2):
            self.assertIn("didn't accept", self.talk(20, "Robin")["problem"])
        self.assertEqual(len(self.asked), 1)
        self.assertIn("didn't accept", self.collector.discord.status)

    def test_the_page_can_only_ask_when_signed_in(self):
        self.messages["10"] = [message("2026-07-15T20:00")]
        self.collector.discord.visit()
        self.collector.run()
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(Diary(self.root), "pass", self.collector))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        address = f"http://127.0.0.1:{server.server_port}"

        def post(path, body, cookie=""):
            request = urllib.request.Request(address + path, json.dumps(body).encode(), {"X-Aboleth": "1", "Cookie": cookie})
            with urllib.request.urlopen(request) as reply:
                return reply.headers, json.load(reply)

        with self.assertRaises(urllib.error.HTTPError) as caught:
            post("/api/conversation", {"day": "2026-07-15", "name": "Robin"})
        self.assertEqual(caught.exception.code, 401)
        cookie = post("/api/login", {"password": "pass"})[0]["Set-Cookie"].split(";")[0]
        headers, found = post("/api/conversation", {"day": "2026-07-15", "name": "Robin"}, cookie)
        self.assertEqual((headers["Cache-Control"], found["messages"][0]["text"]), ("no-store", SECRET))
        with urllib.request.urlopen(urllib.request.Request(address + "/api/offline?tz=Europe/London", headers={"Cookie": cookie})) as reply:
            self.assertNotIn(SECRET, reply.read().decode())

    def test_a_new_token_from_the_page(self):
        new, file = "another-made-up.token", self.root.parent / "keys" / "discord.json"
        old = self.collector.discord
        old.visit()
        old.quiet, old.pace, self.token = 0, 3, new
        with mock.patch.object(Discord, "start") as start, mock.patch("discord_history.PACE", 0), mock.patch.object(threading.Event, "wait", lambda event, seconds=None: self.waits.append(seconds)):
            # Nothing changes when Discord won't have it, and the token isn't in what's said.
            for instead, body, reason in (((401, {}, {}), {"id": ME}, "didn't accept"), ((200, {}, {"id": "9"}), {"id": "9"}, "different account"),
                                          ((403, {}, {"code": 40002}), None, "check the account")):
                self.instead = [instead]
                with self.assertRaises(ValueError) as caught:
                    self.collector.link_discord(new)
                self.assertIn(reason, str(caught.exception))
                self.assertNotIn(new, str(caught.exception))
            for bad in ("", "short", "two words that are long enough", "é" * 30, None, 5, "line\nbreak" * 5):
                self.assertRaises(ValueError, self.collector.link_discord, bad)
            self.assertIs(self.collector.discord, old)
            self.assertFalse(file.exists() or start.called)

            old.stop, old.nudge, self.asked = threading.Event(), threading.Event(), []
            self.assertEqual(self.collector.link_discord(f' "{new}"\n'), "")
            self.assertEqual((self.asked, start.call_count), (["/users/@me"], 1))
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
            fresh = self.collector.discord
            self.assertEqual((fresh.token, fresh.pace, fresh.turn), (new, 3, old.turn))  # no faster than before
            self.assertRaisesRegex(Trouble, "switched off", old.get, "/users/@me")  # and the old one asks nothing more
            self.assertEqual(len(self.asked), 1)
            self.assertEqual(self.make().discord.token, new)  # also after a restart

            fresh.quiet = self.now + 3000  # Discord wants to be left alone, so it's saved without asking
            self.assertIn("slow down", self.collector.link_discord(new))
            self.assertEqual((len(self.asked), self.collector.discord.quiet), (1, self.now + 3000))

            self.collector.forget_discord()
            self.assertEqual((file.exists(), self.collector.discord.token), (False, TOKEN))  # the one in .env

    def test_once_a_night(self):
        discord = self.collector.discord
        self.assertTrue(discord.due(self.now))
        discord.visit()
        self.assertFalse(discord.due(at("2026-07-21T09:59")))
        self.assertTrue(discord.due(at("2026-07-21T10:00")))
        self.now = at("2026-07-21T06:10")
        discord.catch_up(at("2026-07-21T06:00"))  # a summary wants yesterday
        self.assertTrue(discord.due(self.now))
        discord.visit()
        discord._settle(False)
        self.assertIsNone(discord.wanted)
        self.assertFalse(discord.due(at("2026-07-21T10:00")))
        self.assertTrue(discord.due(at("2026-07-22T10:00")))
        self.assertAlmostEqual(sent(id_at(self.now)), self.now, places=2)

    def ask_for_a_round(self, until):
        folder = self.root / ".aboleth"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "collect-now.json").write_text(json.dumps({"asked": self.now, "since": "2026-07-19", "until": until}))
        self.collector.heed()

    def answer_now(self):
        return json.loads((self.root / ".aboleth/collected-now.json").read_text())

    def test_a_summary_can_have_it_catch_up(self):
        self.collector.discord.visit()
        self.now = at("2026-07-21T06:10")
        self.messages["10"] = [message("2026-07-21T05:30")]  # before dawn, so still the 20th
        self.ask_for_a_round(at("2026-07-21T06:00"))
        self.assertFalse(self.answer_now()["done"])
        self.assertIsNone(self.collector._ready())  # until Discord has been read
        self.collector.discord.stop.is_set = mock.Mock(side_effect=[False, True])
        self.collector.discord.forever()
        request = self.collector._ready()
        self.collector._answer_with(request, self.collector.run())
        self.assertEqual((self.answer_now()["done"], self.answer_now()["missing"]), (True, []))
        self.assertIn("messages: 1\n", self.file(20))
        self.collector.heed()  # the same request again
        self.assertIsNone(self.collector.request)

    def test_catching_up_stops_when_discord_objects(self):
        for instead, asked in (((429, {}, {"retry_after": 3000}), 1), ((401, {}, {}), 1)):
            self.now += 86400
            self.collector = self.make()
            self.collector.discord.visit()
            self.now += 86400
            self.instead = [instead]
            self.asked.clear()
            self.ask_for_a_round(self.now)
            self.collector.discord.stop.is_set = mock.Mock(side_effect=[False, True])
            self.collector.discord.forever()
            self.collector._answer_with(self.collector._ready(), self.collector.run())
            self.assertEqual((self.answer_now()["done"], self.answer_now()["missing"]), (True, ["Discord"]))
            self.assertEqual(len(self.asked), asked)
        self.now += 60
        self.ask_for_a_round(self.now)  # it refused, so it isn't asked any more
        self.assertIsNone(self.collector.discord.wanted)

    def test_off_without_a_token(self):
        collector = Collector(Diary(self.root), {"DISCORD_TOKEN": ""})
        self.assertIsNone(collector.discord)
        self.assertEqual(collector.connected()["discord"], "off")
        self.assertTrue(collector.check()["Discord"].startswith("off"))
        self.assertNotIn("Discord", collector.run())


if __name__ == "__main__":
    unittest.main()
