"""Offline contracts, compatibility, truthful coverage and configuration workflows."""
import copy
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from monitor import provider_registry
from monitor.engine import Engine
from monitor.model import make_jobs, normalize_config
from monitor.notifier import MacNotifier
from monitor.provider_registry import register_adapter, create_quote_service
from monitor.quote_service import QuoteService
from monitor.repository_factory import create_store
from monitor.server import make_server
from monitor.settings import Settings
from monitor.store import Store


def payload():
    return {"title": "契约验证", "legs": [{"date": "2040-02-07", "origins": ["福州"], "destinations": ["新加坡"],
            "stops": [0], "windows": [{"label": "早班", "start": "06:30", "end": "10:00"}, {"label": "午后", "start": "14:00", "end": "16:30"}]}]}


class FixtureAdapter:
    """Synthetic API adapter: no browser, file snapshot or network fetch."""
    adapter_id, label = "fixture_api", "契约测试 API"

    def __init__(self):
        self.price = 100000
        self.change = None

    def capabilities(self):
        return {"auth_mode": "api", "data_grain": "itinerary", "supported_adults": [1],
                "supported_cabins": ["economy"], "supported_stops": [0], "supported_currencies": ["CNY"],
                "price_basis": "single_adult_list_price", "primary_provider": "fixture_channel",
                "channels": {"fixture_channel": {"label": "测试渠道", "route_scope": "any"}}}

    def check_runtime(self): pass
    def health(self): return {}

    def fetch(self, request, cancelled=None):
        fetched = datetime.now(timezone.utc).isoformat()
        quote = {"data_grain": "itinerary", "source": "fixture_channel", "provider": request["provider"],
                 "provider_label": "测试渠道", "price_minor": self.price, "currency": "CNY",
                 "price_basis": "single_adult_list_price", "tax_included": True, "adults": 1, "cabin": "economy",
                 "fetched_at": fetched, "departure_date": request["date"], "departure_time": "09:00",
                 "arrival_date": request["date"], "arrival_time": "13:00", "departure_timezone": "Asia/Shanghai",
                 "arrival_timezone": "Asia/Singapore", "departure_minute": 540,
                 "origin_airport": request["origin"], "destination_airport": request["destination"],
                 "flight_number": "MF865", "stops": 0, "transfer_count": 0, "stopover_count": 0,
                 "itinerary_type": "nonstop", "is_direct": True,
                 "segments": [{"origin_airport": request["origin"], "destination_airport": request["destination"],
                               "flight_no": "MF865", "departure": request["date"] + "T09:00+08:00",
                               "arrival": request["date"] + "T13:00+08:00"}]}
        result = {"schema_version": 1, "request": request, "auth_status": "verified",
                  "data_grain": "itinerary_candidates", "status": "ok", "provider_status": "quote_received",
                  "queried_at": fetched, "flights": [quote]}
        if self.change:
            self.change(result)
        return result


class SilentNotifier:
    def send(self, payload): return "submitted"


class OptimizationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.adapter = FixtureAdapter()
        self.service = QuoteService(self.adapter)
        self.store = create_store(self.temp.name, self.service.source_id)
        self.trip = self.store.save_trip(payload())
        self.jobs = make_jobs(self.trip["config"], include_expired=True)

    def tearDown(self): self.temp.cleanup()

    def observe(self):
        run = self.store.start_run(self.trip["id"], len(self.jobs))
        for job, result in self.service.search_group(self.jobs):
            self.store.record_observation(run["id"], job, result)
        self.store.finish_run(run["id"])
        return run

    def test_third_adapter_reuses_engine_repository_and_silent_first_baseline(self):
        with patch.dict(provider_registry._FACTORIES):
            register_adapter("fixture_api", lambda data, options: self.adapter)
            Path(self.temp.name, "provider-config.json").write_text(json.dumps({"adapter": "fixture_api"}))
            service = create_quote_service(self.temp.name)
            self.assertEqual(service.source_id, "fixture_api")
            engine = Engine(self.store, service, SilentNotifier())
            try:
                engine.launch(self.trip["id"], manual=True)
                engine.trip_pool.shutdown(wait=True)
                self.assertEqual(self.store.get_trip(self.trip["id"])["latest_run"]["quote_count"], 1)
                self.assertEqual(self.store.notifications(), [])
                self.assertEqual(Settings(self.temp.name, service).public()["channels"]["fixture_channel"]["label"], "测试渠道")
            finally:
                engine.close()

    def test_grain_auth_stale_currency_and_unknown_stop_do_not_enter_comparison(self):
        changes = [
            lambda r: r.update(data_grain="route_date_minimum"),
            lambda r: r.update(auth_status="unknown"),
            lambda r: r["flights"][0].update(fetched_at="2000-01-01T00:00:00+00:00"),
            lambda r: r["flights"][0].update(currency="USD"),
            lambda r: r["flights"][0].update(transfer_count=None),
            lambda r: r["flights"][0].update(stopover_count=None),
        ]
        self.observe()
        for change in changes:
            with self.subTest(change=change):
                self.adapter.change = change
                self.observe()
                row = self.store.detail(self.trip["id"])["prices"][0]
                self.assertIsNone(row["current"]["price_minor"])
                self.assertEqual(row["historical"]["price_minor"], 100000)
        self.assertEqual(self.store.notifications(), [])

    def test_coverage_counts_separate_processed_quote_pending_and_uncovered(self):
        self.observe()
        trip = self.store.get_trip(self.trip["id"])
        self.assertEqual(trip["latest_run"]["processed_count"], 2)
        self.assertEqual(trip["latest_run"]["quote_count"], 1)
        self.assertEqual(trip["latest_run"]["uncovered_count"], 1)
        self.assertEqual(trip["summary"]["leg_prices"][0]["current_min_price_minor"], 100000)

    def test_cosmetic_window_name_preserves_revision_best_cadence_and_state(self):
        self.observe()
        old = self.store.change_status(self.trip["id"], "active")
        edited = payload()
        edited["legs"][0]["windows"][0]["label"] = "出发前的早班"
        updated = self.store.save_trip(edited, self.trip["id"])
        self.assertEqual(updated["revision"], 1)
        self.assertEqual(updated["status"], "active")
        self.assertEqual(updated["next_run_at"], old["next_run_at"])
        self.assertEqual(self.store.detail(self.trip["id"])["prices"][0]["historical"]["price_minor"], 100000)
        self.assertFalse(self.store.preview_change(updated["config"], self.trip["id"])["new_baseline"])

    def test_actual_window_change_creates_new_baseline_with_atomic_activation(self):
        self.observe()
        edited = payload()
        edited["legs"][0]["windows"][0]["end"] = "11:00"
        updated = self.store.save_trip(edited, self.trip["id"], start=True)
        self.assertEqual((updated["revision"], updated["status"]), (2, "active"))
        self.assertIsNone(updated["last_run_at"])
        self.assertIsNone(self.store.detail(self.trip["id"])["prices"][0]["historical"])
        self.assertEqual(self.store.detail(self.trip["id"], 1)["prices"][0]["historical"]["price_minor"], 100000)

    def test_price_basis_change_does_not_create_a_false_low(self):
        self.observe()
        run = self.store.start_run(self.trip["id"], 1)
        result = self.service.search(self.jobs[0])
        result["flights"][0].update(price_minor=10000, tax_included=None)
        self.store.record_observation(run["id"], self.jobs[0], result)
        self.store.finish_run(run["id"])
        row = self.store.detail(self.trip["id"])["prices"][0]
        self.assertIsNone(row["current"]["price_minor"])
        self.assertEqual(row["historical"]["price_minor"], 100000)
        self.assertEqual(self.store.notifications(), [])

    def test_history_pagination_notification_revision_and_series_gaps(self):
        self.observe()
        self.adapter.price = 95000
        self.observe()
        self.adapter.change = lambda r: r.update(status="failed")
        self.observe()
        page = self.store.history_page(self.trip["id"], page=2, page_size=1)
        self.assertEqual(page["total"], 3)
        self.assertEqual(len(page["rounds"]), 1)
        points = self.store.price_series(self.trip["id"], self.jobs[0]["key"])["points"]
        self.assertEqual([p["price_minor"] for p in points], [100000, 95000, None])
        edited = payload()
        edited["legs"][0]["date"] = "2040-02-08"
        self.store.save_trip(edited, self.trip["id"])
        self.assertEqual(self.store.notification_page(self.trip["id"])["total"], 0)
        all_records = self.store.notification_page(self.trip["id"], scope="all")
        self.assertEqual(all_records["total"], 1)
        self.assertEqual(all_records["items"][0]["revision"], 1)
        self.assertEqual(all_records["items"][0]["data_source"], "fixture_api")

    def test_local_day_history_boundaries_are_utc_correct(self):
        first = self.observe()
        with self.store.db() as db:
            db.execute("UPDATE runs SET started_at='2030-01-01T17:00:00+00:00' WHERE id=?", (first["id"],))
        self.assertEqual(self.store.history_page(self.trip["id"], date_from="2030-01-02", date_to="2030-01-02")["total"], 1)
        self.assertEqual(self.store.history_page(self.trip["id"], date_from="2030-01-01", date_to="2030-01-01")["total"], 0)

    def test_notify_uses_quote_channel_and_verified_tax_basis(self):
        self.observe()
        self.adapter.price = 90000
        self.observe()
        record = self.store.notifications()[0]["payload"]
        with patch("monitor.notifier.sys.platform", "darwin"), patch("monitor.notifier.subprocess.run") as run:
            run.return_value.returncode = 0
            self.assertEqual(MacNotifier().send(record), "submitted")
        text = run.call_args.kwargs["input"]
        self.assertIn("测试渠道", text)
        self.assertIn("含税候选价", text)
        self.assertNotIn("税费未确认", text)


class ApiWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.adapter = FixtureAdapter()
        self.provider = QuoteService(self.adapter)
        self.store = create_store(self.temp.name, self.provider.source_id)
        self.engine = Engine(self.store, self.provider, SilentNotifier())
        self.server = make_server(self.store, Settings(self.temp.name, self.provider), self.engine, SilentNotifier(), Path(__file__).resolve().parent.parent, 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = "http://127.0.0.1:" + str(self.server.server_address[1])

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.engine.close()
        self.temp.cleanup()

    def post(self, path, data):
        request = urllib.request.Request(self.url + path, data=json.dumps(data).encode(), headers={"Content-Type": "application/json", "X-Flight-Monitor": "1"})
        with urllib.request.urlopen(request) as response:
            return json.load(response)

    def test_save_and_start_capability_failure_leaves_no_partial_trip(self):
        invalid = payload()
        invalid.update(cabin="business", start=True)
        preview = self.post("/api/trips/validate", invalid)
        self.assertFalse(preview["valid"])
        with self.assertRaises(urllib.error.HTTPError):
            self.post("/api/trips", invalid)
        self.assertEqual(self.store.list_trips(), [])
        created = self.post("/api/trips", {**payload(), "start": True})["trip"]
        self.assertEqual((created["status"], created["revision"]), ("active", 1))
        self.assertEqual(created["summary"]["historical_count"], 0)

    def test_edit_preview_distinguishes_labels_from_real_configuration(self):
        trip = self.post("/api/trips", payload())["trip"]
        edited = copy.deepcopy(payload())
        edited["trip_id"] = trip["id"]
        edited["legs"][0]["windows"][0]["label"] = "改名"
        change = self.post("/api/trips/validate", edited)["change"]
        self.assertTrue(change["changes_labels"])
        self.assertFalse(change["new_baseline"])
        edited["legs"][0]["windows"][0]["end"] = "11:00"
        change = self.post("/api/trips/validate", edited)["change"]
        self.assertTrue(change["new_baseline"])
