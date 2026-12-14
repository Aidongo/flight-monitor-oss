import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from monitor.contracts import TripConflict
from monitor.model import make_jobs
from monitor.server import make_server
from monitor.store import Store


PAYLOAD = {"title": "删除验证", "legs": [{"date": "2040-02-07", "origins": ["福州"], "destinations": ["新加坡"], "stops": [0], "windows": [{"start": "06:00", "end": "12:00"}]}]}


class TripDeleteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "test.sqlite"
        self.store = Store(self.path)
        self.trip = self.store.save_trip(PAYLOAD, start=True)

    def tearDown(self):
        self.tmp.cleanup()

    def observe(self, price):
        job = make_jobs(self.trip["config"])[0]
        run = self.store.start_run(self.trip["id"], 1)
        self.store.record_observation(run["id"], job, {"status": "ok", "coverage": "recommendations", "flights": [{"price_minor": price, "currency": "CNY", "flight_number": "MF001", "departure_time": "09:00"}]})
        self.store.finish_run(run["id"])

    def test_delete_stops_monitor_hides_trip_and_preserves_all_history(self):
        self.observe(100000)
        self.observe(90000)
        before = self.store.detail(self.trip["id"])
        result = self.store.delete_trip(self.trip["id"])
        self.assertTrue(result["deleted"])
        self.assertEqual(self.store.list_trips(), [])
        self.assertEqual(self.store.due_trips(), [])
        self.assertEqual(self.store.notifications(), [])
        self.assertEqual(self.store.pending_notifications(), [])
        with self.assertRaises(ValueError):
            self.store.get_trip(self.trip["id"])
        archived = self.store.list_deleted_trips()[0]
        self.assertEqual(archived["status"], "stopped")
        self.assertIsNone(archived["next_run_at"])
        self.store.restore_trip(self.trip["id"])
        after = self.store.detail(self.trip["id"])
        self.assertEqual(after["trip"]["status"], "paused")
        self.assertEqual(after["trip"]["revision"], before["trip"]["revision"])
        self.assertEqual(after["history"], before["history"])
        self.assertEqual(after["prices"][0]["historical"]["price_minor"], 90000)
        self.assertEqual(len(after["notifications"]), len(before["notifications"]))
        self.assertEqual(after["notifications"][0]["status"], "superseded")
        self.assertEqual(self.store.pending_notifications(), [])

    def test_running_and_cancelling_queries_reject_delete_atomically(self):
        run = self.store.start_run(self.trip["id"], 1)
        with self.assertRaises(TripConflict):
            self.store.delete_trip(self.trip["id"])
        self.store.change_status(self.trip["id"], "paused")
        with self.assertRaises(TripConflict):
            self.store.delete_trip(self.trip["id"])
        self.assertEqual(self.store.list_deleted_trips(), [])
        self.store.finish_run(run["id"])
        self.store.delete_trip(self.trip["id"])

    def test_claimed_notification_blocks_delete_then_pending_is_superseded(self):
        self.observe(100000)
        self.observe(90000)
        notification = self.store.pending_notifications()[0]
        self.assertTrue(self.store.claim_notification(notification["id"]))
        with self.assertRaises(TripConflict):
            self.store.delete_trip(self.trip["id"])
        self.store.mark_notification(notification["id"], "failed", "offline failure")
        self.store.delete_trip(self.trip["id"])
        self.assertFalse(self.store.claim_notification(notification["id"]))

    def test_delete_survives_restart_and_retries_are_idempotent(self):
        first = self.store.delete_trip(self.trip["id"])
        self.assertEqual(self.store.delete_trip(self.trip["id"]), first)
        again = Store(self.path)
        self.assertEqual(again.list_trips(), [])
        self.assertEqual(again.list_deleted_trips()[0]["deleted_at"], first["deleted_at"])
        again.restore_trip(self.trip["id"])
        again.change_status(self.trip["id"], "active")
        self.assertEqual(again.restore_trip(self.trip["id"])["status"], "active")

    def test_deleted_trip_cannot_be_edited_or_started_by_stale_worker(self):
        self.store.delete_trip(self.trip["id"])
        with self.assertRaises(ValueError):
            self.store.start_run(self.trip["id"], 1)
        with self.assertRaises(ValueError):
            self.store.save_trip(PAYLOAD, self.trip["id"], start=True)
        with self.assertRaises(ValueError):
            self.store.change_status(self.trip["id"], "active")

    def test_restore_after_source_change_uses_an_independent_new_baseline(self):
        self.observe(100000)
        self.store.delete_trip(self.trip["id"])
        self.store.use_data_source("test_other_source")
        restored = self.store.restore_trip(self.trip["id"])
        self.assertEqual(restored["status"], "paused")
        self.assertEqual(restored["revision"], self.trip["revision"] + 1)
        self.assertIsNone(self.store.detail(self.trip["id"])["prices"][0]["historical"])
        self.assertEqual(self.store.detail(self.trip["id"], self.trip["revision"])["prices"][0]["historical"]["price_minor"], 100000)

    def test_delete_and_restore_http_routes_keep_origin_protection(self):
        class Settings:
            def public(self): return {}
        server = make_server(self.store, Settings(), None, None, Path(__file__).resolve().parents[1], 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        def call(path, method="GET", headers=None):
            request = Request(base + path, method=method, data=b"{}" if method != "GET" else None, headers=headers or {"X-Flight-Monitor": "1", "Content-Type": "application/json"})
            with urlopen(request) as response: return json.load(response)
        try:
            with self.assertRaises(HTTPError) as error:
                call(f"/api/trips/{self.trip['id']}", "DELETE", {"X-Flight-Monitor": "1", "Origin": "https://other.example"})
            self.assertEqual(error.exception.code, 403)
            run = self.store.start_run(self.trip["id"], 1)
            with self.assertRaises(HTTPError) as error:
                call(f"/api/trips/{self.trip['id']}", "DELETE")
            self.assertEqual(error.exception.code, 409)
            self.store.finish_run(run["id"])
            call(f"/api/trips/{self.trip['id']}", "DELETE")
            self.assertEqual(call("/api/trips/deleted")["trips"][0]["id"], self.trip["id"])
            self.assertEqual(call("/api/state")["trips"], [])
            with self.assertRaises(HTTPError) as error:
                call(f"/api/trips/{self.trip['id']}")
            self.assertEqual(error.exception.code, 404)
            self.assertEqual(call(f"/api/trips/{self.trip['id']}/restore", "POST")["trip"]["status"], "paused")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
