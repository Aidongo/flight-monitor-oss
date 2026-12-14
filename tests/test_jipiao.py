"""Synthetic failure cases; flight-card schema follows the fresh 2026-10-09 probe."""
import copy
import json
import tempfile
import types
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from monitor import jipiao_bridge
from monitor.jipiao_codec import extract_ctrip, extract_tongcheng, price_minor, quote, local_datetime
from monitor.jipiao_provider import JiPiaoProvider
from monitor.model import make_jobs, normalize_config
from monitor.settings import Settings
from monitor.store import Store

REQUEST = {"provider": "ctrip", "origin": "CAN", "destination": "FOC", "date": "2040-11-01", "adults": 1, "cabin": "economy", "currency": "CNY"}


def sample():
    raw = {"ResponseStatus": {"Ack": "Success"}, "rlt": 0, "fltitem": []}
    cards = []
    for number, dep, arr, price in (("CZ3505", "08:45", "10:20", 370), ("CZ3877", "13:50", "15:25", 330), ("CZ8779", "22:00", "23:35", 290)):
        raw["fltitem"].append({"segtpe": 1, "mutilstn": [{"basinfo": {"flgno": number, "aircode": "CZ"}, "dportinfo": {"aport": "CAN"}, "aportinfo": {"aport": "FOC"},
              "dateinfo": {"ddate": "2040-11-01 " + dep, "adate": "2040-11-01 " + arr}, "fsitem": None}],
              "policyinfo": [{"tprice": price, "quantity": 9, "classinfor": [{"cgrd": 0}], "fnotelst": [{"notecnt": "经济舱"}]}]})
        cards.append({"times": [dep, arr], "price_minor": price * 100, "stops": 0, "currency_symbol": "¥", "flight_numbers": [number]})
    return raw, cards


def config():
    return normalize_config({"data_source": "jipiao", "legs": [{"date": REQUEST["date"], "origins": ["广州"], "destinations": ["福州"], "stops": [0],
          "windows": [{"start": "06:00", "end": "12:00"}, {"start": "12:00", "end": "17:00"}, {"start": "17:00", "end": "24:00"}]}]})


def envelope(request, state="quote_received"):
    now = datetime.now(timezone.utc).isoformat()
    raw, cards = sample()
    flights, _ = extract_ctrip(raw, REQUEST, cards, now)
    for f in flights:
        f.update(source="jipiao_" + request["provider"], provider=request["provider"])
    return {"schema_version": 1, "request": request, "queried_at": now, "finished_at": now, "status": "ok", "provider_status": state,
            "session_status": "verified", "flights": flights, "route_date_minimum_candidates": [], "errors": []}


class CodecTests(unittest.TestCase):
    def test_prices_finite_positive_and_not_zero_or_rounded(self):
        for value in (None, True, 0, -1, "NaN", "Infinity", 999999, "1.001"):
            self.assertIsNone(price_minor(value))
        self.assertEqual(price_minor("290.50"), 29050)

    def test_day_minimum_is_not_assigned_to_morning(self):
        raw, cards = sample()
        flights, diagnostic = extract_ctrip(raw, REQUEST, cards, datetime.now(timezone.utc).isoformat())
        self.assertEqual(len(flights), 3)
        self.assertEqual(min(f["price_minor"] for f in flights if 360 <= f["departure_minute"] < 720), 37000)
        self.assertEqual(min(f["price_minor"] for f in flights), 29000)
        self.assertTrue(all(f["tax_included"] is None for f in flights))

    def test_wrong_date_airport_cabin_no_inventory_and_unmatched_card_rejected(self):
        raw, cards = sample()
        for change in ("date", "airport", "cabin", "quantity", "card", "stop"):
            with self.subTest(change=change):
                source, display = copy.deepcopy(raw), copy.deepcopy(cards)
                first = source["fltitem"][0]
                if change == "date": first["mutilstn"][0]["dateinfo"]["ddate"] = "2040-11-02 08:45"
                if change == "airport": first["mutilstn"][0]["dportinfo"]["aport"] = "SZX"
                if change == "cabin": first["policyinfo"][0]["classinfor"][0]["cgrd"] = 2
                if change == "quantity": first["policyinfo"][0]["quantity"] = None
                if change == "card": display[0]["price_minor"] = 100
                if change == "stop": first["mutilstn"][0]["fsitem"] = [{"airport": "XMN"}]
                flights, _ = extract_ctrip(source, REQUEST, display, datetime.now(timezone.utc).isoformat())
                self.assertNotIn("CZ3505", [f["flight_number"] for f in flights])

    def test_connection_tprice_is_not_a_complete_itinerary_price(self):
        raw, cards = sample()
        raw["fltitem"][0]["segtpe"] = 2
        raw["fltitem"][0]["mutilstn"].append(copy.deepcopy(raw["fltitem"][0]["mutilstn"][0]))
        flights, _ = extract_ctrip(raw, REQUEST, cards, datetime.now(timezone.utc).isoformat())
        self.assertNotIn("CZ3505", [f["flight_number"] for f in flights])

    def test_tongcheng_daily_lp_without_valid_flight_cards_does_not_make_a_flight(self):
        data = {"success": True, "errorCode": "0", "data": {"d": "CAN", "a": "FOC", "dd": REQUEST["date"], "lp": 1, "fl": []}}
        self.assertEqual(extract_tongcheng(data, REQUEST, [], datetime.now(timezone.utc).isoformat())[0], [])
        with self.assertRaises(ValueError):
            extract_tongcheng({**data, "success": False}, REQUEST, [], "")


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.provider = JiPiaoProvider(self.temp.name, root=Path(self.temp.name) / "external")
        self.jobs = make_jobs(config(), include_expired=True)

    def tearDown(self):
        self.temp.cleanup()

    def call_child(self, change=None):
        class Child:
            returncode = 0
            def communicate(child, value, timeout):
                request = json.loads(value)
                result = envelope(request)
                if change: change(result)
                return json.dumps(result), ""
        with patch.object(self.provider, "check_runtime"), patch("monitor.jipiao_provider.subprocess.Popen", return_value=Child()) as spawn:
            result = self.provider._call(REQUEST)
        self.assertEqual(spawn.call_args.args[0][0], str(self.provider.root / ".venv/bin/python"))
        self.assertEqual(spawn.call_args.kwargs["cwd"], str(self.provider.root))
        return result

    def test_saved_session_unknown_expired_stale_zero_and_failed_payloads_are_discarded(self):
        for change in (lambda r: r.update(session_status="unknown"), lambda r: r.update(session_status="needs_login"),
                       lambda r: r.update(status="failed"), lambda r: r["flights"][0].update(fetched_at="2000-01-01T00:00:00+00:00"),
                       lambda r: r["flights"][0].update(price_minor=0)):
            result = self.call_child(change)
            if result["session_status"] != "verified" or result["status"] == "failed":
                self.assertEqual(result["flights"], [])
            self.assertNotIn(0, [f["price_minor"] for f in result["flights"]])
            self.assertNotIn("2000-01-01T00:00:00+00:00", [f["fetched_at"] for f in result["flights"]])

    def test_successful_bridge_and_independent_time_windows(self):
        result = self.call_child()
        self.assertEqual(len(result["flights"]), 3)
        with patch.object(self.provider, "_call", side_effect=lambda request, cancelled=None: envelope(request)):
            rows = self.provider.search_group(self.jobs)
        self.assertEqual([min(f["price_minor"] for f in r["flights"]) for _, r in rows], [37000, 33000, 29000])

    def test_already_departed_candidates_not_monitored_even_inside_current_window(self):
        def fetch(request, cancelled=None):
            result = envelope(request)
            for f in result["flights"]:
                f["departure_date"] = "2000-01-01"
                f["arrival_date"] = "2000-01-01"
            return result
        with patch.object(self.provider, "_call", side_effect=fetch):
            rows = self.provider.search_group(self.jobs)
        self.assertTrue(all(not result["flights"] for _, result in rows))

    def test_saved_runtime_root_used_without_copying_login_profiles(self):
        saved = Path(self.temp.name) / "existing-project"
        (Path(self.temp.name) / "jipiao-source.json").write_text(json.dumps({"root": str(saved)}))
        with patch.dict("os.environ", {"JIPIAO_ROOT": ""}):
            provider = JiPiaoProvider(self.temp.name)
        self.assertEqual(provider.root, saved.resolve())
        self.assertFalse((Path(self.temp.name) / "user_data").exists())

    def test_primary_failed_backup_recovers_without_reporting_recovered_failure(self):
        def fetch(request, cancelled=None):
            if request["provider"] == "tongcheng": return envelope(request)
            return {"request": request, "status": "failed", "provider_status": "timeout", "session_status": "unknown", "flights": [], "errors": ["超时"]}
        with patch.object(self.provider, "_call", side_effect=fetch):
            rows = self.provider.search_group(self.jobs)
        self.assertTrue(all(r["status"] == "ok" and r["flights"] and not r["error"] for _, r in rows))
        self.assertTrue(all(r["provider_routing"]["switched"] and r["provider_routing"]["switch_reason"]=="携程查询超时" for _, r in rows))

    def test_only_route_minimum_or_empty_never_writes_best_or_notifies(self):
        store = Store(Path(self.temp.name) / "test.sqlite")
        trip = store.save_trip(config())
        jobs = make_jobs(trip["config"], include_expired=True)
        for state in ("granularity_insufficient", "unknown_or_failed", "needs_login"):
            def fetch(request, cancelled=None):
                return {"request": request, "status": "partial" if state == "granularity_insufficient" else "needs_login" if state == "needs_login" else "failed", "provider_status": state,
                        "session_status": "needs_login" if state == "needs_login" else "verified", "flights": [], "errors": [state],
                        "route_date_minimum_candidates": [{"price_minor": 29000}] if state == "granularity_insufficient" else []}
            with patch.object(self.provider, "_call", side_effect=fetch): rows = self.provider.search_group(jobs)
            run = store.start_run(trip["id"], len(jobs))
            for job, result in rows: store.record_observation(run["id"], job, result)
            store.finish_run(run["id"])
            self.assertTrue(all(r["historical"] is None and r["current"]["price_minor"] is None for r in store.detail(trip["id"])["prices"]))
        self.assertEqual(store.notifications(), [])

    def test_international_and_other_cabins_explicitly_unsupported_without_calling_source(self):
        for change in ({"cabin": "business"}, {"adults": 2}, {"destination": {"name": "新加坡", "airports": ["SIN"], "timezone": "Asia/Singapore"}}):
            with patch.object(self.provider, "_call") as fetch:
                rows = self.provider.search_group([{**self.jobs[0], **change}])
            fetch.assert_not_called()
            self.assertEqual(rows[0][1]["status"], "unsupported")
            self.assertEqual(rows[0][1]["flights"], [])

    def test_migration_preserves_google_history_status_and_silent_new_baseline(self):
        store = Store(Path(self.temp.name) / "migration.sqlite", "google_flights")
        trip = store.save_trip(config())
        oldjob = make_jobs(trip["config"], include_expired=True)[0]
        run = store.start_run(trip["id"], 1)
        store.record_observation(run["id"], oldjob, {"status": "ok", "flights": [{"source": "google_flights", "price_minor": 50000}]})
        store.finish_run(run["id"])
        store.change_status(trip["id"], "active")
        self.assertEqual(store.use_data_source("jipiao"), 1)
        self.assertEqual(store.use_data_source("jipiao"), 0)
        current = store.get_trip(trip["id"])
        self.assertEqual(current["status"], "active")
        self.assertEqual(current["revision"], 2)
        self.assertEqual(store.detail(trip["id"], 1)["prices"][0]["historical"]["price_minor"], 50000)
        newjob = make_jobs(current["config"], include_expired=True)[0]
        run = store.start_run(trip["id"], 1)
        self.assertIsNone(store.record_observation(run["id"], newjob, {"status": "ok", "flights": [{"source": "jipiao_ctrip", "price_minor": 37000}]}))
        store.finish_run(run["id"])
        self.assertEqual(store.notifications(), [])


class LoginGateTests(unittest.TestCase):
    def test_expired_or_unknown_login_stops_fetch_before_any_quote_navigation(self):
        for text in ("登录/注册 全部订单", "网络错误"):
            with self.subTest(text=text), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / "user_data/ctrip/Default").mkdir(parents=True)
                visits = []
                class Page:
                    url = "https://m.ctrip.com/webapp/myctrip/"
                    def goto(self, url, **kwargs): visits.append(url)
                    def get_by_text(self, *args, **kwargs): return self
                    @property
                    def first(self): return self
                    def wait_for(self, **kwargs): pass
                    def locator(self, *args): return self
                    def inner_text(self, **kwargs): return text
                    def close(self): pass
                class Crawler:
                    name = "ctrip"
                    CITY_NAME = {"CAN": "广州", "FOC": "福州"}
                    def __init__(self, *args): pass
                    @contextmanager
                    def browser(self, **kwargs): yield object()
                    def new_page(self, context): return Page()
                    def attach_xhr_collector(self, *args): return []
                    def safe_fetch(self, *args):
                        try:
                            with self.browser(): visits.append("QUOTE_FETCH")
                        except RuntimeError: pass
                        return []
                    def safe_fetch_details(self,*args):
                        self.safe_fetch(*args)
                        return {"searches":[],"route_date_minimum_candidates":[]}
                module = types.ModuleType("crawlers")
                module.REGISTRY = {"ctrip": Crawler}
                with patch.dict("sys.modules", {"crawlers": module}), patch("monitor.jipiao_bridge.os.chdir"):
                    result = jipiao_bridge.fetch(root, REQUEST)
                self.assertNotIn("QUOTE_FETCH", visits)
                self.assertEqual(result["flights"], [])
                self.assertEqual(result["route_date_minimum_candidates"], [])
                self.assertIn(result["provider_status"], ("needs_login", "session_unknown"))

    def test_profile_busy_does_not_fetch_or_delete_profile(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            profile = root / "user_data/ctrip/Default"
            profile.mkdir(parents=True)
            crawler = types.SimpleNamespace(CITY_NAME={"CAN": "广州", "FOC": "福州"})
            instance = types.SimpleNamespace(browser=lambda: None, attach_xhr_collector=lambda: None, safe_fetch=lambda *args: self.fail("busy profile queried"))
            module = types.ModuleType("crawlers")
            module.REGISTRY = {"ctrip": lambda *args: instance}
            module.REGISTRY["ctrip"].CITY_NAME = crawler.CITY_NAME
            with patch.dict("sys.modules", {"crawlers": module}), patch("monitor.jipiao_bridge.os.chdir"), patch("monitor.jipiao_bridge.fcntl.flock", side_effect=BlockingIOError), patch("monitor.jipiao_bridge.time.monotonic", side_effect=[0, 41]):
                result = jipiao_bridge.fetch(root, REQUEST)
            self.assertEqual(result["provider_status"], "profile_busy")
            self.assertTrue(profile.is_dir())


if __name__ == "__main__":
    unittest.main()
