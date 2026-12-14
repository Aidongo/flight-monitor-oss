import copy
import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from monitor.google_browser import BrowserAccessError, GoogleBrowser
from monitor.google_codec import response_payloads
from monitor.google_provider import GoogleProvider
from monitor.model import make_jobs, normalize_config
from monitor.store import Store

NOW = datetime(2026, 10, 9, tzinfo=timezone.utc)
FIXTURE = (Path(__file__).parent / "fixtures" / "google-xmn-browser.txt").read_text()
BOARD = next(response_payloads(FIXTURE))


def rpc_reply(text):
    return subprocess.CompletedProcess([], 0, (text + "\n200").encode(), b"")


def frame(payload):
    return json.dumps([["wrb.fr", None, json.dumps(payload)]])


def missing_direct_prices():
    board = copy.deepcopy(BOARD)
    for index in (2, 3):
        for row in board[index][0] if isinstance(board[index], list) else []:
            if len(row[0][2]) == 1:
                row[1][0] = []
    return frame(board)


def browser_reply(job, text=FIXTURE):
    return {"status": 200, "text": text, "elapsed_ms": 1800, "query": {"one_way": 2, "cabin": 1, "passengers": [1, 0, 0, 0], "segments": [{"origin": job["origin"]["airports"], "destination": job["destination"]["airports"], "date": job["date"]}]}}


class GoogleBrowserTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = normalize_config({"title": "直飞补价测试", "legs": [{"date": "2027-02-07", "origins": ["厦门"], "destinations": ["新加坡"], "windows": [{"start": "06:00", "end": "12:00"}, {"start": "12:00", "end": "17:00"}], "stops": [0, 1]}]})
        self.jobs = make_jobs(self.config, NOW)
        self.browser = Mock(side_effect=lambda job, cancelled: GoogleBrowser.decode_reply(browser_reply(job), job))
        self.provider = GoogleProvider(self.temp.name, browser=self.browser)
        self.provider.next_start = -1e9

    def tearDown(self):
        self.temp.cleanup()

    def run_group(self, jobs=None, request=None, cancelled=None):
        with patch.object(self.provider, "request", return_value=rpc_reply(missing_direct_prices())) if request is None else patch.object(self.provider, "request", side_effect=request), patch("monitor.google_provider.utcnow", return_value=NOW):
            return self.provider.search_group(jobs or self.jobs, cancelled)

    def test_one_supplement_resolves_both_windows_with_verified_cny_prices(self):
        results = self.run_group()
        self.assertEqual(self.browser.call_count, 1)
        morning = next(r for j, r in results if j["stops"] == 0 and j["window"]["start"] == 360)
        afternoon = next(r for j, r in results if j["stops"] == 0 and j["window"]["start"] == 720)
        self.assertEqual(morning["status"], "ok")
        self.assertEqual(morning["flights"][0]["flight_number"], "MF851")
        self.assertEqual(morning["flights"][0]["price_minor"], 192600)
        self.assertEqual(afternoon["flights"][0]["flight_number"], "SQ869")
        self.assertEqual(afternoon["flights"][0]["price_minor"], 187500)
        self.assertEqual(morning["flights"][0]["transport"], "browser")
        self.assertEqual(morning["coverage"], "google_browser_supplement_candidates")
        summary = json.loads(morning["raw"])
        self.assertEqual(summary["browser_resolved_count"], 2)
        self.assertEqual(summary["request_count"], 2)
        self.assertNotIn("text", summary)
        self.assertNotIn("query", summary)

    def test_no_browser_for_missing_candidates_outside_selected_conditions(self):
        jobs = [j for j in self.jobs if j["stops"] == 1]
        self.run_group(jobs)
        self.browser.assert_not_called()

    def test_wrong_currency_cannot_resolve_the_morning_fare(self):
        altered = copy.deepcopy(BOARD)
        for i in (2, 3):
            for row in altered[i][0] if isinstance(altered[i], list) else []:
                if row[0][2][0][22][:2] == ["MF", "851"]:
                    row[1][1] = "GgUaA1VTRA"  # protobuf USD instead of CNY
        self.browser.side_effect = lambda job, cancelled: GoogleBrowser.decode_reply(browser_reply(job, frame(altered)), job)
        morning = next(r for j, r in self.run_group() if j["stops"] == 0 and j["window"]["start"] == 360)
        self.assertEqual(morning["status"], "partial")
        self.assertEqual(morning["flights"], [])

    def test_party_date_route_and_cabin_must_match_the_observed_request(self):
        job = self.jobs[0]
        for field, changed in [("one_way", 1), ("cabin", 2), ("passengers", [2, 0, 0, 0]), ("passengers", [True, 0, 0, 0]), ("segments", [{"origin": ["FOC"], "destination": ["SIN"], "date": "2027-02-07"}]), ("segments", [{"origin": ["XMN"], "destination": ["SIN"], "date": "2027-02-08"}])]:
            with self.subTest(field=field):
                reply = browser_reply(job)
                reply["query"][field] = changed
                with self.assertRaisesRegex(ValueError, "监控条件不一致"):
                    GoogleBrowser.decode_reply(reply, job)

    def test_failed_supplement_preserves_prices_and_existing_history(self):
        self.browser.side_effect = ValueError("页面补价等待超时")
        results = self.run_group()
        transfer = next(r for j, r in results if j["stops"] == 1 and j["window"]["start"] == 720)
        self.assertTrue(transfer["flights"])
        job, missing = next((j, r) for j, r in results if j["stops"] == 0 and j["window"]["start"] == 360)
        self.assertIn("页面补价未完成", missing["error"])
        store = Store(Path(self.temp.name) / "test.sqlite")
        trip = store.save_trip(self.config)
        run = store.start_run(trip["id"], 1)
        store.record_observation(run["id"], job, {"status": "ok", "flights": [{"price_minor": 200000, "source": "google_flights"}]})
        store.finish_run(run["id"])
        run = store.start_run(trip["id"], 1)
        store.record_observation(run["id"], job, missing)
        store.finish_run(run["id"])
        price = next(p for p in store.detail(trip["id"])["prices"] if p["job"]["key"] == job["key"])
        self.assertIsNone(price["current"]["price_minor"])
        self.assertEqual(price["historical"]["price_minor"], 200000)
        self.assertEqual(store.notifications(), [])

    def test_browser_denial_stops_queued_queries_and_persists_cooldown(self):
        self.browser.side_effect = BrowserAccessError("Google 页面拒绝访问（HTTP 403）")
        results = self.run_group()
        self.assertTrue(any(r["flights"] for j, r in results))
        with patch.object(self.provider, "request") as request:
            denied = self.provider.search_group(self.jobs)
        request.assert_not_called()
        self.assertTrue(all(r["status"] == "failed" for j, r in denied))
        self.assertEqual(self.browser.call_count, 1)
        restarted = GoogleProvider(self.temp.name, browser=False)
        with self.assertRaises(ValueError):
            restarted.ensure_available()
        with self.assertRaises(BrowserAccessError):
            GoogleBrowser.decode_reply({"status": 429}, self.jobs[0])

    def test_cancel_between_rpc_and_supplement_starts_no_browser(self):
        checks = []
        def cancelled():
            checks.append(True)
            return len(checks) > 1
        self.assertEqual(self.run_group(cancelled=cancelled), [])
        self.browser.assert_not_called()

    def test_browser_can_recover_when_rpc_and_static_page_have_no_payload(self):
        rejected = frame(None)
        result = self.run_group(request=[rpc_reply(rejected)] * 3)
        morning = next(r for j, r in result if j["stops"] == 0 and j["window"]["start"] == 360)
        self.assertEqual(morning["flights"][0]["flight_number"], "MF851")
        self.assertEqual(morning["coverage"], "google_browser_candidates")
        self.assertEqual(self.browser.call_count, 1)

    def test_rpc_http_denial_does_not_invoke_the_browser(self):
        denied = subprocess.CompletedProcess([], 0, b"Access denied\n403", b"")
        result = self.run_group(request=[denied])
        self.browser.assert_not_called()
        self.assertTrue(all(r["status"] == "failed" for j, r in result))

    def test_updated_schedule_is_a_valid_quote_without_clearing_the_old_candidate(self):
        updated = copy.deepcopy(BOARD)
        for i in (2, 3):
            for row in updated[i][0] if isinstance(updated[i], list) else []:
                if row[0][2][0][22][:2] == ["MF", "851"]:
                    row[0][2][0][10] = [14, 10]
        self.browser.side_effect = lambda job, cancelled: GoogleBrowser.decode_reply(browser_reply(job, frame(updated)), job)
        morning = next(r for j, r in self.run_group() if j["stops"] == 0 and j["window"]["start"] == 360)
        self.assertEqual(morning["flights"][0]["arrival_time"], "14:10")
        self.assertEqual(morning["flights"][0]["price_minor"], 192600)
        self.assertEqual(morning["status"], "partial")

    def test_new_browser_baseline_is_silent_and_only_strict_new_lows_are_queued(self):
        job, observed = next((j, r) for j, r in self.run_group() if j["stops"] == 0 and j["window"]["start"] == 360)
        store = Store(Path(self.temp.name) / "test.sqlite")
        trip = store.save_trip(self.config)
        events = []
        for price in (192600, 192600, 185000, 185000):
            result = copy.deepcopy(observed)
            result["flights"][0]["price_minor"] = price
            run = store.start_run(trip["id"], 1)
            events.append(store.record_observation(run["id"], job, result))
            store.finish_run(run["id"])
        self.assertEqual([event is not None for event in events], [False, False, True, False])
        self.assertEqual(len(store.notifications()), 1)
        self.assertEqual(store.notifications()[0]["payload"]["events"][0]["quote"]["transport"], "browser")


if __name__ == "__main__":
    unittest.main()
