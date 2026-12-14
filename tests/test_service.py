import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from monitor.engine import Engine
from monitor.google_provider import GoogleProvider
from monitor.notifier import NotificationUnconfirmed
from monitor.server import make_server
from monitor.settings import Settings
from monitor.store import Store


PAYLOAD = {"title": "离线测试行程", "legs": [{"date": "2040-02-07", "origins": ["福州"], "destinations": ["新加坡"], "windows": [{"start": "06:00", "end": "12:00"}], "stops": [0]}]}


class Provider:
    def __init__(self):
        self.price = 100000

    def search(self, job, cancelled=None):
        if cancelled and cancelled():
            return None
        return {"status": "ok", "coverage": "google_rpc_candidates", "flights": [{"price_minor": self.price, "currency": "CNY", "flight_number": "MF865", "departure_time": "09:40", "departure_date": job["date"], "booking_url": "https://www.google.com/travel/flights", "source": "google_flights"}]}


class Notifier:
    def __init__(self):
        self.calls = []

    def send(self, payload):
        self.calls.append(payload)
        return "submitted"


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "test.sqlite")
        self.settings = Settings(self.tmp.name)
        self.provider, self.notifier = Provider(), Notifier()
        self.engine = Engine(self.store, self.provider, self.notifier)
        root = Path(__file__).resolve().parent.parent
        self.server = make_server(self.store, self.settings, self.engine, self.notifier, root, 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:" + str(self.server.server_address[1])

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.engine.close()
        self.tmp.cleanup()

    def request(self, path, data=None, headers=None):
        h = {"Content-Type": "application/json", "X-Flight-Monitor": "1"}
        if headers is not None:
            h = headers
        req = urllib.request.Request(self.base + path, data=json.dumps(data).encode() if data is not None else None, headers=h)
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response)

    def wait_run(self, trip_id):
        deadline = time.monotonic() + 5
        while self.store.get_trip(trip_id)["running"] and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertFalse(self.store.get_trip(trip_id)["running"])

    def test_http_creation_full_cycles_and_grouped_idempotent_alerts(self):
        trip = self.request("/api/trips", PAYLOAD)["trip"]
        self.assertEqual(trip["status"], "paused")
        for price in [100000, 90000, 110000, 95000, 85000]:
            self.provider.price = price
            self.request(f"/api/trips/{trip['id']}/run", {})
            self.wait_run(trip["id"])
        detail = self.request(f"/api/trips/{trip['id']}")
        self.assertEqual(detail["prices"][0]["current"]["price_minor"], 85000)
        self.assertEqual(detail["prices"][0]["historical"]["price_minor"], 85000)
        self.assertEqual(len(detail["history"]), 5)
        self.assertEqual(len(detail["notifications"]), 2)
        self.assertEqual(len(self.notifier.calls), 2)
        self.engine.flush_notifications()
        self.assertEqual(len(self.notifier.calls), 2)

    def test_token_is_not_returned_and_cross_origin_mutations_rejected(self):
        (Path(self.tmp.name) / "secrets.json").write_text(json.dumps({"old_key":"private-test-token"}))
        state = self.request("/api/state")
        self.assertFalse(state["settings"]["requires_token"])
        self.assertEqual(state["settings"]["data_source"], "jipiao")
        self.assertNotIn("private-test-token", json.dumps(state))
        for headers in [{"Content-Type": "application/json"}, {"X-Flight-Monitor": "1", "Origin": "https://example.com"}]:
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request("/api/trips", PAYLOAD, headers)
            self.assertEqual(error.exception.code, 403)
        self.assertEqual(self.store.list_trips(), [])

    def test_google_http_queries_work_without_a_token_and_reject_unverified_adults(self):
        self.assertFalse((Path(self.tmp.name) / "secrets.json").exists())
        trip = self.request("/api/trips", PAYLOAD)["trip"]
        self.request(f"/api/trips/{trip['id']}/run", {})
        self.wait_run(trip["id"])
        self.assertEqual(self.request(f"/api/trips/{trip['id']}")["prices"][0]["current"]["price_minor"],100000)
        self.engine.provider = GoogleProvider(self.tmp.name)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request("/api/trips", {**PAYLOAD,"adults":2})
        self.assertEqual(error.exception.code,400)
        self.assertIn("1 位成人",json.load(error.exception)["error"])

    def test_http_can_read_previous_configuration(self):
        trip = self.store.save_trip(PAYLOAD)
        self.engine.launch(trip["id"], True)
        self.wait_run(trip["id"])
        updated={**PAYLOAD,"legs":[{**PAYLOAD["legs"][0],"windows":[{"start":"12:00","end":"17:00"}]}]}
        self.store.save_trip(updated,trip["id"])
        current = self.request(f"/api/trips/{trip['id']}")
        previous = self.request(f"/api/trips/{trip['id']}?revision=1")
        self.assertEqual(current["trip"]["revision"],2)
        self.assertIsNone(current["prices"][0]["historical"])
        self.assertEqual(previous["trip"]["data_source"],"jipiao")
        self.assertEqual(previous["prices"][0]["historical"]["price_minor"],100000)
        self.assertEqual([r["revision"] for r in current["revisions"]],[2,1])

    def test_http_rejects_other_sources_and_removed_settings_endpoint(self):
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request("/api/trips",{**PAYLOAD,"data_source":"legacy"})
        self.assertEqual(error.exception.code,400)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request("/api/settings",{"old_key":"unused"})
        self.assertEqual(error.exception.code,404)

    def test_ambiguous_notification_is_not_automatically_retried(self):
        class Uncertain:
            def send(self, payload):
                raise NotificationUnconfirmed("test timeout")
        trip = self.store.save_trip(PAYLOAD)
        self.engine.launch(trip["id"], True)
        self.wait_run(trip["id"])
        self.engine.notifier = Uncertain()
        self.provider.price = 90000
        self.engine.launch(trip["id"], True)
        self.wait_run(trip["id"])
        self.assertEqual(self.store.notifications()[0]["status"], "unconfirmed")
        self.assertEqual(self.store.pending_notifications(), [])


if __name__ == "__main__":
    unittest.main()
