"""JiPiao quote dependency; original monitor jobs, scheduling and alerts stay intact."""
import json
import os
import signal
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from .jipiao_codec import DOMESTIC_AIRPORTS, AIRPORT_TIMEZONES, BACKUP_PROVIDER, COVERAGE, INTERNATIONAL_COVERAGE, INTERNATIONAL_ROUTES, PLATFORMS, PRIMARY_PROVIDER, PRICE_BASIS, PROBE_AIRPORTS, REASON_LABELS, SUPPORTED_AIRPORTS, local_datetime, supported_route, valid_live_quote
from .model import canonical, route_key

DEFAULT_ROOT = Path(__file__).resolve().parent.parent / "vendor" / "JiPiao"


class JiPiaoProvider:
    adapter_id = "jipiao"
    label = "JiPiao"

    def __init__(self, data_dir, root=None, timeout_seconds=160):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        try:
            saved_root = json.loads((self.data_dir / "jipiao-source.json").read_text()).get("root")
        except (OSError, ValueError, AttributeError):
            saved_root = None
        self.root = Path(root or os.environ.get("JIPIAO_ROOT") or saved_root or DEFAULT_ROOT).resolve()
        self.python = self.root / ".venv" / "bin" / "python"
        self.bridge = Path(__file__).with_name("jipiao_bridge.py")
        self.timeout_seconds = timeout_seconds
        self.status_lock = threading.Lock()
        # Shared by all route/trip workers using this provider instance.
        # The existing child process locks still protect external profile users.
        self.query_lock = threading.Lock()
        self.authorized_requests = set()

    def check_runtime(self):
        if not self.python.is_file() or not self.bridge.is_file() or any(not (self.root / path).is_file() for path in ("main.py", "crawlers/base.py", "crawlers/ctrip.py", "crawlers/tongcheng.py", "core/flight_details.py", "core/page_cards.py", "core/international_flights.py")):
            raise ValueError("JiPiao 项目或 .venv Python 不可用，请按 docs/jipiao-setup.md 安装，或设置 JIPIAO_ROOT 指向已有项目")

    @staticmethod
    def validate_config(config):
        if config.get("data_source") != "jipiao":
            raise ValueError("当前实时询价使用 JiPiao；其他来源只保留历史记录")
        # Keep existing configurations intact. Unsupported units are recorded
        # explicitly each round instead of being rewritten or mispriced.

    @staticmethod
    def group_jobs(jobs):
        groups = {}
        for job in jobs:
            groups.setdefault(route_key(job), []).append(job)
        return list(groups.values())

    @staticmethod
    def unsupported_reason(job):
        if job.get("adults") != 1:
            return "JiPiao 当前仅验证 1 位成人的单程候选价，不支持该人数"
        if job.get("cabin") != "economy" or job.get("currency") != "CNY":
            return "JiPiao 当前仅验证经济舱、人民币列表候选价"
        if job.get("stops") not in (0,1):
            return "当前仅比较无经停直飞或一次换乘，其他类型单独过滤"
        codes = job["origin"].get("airports", []) + job["destination"].get("airports", [])
        if not codes or not any(supported_route(a,b) for a in job["origin"].get("airports",[]) for b in job["destination"].get("airports",[])):
            return "JiPiao 国际入口当前仅接入福州／厦门与新加坡往返；此航线或城市代码尚未验证，未采用匿名或其他来源"
        for side in ("origin","destination"):
            if any(AIRPORT_TIMEZONES.get(c)!=job[side].get("timezone") for c in job[side]["airports"] if c in SUPPORTED_AIRPORTS):
                return "行程时区与已验证的机场当地时区不符，未采用报价"
        return None

    @staticmethod
    def unsupported_result(reason):
        return {"status": "unsupported", "provider_status": "unsupported", "session_status": "not_checked", "coverage": "unsupported", "flights": [], "route_date_minimum_candidates": [], "error": reason}

    def _publish(self, result):
        provider = result.get("request", {}).get("provider")
        if provider not in PLATFORMS:
            return
        public = {key: result.get(key) for key in ("request", "queried_at", "finished_at", "session_status", "session_checks", "provider_status", "errors")}
        public["diagnostics"]={k:result.get("diagnostics",{}).get(k) for k in ("candidate_count","itinerary_counts","accepted_counts","filtered_counts","unverified_counts","source_entry")}
        with self.status_lock:
            path = self.data_dir / "jipiao-status.json"
            try:
                values = json.loads(path.read_text())
            except (OSError, ValueError):
                values = {}
            previous = values.get(provider, {})
            if (public.get("queried_at") or "") < (previous.get("queried_at") or ""):
                return
            values[provider] = public
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(values, ensure_ascii=False))
            os.chmod(temp, 0o600)
            temp.replace(path)

    @staticmethod
    def _stop_process(process):
        if process.poll() is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            process.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate()

    def _call(self, request, cancelled=None, route_authorized=False):
        if cancelled and cancelled():
            return None
        start = datetime.now(timezone.utc)
        failure = {"schema_version": 1, "request": request, "queried_at": start.isoformat(), "session_status": "unknown", "status": "failed", "provider_status": "unknown_or_failed", "flights": [], "route_date_minimum_candidates": []}
        process = None
        try:
            self.check_runtime()
            environment = {**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", "TZ": "Asia/Shanghai"}
            command = [str(self.python), str(self.bridge), "--root", str(self.root)]
            if route_authorized:
                command.append("--route-authorized")
            process = subprocess.Popen(command, cwd=str(self.root), env=environment,
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
            deadline, sent = time.monotonic() + self.timeout_seconds, False
            while True:
                if cancelled and cancelled():
                    self._stop_process(process)
                    return None
                if time.monotonic() >= deadline:
                    self._stop_process(process)
                    result = {**failure, "provider_status": "timeout", "errors": ["JiPiao 调用超时，未采用旧文件或匿名报价"]}
                    break
                try:
                    payload = None if sent else json.dumps(request, ensure_ascii=False)
                    sent = True
                    stdout, _ = process.communicate(payload, timeout=0.25)
                    if process.returncode != 0 or len(stdout) > 2000000:
                        raise ValueError("JiPiao child failed or output limit exceeded")
                    result = json.loads(stdout)
                    if not isinstance(result, dict) or result.get("schema_version") != 1 or result.get("request") != request:
                        raise ValueError("JiPiao bridge response mismatch")
                    now = datetime.now(timezone.utc)
                    status = result.get("provider_status")
                    may_quote = status == "quote_received" and result.get("status") in ("ok", "partial") and result.get("session_status") == "verified"
                    source_flights = result.get("flights", [])
                    if not isinstance(source_flights, list):
                        raise ValueError("invalid flight list")
                    flights = [q for q in source_flights if may_quote and valid_live_quote(q, request, result.get("session_status"), start, now)]
                    result["flights"] = flights
                    minima = result.get("route_date_minimum_candidates", [])
                    if not isinstance(minima, list):
                        minima = []
                    result["route_date_minimum_candidates"] = [q for q in minima if self._valid_minimum(q, request, result, start, now)]
                    if source_flights and len(flights) != len(source_flights):
                        result.update(status="partial" if flights else "failed", provider_status="quote_received" if flights else "invalid_response")
                        result["errors"] = ["部分报价的登录态、时间、粒度或请求条件未通过校验，已丢弃"]
                    break
                except subprocess.TimeoutExpired:
                    continue
        except (OSError, ValueError, TypeError, KeyError):
            result = {**failure, "provider_status": "bridge_error", "errors": ["JiPiao Python 入口不可用或返回格式异常；没有改用其他报价来源"]}
            if process is not None:
                self._stop_process(process)
        result.setdefault("finished_at", datetime.now(timezone.utc).isoformat())
        self._publish(result)
        return result

    @staticmethod
    def _valid_minimum(value, request, envelope, start, now):
        if not isinstance(value, dict) or envelope.get("session_status") != "verified" or envelope.get("status") not in ("ok", "partial"):
            return False
        if type(value.get("price_minor")) is not int or not 0 < value["price_minor"] <= 5000000 or value.get("currency") != "CNY" or value.get("coverage") != "route_date_minimum_candidates":
            return False
        if any(value.get(k) != request[v] for k, v in (("provider", "provider"), ("origin", "origin"), ("destination", "destination"), ("date", "date"))):
            return False
        try:
            fetched = datetime.fromisoformat(value["fetched_at"])
            # Source records have second precision; do not accept historical files.
            return fetched.tzinfo is not None and start.timestamp() - 1 <= fetched.timestamp() <= now.timestamp()
        except (KeyError, TypeError, ValueError):
            return False

    def capabilities(self):
        common = {"supported_adults": [1], "supported_cabins": ["economy"], "supported_stops": [0, 1],
                  "domestic_airports": sorted(DOMESTIC_AIRPORTS), "data_grain": "itinerary"}
        return {"adapter_id": self.adapter_id, "adapter_label": self.label, "auth_mode": "saved_login",
                "data_grain": "itinerary", "route_validation_required": True, "validation_version": 2,
                "probe_airports": sorted(PROBE_AIRPORTS), "probe_channels": ["ctrip", "tongcheng"],
                "probe_route_scopes": {"ctrip": "known_airports", "tongcheng": "domestic"},
                "supported_adults": [1], "supported_cabins": ["economy"],
                "supported_stops": [0, 1], "supported_currencies": ["CNY"], "price_basis": PRICE_BASIS,
                "domestic_airports": sorted(DOMESTIC_AIRPORTS), "supported_airports": sorted(SUPPORTED_AIRPORTS),
                "airport_timezones": AIRPORT_TIMEZONES, "international_routes": [list(p) for p in sorted(INTERNATIONAL_ROUTES)],
                "coverage": COVERAGE, "international_coverage": INTERNATIONAL_COVERAGE, "reason_labels": REASON_LABELS,
                "primary_provider": PRIMARY_PROVIDER, "backup_provider": BACKUP_PROVIDER,
                "channels": {"ctrip": {**common, "id": "ctrip", "label": "携程", "international_routes": [list(p) for p in sorted(INTERNATIONAL_ROUTES)],
                                         "capability_description": "国内航班候选；基础国际范围为福州／厦门与新加坡往返，目录内其他机场须先按当前配置验证通过；限 1 位成人、经济舱、人民币",
                                         "login_hint": "在 JiPiao 原携程浏览器完成登录后，查询一次验证；不会使用匿名报价。",
                                         "booking_domains": ["m.ctrip.com"], "booking_paths": ["/html5/flight/"]},
                             "tongcheng": {**common, "id": "tongcheng", "label": "同程", "international_routes": [],
                                           "capability_description": "国内直飞／已校验中转候选，1 位成人、经济舱；国际尚未启用",
                                           "login_hint": "在 JiPiao 原同程浏览器完成登录后，查询一次验证；保留原登录目录。",
                                           "booking_domains": ["m.ly.com"], "booking_paths": ["/ft/touch/"],
                                           "international_limit": "国际候选尚未通过页面展示价校验"}}}

    def health(self):
        try:
            return json.loads((self.data_dir / "jipiao-status.json").read_text())
        except (OSError, ValueError, TypeError):
            return {}

    def authorize_requests(self, requests):
        # Readers keep using the previous immutable snapshot while this is built.
        self.authorized_requests = {canonical(request) for request in requests}

    def probe(self, request, cancelled=None):
        return self._fetch(request, cancelled, route_authorized=True)

    def fetch(self, request, cancelled=None):
        authorized = canonical(request) in self.authorized_requests
        return self._fetch(request, cancelled, route_authorized=authorized)

    def _fetch(self, request, cancelled=None, route_authorized=False):
        result = self._call(request, cancelled, route_authorized=True) if route_authorized else self._call(request, cancelled)
        if result is None:
            return None
        result = dict(result)
        result.setdefault("schema_version", 1)
        result["data_grain"] = "itinerary_candidates"
        quotes = []
        for original in result.get("flights", []):
            q = dict(original)
            q.update(data_grain="itinerary", provider_label=self.capabilities()["channels"][request["provider"]]["label"])
            if q.get("stops") == 0 and not q.get("structure_source"):
                # Legacy direct projection was already proven by the host gate.
                q.update(transfer_count=0, stopover_count=0, is_direct=True, itinerary_type="nonstop")
            segments = q.get("segments")
            if not segments and q.get("stops") == 0:
                segments = [{"origin_airport": q["origin_airport"], "destination_airport": q["destination_airport"],
                             "flight_no": q["flight_number"], "departure": q["departure_date"] + "T" + q["departure_time"],
                             "arrival": q["arrival_date"] + "T" + q["arrival_time"], "transport": "flight"}]
            normalized = []
            for raw in segments or []:
                segment = dict(raw)
                segment["departure"] = local_datetime(segment["departure"], segment["origin_airport"]).isoformat()
                segment["arrival"] = local_datetime(segment["arrival"], segment["destination_airport"]).isoformat()
                normalized.append(segment)
            q["segments"] = normalized
            quotes.append(q)
        result["flights"] = quotes
        return result

    def _service(self):
        from .quote_service import QuoteService
        if not hasattr(self, "_quote_service"):
            self._quote_service = QuoteService(self)
        return self._quote_service

    def search(self, job, cancelled=None):
        return self._service().search(job, cancelled)

    def search_group(self, jobs, cancelled=None):
        return self._service().search_group(jobs, cancelled)
