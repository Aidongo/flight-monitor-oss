"""Grouped Google Flights queries with final-frame parsing and local filtering."""
import json
import os
import subprocess
import threading
import time
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from .google_browser import BrowserAccessError, GoogleBrowser
from .google_codec import ENDPOINT, decode_flights, form_body, page_url, search_payload
from .model import route_key, utcnow

CABINS = {"economy": 1, "premium_economy": 2, "business": 3, "first": 4}


class GoogleAccessError(ValueError):
    pass


class GoogleProvider:
    def __init__(self, data_dir, timeout=40, request=None, clock=time.time, sleep=time.sleep, browser=None):
        self.path = Path(data_dir) / "google-status.json"
        self.timeout, self.clock, self.sleep = timeout, clock, sleep
        self.request = request or subprocess.run
        self.semaphore = threading.BoundedSemaphore(2)
        self.lock = threading.Lock()
        self.browser_lock = threading.Lock()
        self.next_start = 0
        self.browser = GoogleBrowser(data_dir, timeout) if browser is None else browser
        self.blocked_until, self.block_reason = 0, ""
        try:
            saved = json.loads(self.path.read_text())
            self.blocked_until = float(saved.get("blocked_until", 0))
            self.block_reason = str(saved.get("error", ""))
        except (OSError, ValueError, TypeError):
            pass

    @staticmethod
    def group_jobs(jobs):
        grouped = OrderedDict()
        for job in jobs:
            grouped.setdefault(route_key(job), []).append(job)
        return list(grouped.values())

    @staticmethod
    def validate_config(config):
        if config["adults"] != 1:
            raise ValueError("Google Flights 当前已验证 1 位成人的价格口径，请将成人数设为 1 后查询")

    def ensure_available(self):
        with self.lock:
            if self.clock() < self.blocked_until:
                raise GoogleAccessError(self.block_reason or "Google Flights 暂时限制查询，请稍后重试")

    def _block(self, reason):
        with self.lock:
            self.blocked_until, self.block_reason = self.clock() + 300, reason
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as handle:
                json.dump({"blocked_until": self.blocked_until, "error": reason}, handle)
            os.chmod(temporary, 0o600)
            os.replace(temporary, self.path)

    def _acquire(self, cancelled):
        while not self.semaphore.acquire(timeout=0.2):
            if cancelled and cancelled():
                return False
        try:
            while True:
                if cancelled and cancelled():
                    self.semaphore.release()
                    return False
                with self.lock:
                    now = self.clock()
                    if now < self.blocked_until:
                        raise GoogleAccessError(self.block_reason)
                    delay = max(0, self.next_start - now)
                    if delay == 0:
                        self.next_start = now + 1.0
                        return True
                self.sleep(min(delay, 0.2))
        except Exception:
            self.semaphore.release()
            raise

    def _fetch(self, url, body=None, cancelled=None):
        if not self._acquire(cancelled):
            return None
        try:
            args = ["/usr/bin/curl", "-sS", "--connect-timeout", "10", "--max-time", str(self.timeout)]
            if body is not None:
                args += ["-X", "POST", "-H", "Content-Type: application/x-www-form-urlencoded;charset=UTF-8", "--data-binary", "@-"]
            args += [url, "-w", "\n%{http_code}"]
            response = self.request(args, input=body.encode() if body is not None else None, capture_output=True, timeout=self.timeout + 5)
            text, _, code = response.stdout.decode("utf-8", errors="replace").rpartition("\n")
            if code in ("403", "429"):
                reason = f"Google Flights 拒绝或限制本次访问（HTTP {code}），已暂停请求 5 分钟"
                self._block(reason)
                raise GoogleAccessError(reason)
            if response.returncode or code != "200":
                raise ValueError(f"Google Flights 请求失败（HTTP {code or '无响应'}，curl {response.returncode}）")
            if any(marker in text.lower() for marker in ("unusual traffic", "recaptcha", "before you continue to google")) and "wrb.fr" not in text and "key: 'ds:1'" not in text:
                reason = "Google Flights 返回验证或同意页面，本次不参与价格比较；稍后重试"
                self._block(reason)
                raise GoogleAccessError(reason)
            return text
        finally:
            self.semaphore.release()

    def _query(self, job, cancelled=None):
        if job["adults"] != 1:
            self.validate_config(job)
        origin, destination = job["origin"]["airports"], job["destination"]["airports"]
        if not origin or not destination:
            raise ValueError("Google Flights 查询需要配置出发和到达机场三字码")
        cabin = CABINS[job["cabin"]]
        body = form_body(search_payload(origin, destination, job["date"], cabin=cabin))
        url = ENDPOINT + "?" + urlencode({"hl": "zh-CN", "gl": "SG", "curr": "CNY"})
        errors = []
        for attempt in range(2):
            try:
                text = self._fetch(url, body, cancelled)
                if text is None:
                    return None
                parsed = decode_flights(text, origin, destination, job["date"], cabin)
                return parsed, "rpc", attempt + 1
            except GoogleAccessError:
                raise
            except (ValueError, OSError, subprocess.TimeoutExpired) as error:
                errors.append(str(error))
        url = page_url(origin, destination, job["date"], cabin)
        try:
            text = self._fetch(url, cancelled=cancelled)
            if text is None:
                return None
            parsed = decode_flights(text, origin, destination, job["date"], cabin)
            return parsed, "page", 3
        except GoogleAccessError:
            raise
        except (ValueError, OSError, subprocess.TimeoutExpired) as error:
            raise ValueError("Google Flights 查询与备用页面均失败：" + str(error)[:200])

    def _browser_query(self, job, cancelled=None):
        self.validate_config(job)
        if not job["origin"]["airports"] or not job["destination"]["airports"]:
            raise ValueError("Google 页面补价需要机场三字码")
        while not self.browser_lock.acquire(timeout=0.2):
            if cancelled and cancelled():
                return None
        acquired = False
        try:
            # Recheck cooldown after waiting, before any queued browser can load.
            acquired = self._acquire(cancelled)
            if not acquired:
                return None
            try:
                return self.browser(job, cancelled)
            except BrowserAccessError as error:
                self._block(str(error))
                raise GoogleAccessError(str(error)) from None
        finally:
            if acquired:
                self.semaphore.release()
            self.browser_lock.release()

    @staticmethod
    def _identity(candidate):
        return tuple((leg["flight_number"], leg["origin"], leg["destination"], leg["departure"], leg["arrival"]) for leg in candidate["legs"])

    def _supplement(self, candidates, jobs, cancelled, now):
        needed = {self._identity(flight) for flight in candidates.get("unpriced_flights", []) if any(self._eligible(flight, job, now) for job in jobs)}
        if not needed or not self.browser:
            return candidates, 0
        candidates["browser_requested_count"] = len(needed)
        try:
            extra = self._browser_query(jobs[0], cancelled)
            if extra is None:
                return None, 1
            validated = {}
            for flight in extra["flights"]:
                identity = self._identity(flight)
                if any(self._eligible(flight, job, now) for job in jobs) and (identity not in validated or flight["price_minor"] < validated[identity]["price_minor"]):
                    validated[identity] = {**flight, "transport": "browser"}
            resolved = needed.intersection(validated)
            existing = {(self._identity(flight), flight["price_minor"]) for flight in candidates["flights"]}
            candidates["flights"] += [flight for identity, flight in validated.items() if (identity, flight["price_minor"]) not in existing]
            candidates["unpriced_flights"] = [flight for flight in candidates.get("unpriced_flights", []) if self._identity(flight) not in resolved]
            candidates.update({"priced_count": len(candidates["flights"]), "missing_price_count": len(candidates["unpriced_flights"]), "browser_resolved_count": len(resolved), "browser_candidate_count": extra["priced_count"], "browser_elapsed_ms": extra.get("browser_elapsed_ms")})
            if not resolved:
                candidates["browser_error"] = "Google 页面最终响应仍未覆盖这些缺价航班"
        except (ValueError, OSError, subprocess.TimeoutExpired) as error:
            # Retain previously validated RPC quotes, and report unresolved fares.
            candidates["browser_resolved_count"] = 0
            candidates["browser_error"] = str(error)[:200]
        return candidates, 1

    @staticmethod
    def _eligible(candidate, job, now):
        if candidate["stops"] != job["stops"]:
            return False
        first, last = candidate["legs"][0], candidate["legs"][-1]
        if first["origin"] not in job["origin"]["airports"] or last["destination"] not in job["destination"]["airports"]:
            return False
        departure = datetime.fromisoformat(candidate["departure"])
        if departure.date().isoformat() != job["date"]:
            return False
        minute = departure.hour * 60 + departure.minute
        return job["window"]["start"] <= minute < job["window"]["end"] and departure.replace(tzinfo=ZoneInfo(job["origin"]["timezone"])) > now

    @staticmethod
    def _quote(candidate, job, transport):
        legs = candidate["legs"]
        first, last = legs[0], legs[-1]
        return {"price_minor": candidate["price_minor"], "currency": "CNY", "currency_evidence": "google_price_token", "price_basis": "single_adult", "price_kind": "provider_quote", "source": "google_flights", "transport": candidate.get("transport", transport),
                "flight_number": "/".join(leg["flight_number"] for leg in legs), "airline": " / ".join(dict.fromkeys(str(leg["airline"]) for leg in legs)), "departure_date": first["departure"][:10], "departure_time": first["departure"][11:16], "departure_minute": int(first["departure"][11:13])*60+int(first["departure"][14:16]), "arrival_date": last["arrival"][:10], "arrival_time": last["arrival"][11:16], "origin_airport": first["origin"], "destination_airport": last["destination"], "duration_minutes": candidate["duration_minutes"], "stops": len(legs)-1, "stops_evidence": "complete_itinerary", "transfer_info": ", ".join(leg["destination"] for leg in legs[:-1]) or None, "legs": legs,
                "booking_url": page_url(job["origin"]["airports"], job["destination"]["airports"], job["date"], CABINS[job["cabin"]]), "tax_included": None, "baggage": None, "fare_rules": None}

    def search_group(self, jobs, cancelled=None):
        try:
            try:
                queried = self._query(jobs[0], cancelled)
            except GoogleAccessError:
                raise
            except (ValueError, OSError, subprocess.TimeoutExpired):
                if not self.browser:
                    raise
                parsed = self._browser_query(jobs[0], cancelled)
                queried = (parsed, "browser", 4) if parsed is not None else None
            if queried is None:
                return []
            candidates, transport, requests = queried
            now = utcnow()
            if transport != "browser":
                candidates, supplement_requests = self._supplement(candidates, jobs, cancelled, now)
                requests += supplement_requests
                if candidates is None:
                    return []
            summary = {k: v for k, v in candidates.items() if k not in ("flights", "unpriced_flights")}
            summary.update({"transport": transport, "request_count": requests, "data_source": "google_flights"})
            coverage = "google_browser_candidates" if transport == "browser" else "google_browser_supplement_candidates" if candidates.get("browser_resolved_count") else "google_rpc_candidates" if transport == "rpc" else "google_page_candidates"
            results = []
            for job in jobs:
                flights = [self._quote(flight, job, transport) for flight in candidates["flights"] if self._eligible(flight, job, now)]
                missing = sum(self._eligible(flight, job, now) for flight in candidates.get("unpriced_flights", []))
                error = f"该比较单元有 {missing} 个航班组合未返回票价" if missing else ""
                if missing and candidates.get("browser_error"):
                    error += "；页面补价未完成：" + candidates["browser_error"]
                status = "partial" if missing else "ok" if flights else "partial" if candidates.get("rejected_count") else "empty"
                if not flights and not error:
                    error = "本次 Google 候选结果未覆盖该时段或中转条件，不代表无航班"
                raw = json.dumps({**summary, "unit_missing_price_count": missing}, ensure_ascii=False)
                results.append((job, {"status": status, "flights": flights, "coverage": coverage, "error": error, "raw": raw}))
            return results
        except (ValueError, OSError, subprocess.TimeoutExpired) as error:
            return [(job, {"status": "failed", "flights": [], "coverage": "google_candidates", "error": str(error)[:500]}) for job in jobs]

    def search(self, job, cancelled=None):
        results = self.search_group([job], cancelled)
        return results[0][1] if results else None
