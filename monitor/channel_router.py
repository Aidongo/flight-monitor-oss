"""Serial primary/backup policy independent of the collection transport."""
import threading
from datetime import datetime, timezone

from .capabilities import support_issue, supports_job_route
from .model import canonical
from .quote_validation import local_time, normalize_batch


class ChannelRouter:
    def __init__(self, adapter, primary, backup=None):
        self.adapter, self.primary, self.backup = adapter, primary, backup
        self.capabilities = adapter.capabilities()
        self.channels = self.capabilities["channels"]
        if primary not in self.channels or backup and backup not in self.channels:
            raise ValueError("主备渠道未注册")
        self.lock = getattr(adapter, "query_lock", None) or threading.Lock()

    def label(self, channel):
        return self.channels.get(channel, {}).get("label", channel or "渠道")

    def search_group(self, jobs, cancelled=None):
        while not self.lock.acquire(timeout=0.1):
            if cancelled and cancelled():
                return []
        try:
            return [] if cancelled and cancelled() else self._search(jobs, cancelled)
        finally:
            self.lock.release()

    def fetch(self, request, cancelled):
        started = datetime.now(timezone.utc)
        batch = self.adapter.fetch(request, cancelled)
        if batch is None:
            return None
        return normalize_batch(batch, request, self.capabilities, started, datetime.now(timezone.utc))

    @staticmethod
    def matching(results, job):
        now = datetime.now(timezone.utc)
        return [q for r in results for q in r.get("flights", [])
                if job["window"]["start"] <= q["departure_minute"] < job["window"]["end"]
                and q["stops"] == job["stops"]
                and q["origin_airport"] in job["origin"]["airports"]
                and q["destination_airport"] in job["destination"]["airports"]
                and q["departure_timezone"] == job["origin"]["timezone"]
                and q["arrival_timezone"] == job["destination"]["timezone"]
                and q["departure_date"] == job["date"]
                and local_time(q["departure_date"], q["departure_time"], q["departure_timezone"]) >= now]

    def switch_reason(self, results):
        name = self.label(self.primary)
        if any(r.get("session_status") == "needs_login" for r in results):
            return name + "登录态失效"
        labels = {"timeout": "查询超时", "profile_busy": "登录态正被占用", "blocked": "限制访问或要求验证",
                  "session_unknown": "登录态未能确认", "granularity_insufficient": "仅返回全天最低价，缺少当前时段报价"}
        states = {r.get("provider_status") for r in results}
        for state, label in labels.items():
            if state in states:
                return name + label
        return name + ("候选未覆盖当前时段及直飞／中转条件" if "quote_received" in states else "本轮未取得可校验报价")

    def _search(self, jobs, cancelled):
        results, supported = [], []
        for job in jobs:
            reason = support_issue(job, self.capabilities)
            if reason:
                results.append((job, {"status": "unsupported", "coverage": "unsupported", "flights": [], "error": reason}))
            else:
                supported.append(job)
        if not supported:
            return results
        job = supported[0]
        requests, unavailable = [], []
        for origin in job["origin"]["airports"]:
            for destination in job["destination"]["airports"]:
                if not supports_job_route(self.capabilities, self.primary, origin, destination, job):
                    unavailable.append(f"{origin}→{destination} 主用渠道尚未验证")
                    continue
                requests.append({"provider": self.primary, "origin": origin, "destination": destination,
                                 "date": job["date"], "adults": job["adults"], "cabin": job["cabin"], "currency": job["currency"]})
        primary_results, backup_results = [], []
        for request in requests:
            if cancelled and cancelled():
                return []
            result = self.fetch(request, cancelled)
            if result is None:
                return []
            primary_results.append(result)
        if self.backup and any(not self.matching(primary_results, selected) for selected in supported):
            # Query only airport pairs needed by the missing comparison units.
            for origin in job["origin"]["airports"]:
                for destination in job["destination"]["airports"]:
                    if cancelled and cancelled():
                        return []
                    request = {"provider": self.backup, "origin": origin, "destination": destination,
                               "date": job["date"], "adults": job["adults"], "cabin": job["cabin"], "currency": job["currency"]}
                    if not any(supports_job_route(self.capabilities, self.backup, origin, destination, selected) for selected in supported):
                        backup_results.append({"request": request, "status": "unsupported", "provider_status": "unsupported",
                            "session_status": "not_checked", "query_executed": False, "flights": [],
                            "errors": ["备用" + self.label(self.backup) + "尚未通过此航线的页面比价校验，本次未发送备用询价"]})
                        continue
                    result = self.fetch(request, cancelled)
                    if result is None:
                        return []
                    backup_results.append(result)
        if cancelled and cancelled():
            return []
        reason_labels = self.capabilities.get("reason_labels", {})
        for selected in supported:
            primary_quotes = self.matching(primary_results, selected)
            needs_backup = not primary_quotes
            chosen = primary_quotes or self.matching(backup_results, selected)
            provider_results = primary_results + (backup_results if needs_backup else [])
            used = chosen[0].get("provider") if chosen else None
            queried = any(r.get("query_executed", True) for r in backup_results)
            routing = {"strategy": "primary_backup", "primary": self.primary, "backup": self.backup,
                       "primary_label": self.label(self.primary), "backup_label": self.label(self.backup),
                       "used_provider": used, "used_provider_label": self.label(used) if used else None,
                       "fallback_needed": needs_backup, "fallback_queried": needs_backup and queried,
                       "switched": bool(used and used == self.backup),
                       "switch_reason": self.switch_reason(primary_results) if needs_backup else None,
                       "backup_state": "not_needed" if not needs_backup else "queried" if queried else "unsupported"}
            providers, issues, all_issues = [], list(unavailable), list(unavailable)
            for r in provider_results:
                provider = r.get("request", {}).get("provider")
                info = {k: r.get(k) for k in ("request", "provider_status", "session_status", "session_checks", "queried_at", "finished_at", "diagnostics")}
                diag, scoped = r.get("diagnostics", {}), {}
                if "unverified" in diag:
                    for issue in diag["unverified"]:
                        count, minute = issue.get("transfer_count"), issue.get("departure_minute")
                        if count is not None and count != selected["stops"]:
                            continue
                        if minute is not None and not selected["window"]["start"] <= minute < selected["window"]["end"]:
                            continue
                        reason = issue["reason"]
                        scoped[reason] = scoped.get(reason, 0) + 1
                    errors = [f"{reason_labels.get(k, k)} {v} 条" for k, v in scoped.items()]
                    if diag.get("source_errors"):
                        errors.append("部分接口响应未校验")
                    if diag.get("error_types"):
                        errors.append("采集阶段出现异常")
                    if r.get("status") not in ("ok", "partial"):
                        errors.extend(r.get("errors") or ["查询未成功"])
                else:
                    errors = r.get("errors", []) if r.get("status") != "ok" else []
                info.update(label=self.label(provider), errors=errors, matched_count=sum(q.get("provider") == provider for q in chosen),
                            unverified_in_unit=scoped, role="primary" if provider == self.primary else "backup",
                            query_executed=r.get("query_executed", True), used=provider == used)
                providers.append(info)
                if errors:
                    message = self.label(provider) + "：" + "; ".join(errors)
                    all_issues.append(message)
                    if provider == used:
                        issues.append(message)
            minima = [q for r in provider_results for q in r.get("route_date_minimum_candidates", [])]
            if chosen:
                status, error = ("partial", "；".join(issues)) if issues else ("ok", "")
            elif any(r.get("provider_status") == "quote_received" for r in provider_results):
                status, error = ("partial" if all_issues else "empty"), "本次候选未覆盖此时段及直飞／中转条件，不代表无票"
            elif minima:
                status, error = "partial", "只取得全天最低价，未用于指定时段的低价比较"
            elif provider_results and all(r.get("session_status") == "needs_login" for r in provider_results if r.get("query_executed", True)):
                status, error = "needs_login", "登录态失效，需要重新登录；未使用匿名报价"
            else:
                status, error = "failed", "；".join(all_issues) or "本次未取得可校验报价，不代表无票"
            if not chosen and all_issues and status != "failed":
                error += "；" + "；".join(all_issues)
            domestic = set(self.capabilities.get("domestic_airports", []))
            international = any([a, b] in self.capabilities.get("international_routes", []) or bool(domestic) and (a not in domestic or b not in domestic)
                                for a in selected["origin"]["airports"] for b in selected["destination"]["airports"])
            metadata = {"schema_version": 2, "providers": providers, "route_date_minimum_candidates": minima, "provider_routing": routing}
            results.append((selected, {"status": status, "coverage": (self.capabilities.get("international_coverage") if international else None) or self.capabilities.get("coverage", "verified_itinerary_candidates"),
                "flights": chosen, "error": error, "provider_status": providers, "route_date_minimum_candidates": minima,
                "provider_routing": routing, "price_basis": self.capabilities.get("price_basis"),
                "queried_at": max((r.get("queried_at") or "" for r in provider_results), default=""),
                "metadata": metadata, "raw": canonical(metadata)}))
        return results
