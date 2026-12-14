"""Stable interface consumed by the scheduler, regardless of the price adapter."""
import hashlib
from datetime import datetime, timezone

from .capabilities import preflight, supports_route
from .channel_router import ChannelRouter
from .model import canonical, route_key
from .quote_validation import normalize_batch
from .route_validation import result_for_route

_DEFAULT_BACKUP = object()

class QuoteService:
    def __init__(self, adapter, primary=None, backup=_DEFAULT_BACKUP, source_id=None):
        self.adapter = adapter
        self.capabilities_data = adapter.capabilities()
        self.source_id = source_id or adapter.adapter_id
        channels = list(self.capabilities_data["channels"])
        self.primary = primary or self.capabilities_data.get("primary_provider") or channels[0]
        self.backup = self.capabilities_data.get("backup_provider") if backup is _DEFAULT_BACKUP else backup
        self.router = ChannelRouter(adapter, self.primary, self.backup)
        self.validation_required = bool(self.capabilities_data.get("route_validation_required"))
        self.validation_signature = hashlib.sha256(canonical({"source": self.source_id, "adapter": adapter.adapter_id,
            "primary": self.primary, "backup": self.backup, "validation_version": self.capabilities_data.get("validation_version"),
            "price_basis": self.capabilities_data.get("price_basis"), "auth_mode": self.capabilities_data.get("auth_mode")}).encode()).hexdigest()

    def set_route_authorizations(self, grants):
        grants = list(grants)
        self.capabilities_data["validated_route_requests"] = list(grants)
        self.router.capabilities["validated_route_requests"] = list(grants)
        if hasattr(self.adapter, "authorize_requests"):
            self.adapter.authorize_requests(grant["request"] for grant in grants)

    def verify_route(self, plan, cancelled=None):
        """A probe may discover a new exact route; it grants no permission itself."""
        while not self.router.lock.acquire(timeout=0.1):
            if cancelled and cancelled():
                return None
        try:
            attempts, selected = [], None
            for channel in (self.primary, self.backup):
                if not channel or cancelled and cancelled():
                    continue
                request = {**plan["request"], "provider": channel}
                can_probe = channel in self.capabilities_data.get("probe_channels", []) and hasattr(self.adapter, "probe")
                scope = self.capabilities_data.get("probe_route_scopes", {}).get(channel)
                if scope == "domestic":
                    domestic = set(self.capabilities_data.get("domestic_airports", []))
                    can_probe = can_probe and request["origin"] in domestic and request["destination"] in domestic
                elif scope != "known_airports" and channel != self.primary and not supports_route(self.capabilities_data, channel, request["origin"], request["destination"]):
                    can_probe = False
                if can_probe:
                    started = datetime.now(timezone.utc)
                    batch = self.adapter.probe(request, cancelled)
                    if batch is None:
                        return None
                    batch = normalize_batch(batch, request, self.capabilities_data, started, datetime.now(timezone.utc))
                else:
                    batch = {"request": request, "status": "unsupported", "provider_status": "unsupported", "flights": [],
                             "session_status": "not_checked", "query_executed": False,
                             "errors": ["该渠道尚未提供此航线的受控验证入口，本次未发起询价"]}
                row = result_for_route(plan, batch, self.router.label(channel))
                attempts.append({key: row[key] for key in ("provider", "provider_label", "status", "provider_status", "session_status", "query_executed", "verified_quote_count", "matched_quote_count", "errors")})
                selected = selected or row
                if row["status"] == "passed":
                    selected = row
                    break
            if selected:
                selected["attempts"] = attempts
                if selected["status"] == "passed" and (selected.get("sample_quote") or {}).get("tax_included") is None:
                    selected["warnings"].append("采用渠道列表报价口径，税费与最终订单总价尚未统一核验")
            return selected
        finally:
            self.router.lock.release()

    @staticmethod
    def group_jobs(jobs):
        groups = {}
        for job in jobs:
            groups.setdefault(route_key(job), []).append(job)
        return list(groups.values())

    def search(self, job, cancelled=None):
        rows = self.search_group([job], cancelled)
        return rows[0][1] if rows else None

    def search_group(self, jobs, cancelled=None):
        return self.router.search_group(jobs, cancelled)

    def validate_config(self, config):
        if config.get("data_source") != self.source_id:
            raise ValueError("行程配置与当前报价来源不符")

    def preflight(self, config):
        self.validate_config(config)
        return preflight(config, self.capabilities_data)

    def ensure_available(self):
        self.adapter.check_runtime()
