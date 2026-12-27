import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))
import monzo  # noqa: E402
from collect import Collector  # noqa: E402
from server import make_handler  # noqa: E402
from stats import Stats  # noqa: E402
from store import Diary  # noqa: E402

NOW = datetime(2026, 7, 16, 12, tzinfo=timezone.utc)
BACK = "https://diary.example/monzo/callback"


def bought(name, pounds, when, **more):
    return {"id": f"tx_{name}_{when}", "created": when, "amount": -round(pounds * 100), "currency": "GBP",
            "description": name.upper(), "category": "eating_out", "merchant": {"name": name}, "scheme": "mastercard",
            "include_in_spending": True, "is_load": False, "counterparty": {}, "user_id": "me", **more}


class FakeMonzo(BaseHTTPRequestHandler):
    """Answers like Monzo does, as far as its docs and forum say."""

    def log_message(self, *args):
        pass

    def answer(self, status, body):
        body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        bank = self.server.bank
        form = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()))
        bank.asked.append(("POST", self.path))
        if self.path == "/oauth2/logout":
            bank.access = None
            return self.answer(200, {})
        right = form.get("code") == "good" if form["grant_type"] == "authorization_code" else \
            form.get("refresh_token") == f"refresh{bank.keys}"
        if not right or form["client_secret"] != "hush":
            return self.answer(401, {"code": "unauthorized.bad_refresh_token"})
        bank.keys += 1
        bank.access = f"access{bank.keys}"
        self.answer(200, {"access_token": bank.access, "expires_in": 21600, "user_id": "me",
                          **({"refresh_token": f"refresh{bank.keys}"} if bank.confidential else {})})

    def do_GET(self):
        bank = self.server.bank
        url = urllib.parse.urlsplit(self.path)
        query = dict(urllib.parse.parse_qsl(url.query))
        bank.asked.append(("GET", url.path))
        if not bank.access or self.headers["Authorization"] != f"Bearer {bank.access}":
            return self.answer(401, {"code": "unauthorized.bad_access_token"})
        if not bank.approved:
            return self.answer(403, {"code": "forbidden.insufficient_permissions"})
        if url.path == "/accounts":
            return self.answer(200, {"accounts": bank.accounts})
        since, before = monzo.moment(query["since"]), monzo.moment(query["before"])
        if before - since > 365 * 86400:
            return self.answer(400, {"code": "bad_request.invalid_time_range"})
        if bank.locked and since < bank.now - 90 * 86400:
            return self.answer(403, {"code": "forbidden.verification_required"})
        found = sorted((t for t in bank.transactions.get(query["account_id"], [])
                        if since <= monzo.moment(t["created"]) < before), key=lambda t: t["created"])
        self.answer(200, {"transactions": found[:int(query["limit"])]})


class MonzoTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root, self.keys = Path(temp.name) / "diary", Path(temp.name) / "keys"
        self.now = NOW.timestamp()
        self.bank = SimpleNamespace(now=self.now, access=None, keys=0, approved=True, locked=False, confidential=True,
                                 transactions={}, asked=[], accounts=[
            {"id": "acc_1", "type": "uk_retail", "created": "2023-01-10T09:00:00.5Z", "currency": "GBP",
             "sort_code": "040004", "account_number": "12345678"}])
        fake = ThreadingHTTPServer(("127.0.0.1", 0), FakeMonzo)
        fake.bank = self.bank
        self.serve(fake)
        for patch in (mock.patch("monzo.API", f"http://127.0.0.1:{fake.server_port}"),
                      mock.patch("monzo.time.time", lambda: self.now),
                      mock.patch.object(monzo.Monzo, "_follow", lambda *_: None)):  # tests do the rounds themselves
            patch.start()
            self.addCleanup(patch.stop)
        self.collector = self.make()

    def serve(self, server):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def make(self, **env):
        self.diary = Diary(self.root)
        return Collector(self.diary, {"ABOLETH_TZ": "Europe/London", "ABOLETH_KEYS": str(self.keys),
                                      "ABOLETH_SOURCES": "/nowhere", "MONZO_CLIENT_ID": "client",
                                      "MONZO_CLIENT_SECRET": "hush", **env})

    def connect(self, code="good"):
        address = self.collector.monzo.begin(BACK)
        state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(address).query))["state"]
        return self.collector.monzo.finish({"state": state, "code": code})

    def file(self, day):
        path = self.root / day.replace("-", "/") / "spending.md"
        return path.read_text() if path.exists() else None

    def test_what_counts(self):
        self.bank.accounts.append({"id": "acc_2", "type": "uk_retail_joint", "created": "2024-01-10T09:00:00Z",
                                   "sort_code": "040004", "account_number": "87654321"})
        self.bank.accounts.append({"id": "acc_3", "type": "uk_loan", "created": "2024-01-10T09:00:00Z"})
        self.bank.transactions = {"acc_1": [
            bought("Some  Cafe", 4.5, "2026-07-15T11:31:00.123Z"),
            bought("Late Bar (Soho)", 1200, "2026-07-16T01:00:00Z"),  # before dawn, so still the 15th
            bought("Shop", -10, "2026-07-15T13:00:00Z", category="shopping"),
            bought("Alex", 7.05, "2026-07-15T14:00:00Z", merchant=None, category="category_0000A1",
                   counterparty={"name": "Alex", "account_number": "1", "sort_code": "2"}),
            bought("Declined", 9, "2026-07-15T14:00:00Z", decline_reason="OTHER"),
            bought("Check", 0, "2026-07-15T14:00:00Z"),
            bought("pot_1", 50, "2026-07-15T14:00:00Z", merchant=None, scheme="uk_retail_pot"),
            bought("Hidden", 50, "2026-07-15T14:00:00Z", include_in_spending=False),
            bought("Wages", -900, "2026-07-15T14:00:00Z", merchant=None),
            bought("To joint", 60, "2026-07-15T14:00:00Z", merchant=None,
                   counterparty={"name": "Us", "sort_code": "040004", "account_number": "87654321"})],
            "acc_2": [bought("Grocer", 20, "2026-07-14T10:00:00Z", category="groceries"),
                      bought("Theirs", 30, "2026-07-14T10:00:00Z", user_id="them")]}
        self.assertTrue(self.connect())
        self.assertEqual(self.collector.run()["Monzo"], "working")
        self.assertEqual(self.file("2026-07-15"), (
            "---\nday: 2026-07-15\nsource: Monzo\nspent_gbp: 1201.55\n---\n\n"
            "- 12:31 £4.50 Some Cafe (eating out)\n- 14:00 -£10.00 Shop (shopping)\n"
            "- 15:00 £7.05 Alex (other)\n- 02:00 £1200.00 Late Bar (Soho) (eating out)\n"))
        self.assertIn("spent_gbp: 20.00\n---\n\n- 11:00 £20.00 Grocer (groceries)\n", self.file("2026-07-14"))
        week = Stats(self.diary).overview("week", NOW.date(), NOW.date())["spending"]
        self.assertEqual(week, {"total": 122155, "kinds": [["eating out", 120450], ["groceries", 2000], ["other", 705]],
                                "shops": [["Late Bar (Soho)", 120000], ["Grocer", 2000], ["Alex", 705], ["Some Cafe", 450]]})

    def test_the_whole_history(self):
        start = datetime(2023, 1, 11, tzinfo=timezone.utc)
        days = [start + timedelta(hours=7 * n) for n in range(4300)]
        self.bank.transactions["acc_1"] = [bought(f"Shop {n}", 1, f"{d:%Y-%m-%dT%H:%M:%SZ}") for n, d in enumerate(days)
                                           if d.timestamp() < self.now]
        total = len(self.bank.transactions["acc_1"])
        self.connect()
        self.collector.monzo.sync()
        with self.collector._open() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM events WHERE kind = 'monzo'").fetchone()[0], total)
        db.close()
        status = self.collector.monzo.status()
        self.assertEqual((status["complete"], status["short"]), (True, False))
        self.bank.asked.clear()
        self.now += 600
        self.collector.monzo.sync()
        self.assertEqual(self.bank.asked, [("GET", "/accounts"), ("GET", "/transactions")])

    def test_too_late_for_the_history(self):
        self.bank.locked = True
        self.bank.transactions["acc_1"] = [bought("Old", 1, "2025-01-01T12:00:00Z"), bought("New", 1, "2026-07-01T12:00:00Z")]
        self.connect()
        self.collector.run()
        self.assertTrue(self.collector.monzo.status()["short"])
        self.assertIsNone(self.file("2025-01-01"))
        self.assertTrue(self.file("2026-07-01"))
        self.bank.locked = False
        self.connect()
        self.collector.run()
        self.assertFalse(self.collector.monzo.status()["short"])
        self.assertTrue(self.file("2025-01-01"))

    def test_waiting_for_approval(self):
        self.bank.approved = False
        self.connect()
        self.collector.said = self.collector.run()
        self.assertEqual(self.collector.connected()["spending"], "waiting for you to approve it in the Monzo app")
        self.bank.approved = True
        self.collector.said = self.collector.run()
        self.assertEqual(self.collector.connected()["spending"], "on")
        self.bank.approved = False
        self.assertIn("approve it again", self.collector.run()["Monzo"])

    def test_keys_are_renewed_and_kept(self):
        self.connect()
        self.collector.monzo.sync()
        self.now += 7 * 3600
        self.collector.monzo.sync()
        self.assertEqual(self.bank.keys, 2)
        kept = self.keys / "monzo.json"
        self.assertEqual(kept.stat().st_mode & 0o777, 0o600)
        self.collector = self.make()  # as if it had restarted
        self.bank.access = None  # refused early
        with self.assertRaisesRegex(monzo.Trouble, "ended the connection"):
            self.bank.keys = 9
            self.collector.monzo.sync()
        self.bank.keys = 2
        self.collector.monzo.sync()
        self.assertEqual(self.bank.keys, 3)
        self.collector.run()
        for path in self.root.rglob("*"):
            if path.is_file():
                self.assertNotRegex(path.read_bytes(), b"access\\d|refresh\\d|hush|12345678")
        self.collector.monzo.disconnect()
        self.assertFalse(kept.exists())
        self.assertIsNone(self.bank.access)
        self.assertEqual({path for method, path in self.bank.asked if method == "POST"}, {"/oauth2/token", "/oauth2/logout"})
        self.assertEqual({path for method, path in self.bank.asked if method == "GET"}, {"/accounts", "/transactions"})

    def test_changes_and_outages(self):
        self.bank.transactions["acc_1"] = [bought("Cafe", 5, "2026-07-15T12:00:00Z"), bought("Hotel", 80, "2026-07-14T12:00:00Z")]
        self.connect()
        self.collector.run()
        self.bank.transactions["acc_1"] = [bought("Cafe", 6, "2026-07-15T12:00:00Z", category="holidays")]
        self.collector.run()
        self.assertIn("£6.00 Cafe (holidays)", self.file("2026-07-15"))
        self.assertIsNone(self.file("2026-07-14"))  # a hold that was let go
        self.bank.transactions["acc_1"] = []
        self.collector.run()
        self.assertTrue(self.file("2026-07-15"))

    def test_savings_are_left_out_of_days_already_saved(self):
        self.bank.transactions["acc_1"] = [
            bought("Cafe", 5, "2024-03-05T12:00:00Z"), bought("Nest Egg", 100, "2024-03-05T13:00:00Z", category="savings"),
            bought("Nest Egg", 100, "2024-03-06T13:00:00Z", category="savings")]
        self.connect()
        with mock.patch("collect.NOT_SPENDING", []):  # as it was before
            self.collector.run()
        self.assertIn("spent_gbp: 105.00", self.file("2024-03-05"))
        self.assertTrue(self.file("2024-03-06"))
        self.bank.locked = True  # the old days can't be asked for again
        self.collector = self.make()
        self.collector.run()
        self.assertIn("spent_gbp: 5.00\n---\n\n- 12:00 £5.00 Cafe (eating out)\n", self.file("2024-03-05"))
        self.assertIsNone(self.file("2024-03-06"))

    def test_when_connecting_goes_wrong(self):
        self.assertFalse(self.collector.monzo.finish({"state": "", "code": "good"}))
        self.collector.monzo.begin(BACK)
        self.assertFalse(self.collector.monzo.finish({"state": "guess", "code": "good"}))
        self.assertTrue(self.connect(code="bad"))
        self.assertIn("client ID", self.collector.monzo.status()["problem"])
        self.bank.confidential = False
        self.connect()
        self.assertIn("Confidential", self.collector.monzo.status()["problem"])
        self.assertFalse(self.collector.monzo.status()["connected"])
        self.assertEqual(self.collector.run()["Monzo"], "not working: not connected yet")
        for wrong in ("https://x.example/other", "javascript:alert(1)//monzo/callback"):
            with self.assertRaises(ValueError):
                self.collector.monzo.begin(wrong)
        address = self.collector.monzo.begin(BACK)
        self.now += 2 * 3600
        self.assertFalse(self.collector.monzo.finish(dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(address).query)) | {"code": "good"}))

    def test_the_page(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.diary, "secret", self.collector))
        self.serve(server)

        class Stay(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args):
                return None

        def call(path, body=None, **headers):
            request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}{path}",
                                             None if body is None else json.dumps(body).encode(), headers)
            try:
                with urllib.request.build_opener(Stay).open(request) as reply:
                    return reply.status, reply.headers, reply.read()
            except urllib.error.HTTPError as error:
                with error:
                    return error.code, error.headers, error.read()

        ours = {"X-Aboleth": "1"}
        self.assertEqual(call("/monzo")[0], 200)
        self.assertEqual(call("/api/monzo")[0], 401)
        self.assertEqual(call("/api/monzo/connect", {"redirect": BACK}, **ours)[0], 401)
        self.assertEqual(call("/api/monzo/disconnect", {}, **ours)[0], 401)
        cookie = {"Cookie": call("/api/login", {"password": "secret"}, **ours)[1]["Set-Cookie"].split(";")[0]}
        self.assertEqual(call("/api/monzo/connect", {"redirect": BACK}, **cookie)[0], 403)
        address = json.loads(call("/api/monzo/connect", {"redirect": BACK}, **ours, **cookie)[2])["address"]
        sent = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(address).query))
        self.assertEqual(sent["redirect_uri"], BACK)
        self.assertEqual(call("/monzo/callback?code=good&state=x")[1]["Location"], "/monzo?expired")
        back = f"/monzo/callback?code=good&state={sent['state']}"  # in a browser that isn't signed in
        self.assertEqual(call(back)[1]["Location"], "/monzo")
        self.assertEqual(call(back)[1]["Location"], "/monzo?expired")
        status = call("/api/monzo", **cookie)[2]
        self.assertTrue(json.loads(status)["connected"])
        self.assertNotIn(b"access1", status)
        self.assertNotIn(b"/monzo", call("/worker")[2].split(b"\n")[1])


if __name__ == "__main__":
    unittest.main()
