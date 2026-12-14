"""Offline route lifecycle tests; fixtures are never used as production prices."""
import copy
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from monitor.contracts import TripConflict
from monitor.engine import Engine
from monitor.jipiao_provider import JiPiaoProvider
from monitor.model import make_jobs, normalize_config
from monitor.quote_service import QuoteService
from monitor.route_validation import configuration_hash, route_plan
from monitor.server import make_server
from monitor.settings import Settings
from monitor.store import Store


PAYLOAD = {"title": "离线航线验证测试", "legs": [{"date": "2040-04-28", "origins": ["香港"], "destinations": ["基督城"],
            "windows": [{"start": "06:00", "end": "12:00"}], "stops": [0, 1]}]}


class FixtureAdapter(JiPiaoProvider):
    def __init__(self, root):
        super().__init__(root)
        self.calls, self.mode = [], {}
        self.hold = None

    def check_runtime(self):
        pass

    def probe(self, request, cancelled=None):
        self.calls.append(dict(request))
        if self.hold:
            while not self.hold.wait(0.01):
                if cancelled and cancelled():
                    return None
        started = datetime.now(timezone.utc)
        mode = self.mode.get((request["origin"], request["destination"]), self.mode.get(request["provider"], "ok"))
        status = mode if mode in ("needs_login", "session_unknown", "timeout", "unsupported") else "quote_received"
        batch = {"schema_version": 1, "request": request, "data_grain": "itinerary_candidates", "status": "ok",
                 "provider_status": status, "session_status": "verified", "queried_at": started.isoformat(), "finished_at": started.isoformat(),
                 "flights": [], "errors": []}
        if status != "quote_received":
            batch.update(status="failed", errors=["明确的离线失败分支"], session_status="needs_login" if mode == "needs_login" else "unknown" if mode == "session_unknown" else "verified")
            return batch
        if mode == "empty":
            batch.update(status="failed", provider_status="unknown_or_failed", errors=["空结果，原因未知"])
            return batch
        if mode == "minimum":
            batch.update(status="partial", provider_status="granularity_insufficient", data_grain="route_date_minimum",
                         route_date_minimum_candidates=[{"price_minor": 100000}], errors=["只取得全天最低价"])
            return batch
        zones = self.capabilities()["airport_timezones"]
        depart = datetime.fromisoformat(request["date"] + "T09:00").replace(tzinfo=ZoneInfo(zones[request["origin"]]))
        arrive = (depart.astimezone(timezone.utc) + timedelta(hours=5)).astimezone(ZoneInfo(zones[request["destination"]]))
        quote = {"source": "jipiao_" + request["provider"], "provider": request["provider"], "provider_label": "离线模拟",
                 "data_grain": "itinerary", "session_status": "verified", "price_minor": 500000, "price_kind": "provider_quote",
                 "price_basis": "single_adult_list_price", "currency": "CNY", "tax_included": True, "adults": 1, "cabin": "economy",
                 "departure_date": request["date"], "departure_time": "09:00", "departure_minute": 540,
                 "departure_timezone": zones[request["origin"]], "arrival_date": arrive.date().isoformat(),
                 "arrival_time": arrive.strftime("%H:%M"), "arrival_timezone": zones[request["destination"]],
                 "origin_airport": request["origin"], "destination_airport": request["destination"],
                 "flight_number": "CX101", "stops": 0, "transfer_count": 0, "stopover_count": 0, "is_direct": True,
                 "itinerary_type": "nonstop", "fetched_at": started.isoformat(),
                 "segments": [{"origin_airport": request["origin"], "destination_airport": request["destination"], "flight_no": "CX101",
                               "departure": depart.isoformat(), "arrival": arrive.isoformat(), "transport": "flight"}]}
        if mode == "stale":
            quote["fetched_at"] = (started - timedelta(days=1)).isoformat()
        if mode == "wrong_route":
            quote["destination_airport"] = "SIN"
        if mode == "wrong_auth":
            quote["session_status"] = "unknown"
        if mode == "wrong_window":
            quote["departure_minute"] = 1380
        if request["origin"] in self.capabilities()["domestic_airports"] and request["destination"] in self.capabilities()["domestic_airports"]:
            quote["tax_included"] = None
        batch["flights"] = [quote]
        return batch

    fetch = probe


class NullNotifier:
    def __init__(self):
        self.calls = []

    def send(self, payload):
        self.calls.append(payload)
        return "submitted"


class RouteValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "monitor.sqlite")
        self.adapter = FixtureAdapter(self.tmp.name)
        self.service = QuoteService(self.adapter)
        self.notifier = NullNotifier()
        self.engine = Engine(self.store, self.service, self.notifier)
        self.trip = self.store.save_trip(PAYLOAD)

    def tearDown(self):
        if self.adapter.hold:
            self.adapter.hold.set()
        self.engine.close()
        self.engine.validation_pool.shutdown(wait=True)
        self.tmp.cleanup()

    def verify(self, trip_id=None):
        selected = trip_id or self.trip["id"]
        self.engine.launch_route_validation(selected)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            state = self.store.route_validation(selected)
            if state["status"] != "running":
                return state
            time.sleep(0.01)
        self.fail("verification did not finish")

    def counts(self):
        with self.store.db() as db:
            return [db.execute("SELECT COUNT(*) FROM " + name).fetchone()[0] for name in ("observations", "best", "notifications", "runs")]

    def test_fresh_pass_persists_without_baseline_alert_or_activation(self):
        before = self.counts()
        state = self.verify()
        self.assertEqual((state["status"], state["can_enable"]), ("passed", True))
        self.assertEqual(state["results"][0]["matched_quote_count"], 1)
        self.assertEqual(len(state["results"][0]["uncovered_units"]), 1)
        self.assertEqual(state["warnings"][0]["code"], "PARTIAL_TIME_COVERAGE")
        self.assertEqual(self.store.get_trip(self.trip["id"])["status"], "paused")
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.notifier.calls, [])
        restarted = Store(self.store.path)
        restarted.configure_route_validation(self.service.capabilities_data, self.service.validation_signature)
        self.assertTrue(restarted.route_validation(self.trip["id"])["can_enable"])

    def test_unverified_preflight_cannot_start_resume_or_manual_run(self):
        domestic = {**PAYLOAD, "legs": [{**PAYLOAD["legs"][0], "origins": ["广州"], "destinations": ["福州"]}]}
        trip = self.store.save_trip(domestic)
        self.assertTrue(self.engine.preflight(trip["config"])["valid"])
        for action in (lambda: self.engine.launch(trip["id"], True), lambda: self.store.change_status(trip["id"], "active"),
                       lambda: self.store.save_trip(domestic, trip["id"], start=True), lambda: self.store.start_run(trip["id"], 1)):
            with self.assertRaises(TripConflict):
                action()
        self.assertEqual(self.counts(), [0, 0, 0, 0])

    def test_empty_minimum_login_unknown_timeout_fail_explicitly(self):
        for mode in ("empty", "minimum", "needs_login", "session_unknown", "timeout", "stale", "wrong_auth", "wrong_route"):
            with self.subTest(mode=mode):
                self.adapter.mode = {"ctrip": mode}
                state = self.verify()
                self.assertEqual((state["status"], state["can_enable"]), ("failed", False))
                self.assertTrue(state["errors"])
                self.assertIsNone(state["results"][0]["sample_quote"])
                self.assertEqual(self.counts(), [0, 0, 0, 0])

    def test_unsupported_metadata_fails_before_network(self):
        bad = copy.deepcopy(PAYLOAD)
        bad["legs"][0]["destinations"] = [{"name": "未知机场", "airports": ["ZZZ"], "timezone": "Pacific/Auckland"}]
        self.store.save_trip(bad, self.trip["id"])
        state = self.verify()
        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["errors"][0]["code"], "AIRPORT_UNKNOWN")
        self.assertEqual(self.adapter.calls, [])

    def test_timezone_and_passenger_mismatch_never_query(self):
        bad = copy.deepcopy(PAYLOAD)
        bad["adults"] = 2
        bad["legs"][0]["destinations"] = [{"name": "基督城", "airports": ["CHC"], "timezone": "Asia/Shanghai"}]
        self.store.save_trip(bad, self.trip["id"])
        state = self.verify()
        self.assertEqual(state["status"], "failed")
        self.assertEqual({e["code"] for e in state["errors"]}, {"UNSUPPORTED_CONDITION", "AIRPORT_TIMEZONE_MISMATCH"})
        self.assertEqual(self.adapter.calls, [])

    def test_same_request_merged_from_two_legs_checks_each_timezone_and_stops(self):
        payload = copy.deepcopy(PAYLOAD)
        other = copy.deepcopy(payload["legs"][0])
        other["origins"] = [{"name": "另一方向香港", "airports": ["HKG"], "timezone": "Asia/Shanghai"}]
        payload["legs"].append(other)
        trip = self.store.save_trip(payload, self.trip["id"])
        self.assertEqual(len(route_plan(trip["config"])), 1)
        state = self.verify()
        self.assertFalse(state["can_enable"])
        self.assertEqual(state["errors"][0]["code"], "AIRPORT_TIMEZONE_MISMATCH")
        self.assertEqual(state["errors"][0]["leg_index"], 1)
        self.assertEqual(self.adapter.calls, [])
        self.store.save_trip(PAYLOAD, self.trip["id"])
        self.service.capabilities_data["supported_stops"] = [0]
        state = self.verify()
        self.assertEqual(state["errors"][0]["code"], "UNSUPPORTED_STOPS")
        self.assertEqual(self.adapter.calls, [])

    def test_authorization_snapshot_is_replaced_only_after_new_set_is_built(self):
        old = {"provider": "ctrip", "origin": "HKG", "destination": "CHC", "date": "2040-04-28", "adults": 1, "cabin": "economy", "currency": "CNY"}
        new = {**old, "date": "2040-04-29"}
        self.adapter.authorize_requests([old])
        observed = []
        def requests():
            from monitor.model import canonical
            observed.append(canonical(old) in self.adapter.authorized_requests)
            yield new
            observed.append(canonical(old) in self.adapter.authorized_requests)
        self.adapter.authorize_requests(requests())
        from monitor.model import canonical
        self.assertEqual(observed, [True, True])
        self.assertNotIn(canonical(old), self.adapter.authorized_requests)
        self.assertIn(canonical(new), self.adapter.authorized_requests)

    def test_every_airport_pair_and_date_required(self):
        payload = copy.deepcopy(PAYLOAD)
        payload["legs"].append({"date": "2040-05-04", "origins": ["皇后镇"], "destinations": ["香港"], "stops": [0], "windows": [{"start": 0, "end": 1440}]})
        self.store.save_trip(payload, self.trip["id"])
        self.adapter.mode = {("ZQN", "HKG"): "empty"}
        state = self.verify()
        self.assertEqual([row["status"] for row in state["results"]], ["passed", "failed"])
        self.assertFalse(state["can_enable"])
        self.assertEqual(state["progress"], {"total": 2, "completed": 2, "current_route": None})

    def test_busy_validation_blocks_duplicate_delete_edit_and_query(self):
        self.adapter.hold = threading.Event()
        self.engine.launch_route_validation(self.trip["id"])
        for action in (lambda: self.engine.launch_route_validation(self.trip["id"]), lambda: self.store.delete_trip(self.trip["id"]),
                       lambda: self.store.save_trip(PAYLOAD, self.trip["id"]), lambda: self.store.start_run(self.trip["id"], 1)):
            with self.assertRaises(TripConflict):
                action()
        self.adapter.hold.set()

    def test_shared_quote_lock_serializes_probe_and_monitor(self):
        self.adapter.query_lock.acquire()
        self.engine.launch_route_validation(self.trip["id"])
        time.sleep(0.05)
        self.assertEqual(self.adapter.calls, [])
        self.adapter.query_lock.release()

    def test_restart_marks_running_verification_interrupted_and_retryable(self):
        job = self.store.start_route_validation(self.trip["id"])
        self.store.recover_interrupted()
        state = self.store.route_validation(self.trip["id"])
        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["errors"][0]["code"], "INTERRUPTED")
        self.assertFalse(self.store.route_validation_is_active(job))
        self.assertEqual(self.verify()["status"], "passed")

    def test_label_edit_preserves_verification_comparison_edit_invalidates(self):
        self.assertEqual(self.verify()["status"], "passed")
        rename = copy.deepcopy(PAYLOAD)
        rename.update(title="改名")
        rename["legs"][0]["label"] = "出发"
        rename["legs"][0]["windows"][0]["label"] = "清晨"
        self.store.save_trip(rename, self.trip["id"])
        self.assertTrue(self.store.route_validation(self.trip["id"])["can_enable"])
        rename["legs"][0]["date"] = "2040-04-29"
        self.store.save_trip(rename, self.trip["id"])
        self.assertEqual(self.store.route_validation(self.trip["id"])["status"], "unverified")
        with self.assertRaises(TripConflict):
            self.store.change_status(self.trip["id"], "active")

    def test_authorization_does_not_expand_other_dates_windows_or_reverse(self):
        self.verify()
        jobs = make_jobs(self.trip["config"])
        self.assertTrue(self.engine.preflight(self.trip["config"])["valid"])
        for change in ("date", "window", "reverse"):
            cfg = copy.deepcopy(self.trip["config"])
            if change == "date":
                cfg["legs"][0]["date"] = "2040-04-29"
            elif change == "window":
                cfg["legs"][0]["windows"][0].update(start=720, end=900)
            else:
                leg = cfg["legs"][0]
                leg["origins"], leg["destinations"] = leg["destinations"], leg["origins"]
            self.assertFalse(self.engine.preflight(cfg)["valid"])

    def test_domestic_primary_failure_queries_backup_serially_with_original_basis(self):
        domestic = {**PAYLOAD, "legs": [{**PAYLOAD["legs"][0], "origins": ["广州"], "destinations": ["福州"]}]}
        trip = self.store.save_trip(domestic)
        self.adapter.mode = {"ctrip": "timeout"}
        state = self.verify(trip["id"])
        self.assertEqual(state["status"], "passed")
        self.assertEqual([q["provider"] for q in self.adapter.calls], ["ctrip", "tongcheng"])
        self.assertEqual(state["results"][0]["provider"], "tongcheng")
        self.assertIsNone(state["results"][0]["sample_quote"]["tax_included"])
        self.assertIn("税费与最终订单总价尚未统一核验", state["results"][0]["warnings"][0])

    def test_source_strategy_change_invalidates_verification(self):
        self.verify()
        replacement = QuoteService(self.adapter, backup=None)
        self.store.configure_route_validation(replacement.capabilities_data, replacement.validation_signature)
        state = self.store.route_validation(self.trip["id"])
        self.assertEqual((state["status"], state["can_enable"]), ("unverified", False))
        self.assertEqual(state["errors"][0]["code"], "SOURCE_CHANGED")

    def test_compatibility_requires_a_valid_current_quote_for_every_route(self):
        domestic = {**PAYLOAD, "legs": [{**PAYLOAD["legs"][0], "origins": ["广州"], "destinations": ["福州"]}]}
        trip = self.store.save_trip(domestic)
        request = {**route_plan(trip["config"])[0]["request"], "provider": "ctrip"}
        quote = self.adapter.probe(request)["flights"][0]
        quote.pop("data_grain")
        quote.pop("segments")
        quote.update(stops_evidence="single_segment_and_rendered_direct_card", price_kind="provider_quote")
        with self.store.db(True) as db:
            key = make_jobs(trip["config"])[0]["key"]
            db.execute("INSERT INTO best VALUES(?,?,?,?,?,?)", (trip["id"], trip["revision"], key, quote["price_minor"], json.dumps(quote), quote["fetched_at"]))
        state = self.store.route_validation(trip["id"])
        self.assertEqual((state["status"], state["evidence_source"]), ("passed", "existing_verified_quotes"))
        self.assertTrue(state["historical_snapshot"])
        self.assertFalse(state["results"][0]["query_executed"])
        broken = {**quote, "session_status": "unknown"}
        with self.store.db(True) as db:
            db.execute("UPDATE best SET quote=? WHERE trip_id=?", (json.dumps(broken), trip["id"]))
        self.assertFalse(self.store.route_validation(trip["id"])["can_enable"])

    def test_matching_zero_configured_candidates_never_passes(self):
        payload = copy.deepcopy(PAYLOAD)
        payload["legs"][0]["stops"] = [1]
        self.store.save_trip(payload, self.trip["id"])
        state = self.verify()
        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["results"][0]["verified_quote_count"], 1)
        self.assertEqual(state["results"][0]["matched_quote_count"], 0)
        self.assertFalse(state["can_enable"])

    def test_active_trip_must_be_paused_before_revalidation(self):
        self.verify()
        self.store.change_status(self.trip["id"], "active")
        original = self.store.get_trip(self.trip["id"])
        with self.assertRaises(TripConflict):
            self.engine.launch_route_validation(self.trip["id"])
        updated = self.store.get_trip(self.trip["id"])
        self.assertEqual((updated["status"], updated["next_run_at"]), ("active", original["next_run_at"]))

    def test_http_returns_job_progress_and_enforces_origin_and_activation(self):
        server = make_server(self.store, Settings(self.tmp.name, self.service), self.engine, self.notifier, Path(__file__).resolve().parent.parent, 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = "http://127.0.0.1:" + str(server.server_address[1])
        def request(path, method="GET", payload=None, origin=None):
            headers = {"X-Flight-Monitor": "1", "Content-Type": "application/json"}
            if origin:
                headers["Origin"] = origin
            req = urllib.request.Request(base + path, data=json.dumps(payload).encode() if payload is not None else None, headers=headers, method=method)
            return urllib.request.urlopen(req, timeout=3)
        try:
            with request("/api/trips/validate", "POST", PAYLOAD) as response:
                preview = json.load(response)
                self.assertTrue(preview["valid"])
                self.assertTrue(preview["needs_route_validation"])
                self.assertFalse(preview["can_enable"])
            route = f"/api/trips/{self.trip['id']}/route-validation"
            with request(route) as response:
                self.assertEqual(json.load(response)["route_validation"]["status"], "unverified")
            for action in ("start", "resume", "run"):
                with self.assertRaises(urllib.error.HTTPError) as error:
                    request(f"/api/trips/{self.trip['id']}/{action}", "POST", {})
                self.assertEqual(error.exception.code, 409)
            with self.assertRaises(urllib.error.HTTPError) as error:
                request(route, "POST", {}, "https://example.com")
            self.assertEqual(error.exception.code, 403)
            with request(route, "POST", {}) as response:
                self.assertEqual(response.status, 202)
                state = json.load(response)["route_validation"]
                self.assertTrue(state["job_id"])
            self.engine.validation_pool.shutdown(wait=True)
            with request(route) as response:
                self.assertTrue(json.load(response)["route_validation"]["can_enable"])
            with request(f"/api/trips/{self.trip['id']}") as response:
                self.assertEqual(json.load(response)["route_validation"]["status"], "passed")
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
