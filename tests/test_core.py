import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from monitor.model import make_jobs, minute, normalize_config
from monitor.store import Store


def config(title="测试"):
    return {"title": title, "legs": [{"date": "2027-02-07", "origins": ["福州", "厦门"], "destinations": ["新加坡"], "windows": [{"start": "06:00", "end": "12:00"}], "stops": [0, 1]}]}


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "test.sqlite")
        self.trip = self.store.save_trip(config())
        self.job = make_jobs(self.trip["config"], include_expired=True)[0]

    def tearDown(self):
        self.tmp.cleanup()

    def observe(self, price, status="ok"):
        run = self.store.start_run(self.trip["id"], 1)
        quote = {"price_minor": price, "currency": "CNY", "flight_number": "MF001", "departure_time": "09:00", "booking_url": "https://www.google.com/travel/flights"} if price is not None else None
        event = self.store.record_observation(run["id"], self.job, {"status": status, "flights": [quote] if quote else [], "coverage": "recommendations"})
        self.store.finish_run(run["id"])
        return event

    def test_cartesian_product_and_independent_filters(self):
        self.assertEqual(len(make_jobs(self.trip["config"], include_expired=True)), 4)
        self.assertEqual(minute("12:00"), 720)
        self.assertEqual(minute("24:00", True), 1440)
        payload = config()
        payload["legs"][0]["windows"] += [{"start": "11:00", "end": "13:00"}]
        with self.assertRaises(ValueError):
            normalize_config(payload)

    def test_history_low_and_current_price_are_separate(self):
        self.assertIsNone(self.observe(100000))
        event = self.observe(90000)
        self.assertEqual(event["previous_price_minor"], 100000)
        self.assertEqual(event["price_minor"], 90000)
        self.assertIsNone(self.observe(110000))
        self.assertIsNone(self.observe(95000))
        detail = self.store.detail(self.trip["id"])
        row = next(r for r in detail["prices"] if r["job"]["key"] == self.job["key"])
        self.assertEqual(row["current"]["price_minor"], 95000)
        self.assertEqual(row["historical"]["price_minor"], 90000)
        self.assertEqual(self.observe(85000)["previous_price_minor"], 90000)

    def test_empty_and_failed_do_not_become_zero_or_erase_history(self):
        self.observe(100000)
        self.assertIsNone(self.observe(None, "empty"))
        self.assertIsNone(self.observe(None, "failed"))
        row = self.store.detail(self.trip["id"])["prices"][0]
        self.assertIsNone(row["current"]["price_minor"])
        self.assertEqual(row["historical"]["price_minor"], 100000)

    def test_no_overlapping_runs(self):
        self.store.start_run(self.trip["id"], 4)
        with self.assertRaises(ValueError):
            self.store.start_run(self.trip["id"], 4)

    def test_enabling_monitor_during_manual_run_preserves_hourly_cadence(self):
        self.store.start_run(self.trip["id"], 4)
        next_time = self.store.get_trip(self.trip["id"])["next_run_at"]
        activated = self.store.change_status(self.trip["id"], "active")
        self.assertEqual(activated["next_run_at"], next_time)
        self.assertEqual(self.store.due_trips(), [])

    def test_title_does_not_reset_baseline_but_config_does(self):
        self.observe(100000)
        updated = self.store.save_trip(config("改名"), self.trip["id"])
        self.assertEqual(updated["revision"], 1)
        payload = config("改名")
        payload["adults"] = 2
        updated = self.store.save_trip(payload, self.trip["id"])
        self.assertEqual(updated["revision"], 2)
        self.assertTrue(all(r["historical"] is None for r in self.store.detail(self.trip["id"])["prices"]))

    def test_outbox_is_persistent_and_deduplicated(self):
        self.observe(100000)
        self.observe(90000)
        self.observe(90000)
        self.assertEqual(len(self.store.notifications()), 1)
        event = self.store.notifications()[0]
        self.store.mark_notification(event["id"], "submitted")
        self.assertEqual(self.store.pending_notifications(), [])
        reopened = Store(Path(self.tmp.name) / "test.sqlite")
        self.assertEqual(reopened.notifications()[0]["status"], "submitted")

    def test_interrupted_notification_attempt_not_repeated(self):
        self.observe(100000)
        self.observe(90000)
        event = self.store.notifications()[0]
        self.assertTrue(self.store.claim_notification(event["id"]))
        self.assertFalse(self.store.claim_notification(event["id"]))
        self.store.recover_interrupted()
        self.assertEqual(self.store.notifications()[0]["status"], "unconfirmed")
        self.assertEqual(self.store.pending_notifications(), [])

    def test_known_notification_failure_retries_after_delay(self):
        self.observe(100000)
        self.observe(90000)
        event = self.store.notifications()[0]
        self.store.claim_notification(event["id"])
        self.store.mark_notification(event["id"], "failed", "test failure")
        self.assertEqual(self.store.notifications()[0]["attempts"], 1)
        self.assertEqual(self.store.pending_notifications(), [])
        with self.store.db() as db:
            db.execute("UPDATE notifications SET next_attempt_at='2000-01-01T00:00:00+00:00'")
        self.assertEqual(len(self.store.pending_notifications()), 1)

    def test_future_date_edit_reopens_completed_trip_as_paused(self):
        self.store.change_status(self.trip["id"], "completed")
        payload = config()
        payload["legs"][0]["date"] = "2027-02-08"
        edited = self.store.save_trip(payload, self.trip["id"])
        self.assertEqual(edited["status"], "paused")
        self.assertEqual(edited["revision"], 2)

    def test_expired_outbound_does_not_expire_return(self):
        payload = config()
        payload["legs"].append({"date": "2027-02-11", "origins": ["新加坡"], "destinations": ["厦门"], "stops": [0]})
        c = normalize_config(payload)
        jobs = make_jobs(c, datetime(2027, 2, 8, tzinfo=timezone.utc))
        self.assertTrue(jobs)
        self.assertTrue(all(j["date"] == "2027-02-11" for j in jobs))


if __name__ == "__main__":
    unittest.main()
