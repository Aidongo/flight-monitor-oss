"""Read-only capabilities and health supplied by the selected quote adapter."""
from pathlib import Path
from .contracts import LEGACY_LABELS
from .provider_registry import create_quote_service, registered_adapters


class Settings:
    def __init__(self, data_dir, provider=None):
        self.data_dir = Path(data_dir)
        self.provider = provider or create_quote_service(data_dir)

    def public(self):
        service = self.provider
        caps = service.capabilities_data
        health = service.adapter.health()
        channels = {}
        for name, info in caps["channels"].items():
            state = {"session_status": "not_checked", "provider_status": "not_checked", **health.get(name, {})}
            channels[name] = {**info, **state, "health": state,
                "role": "primary" if name == service.primary else "backup" if name == service.backup else "unused",
                "booking_hosts": info.get("booking_domains", []),
                "capability_description": info.get("capability_description") or "已验证范围内的航班候选报价",
                "login_hint": info.get("login_hint") or ("需要登录时，请在原浏览器完成登录，再查询验证。" if caps.get("auth_mode") == "saved_login" else "认证信息由该报价服务管理。")}
        saved_login = caps.get("auth_mode") == "saved_login"
        return {"data_source": service.source_id, "data_source_label": service.adapter.label,
                "adapter_id": service.adapter.adapter_id, "adapter_label": service.adapter.label, "auth_mode": caps.get("auth_mode"),
                "source_labels": {**LEGACY_LABELS, service.source_id: service.adapter.label},
                "registered_adapters": registered_adapters(), "requires_token": not saved_login,
                "requires_saved_login": saved_login, "notification_type": "macos",
                "interval_seconds": 3600, "workers": 1, "quote_concurrency": 1,
                "query_strategy": "primary_backup", "primary_provider": service.primary, "backup_provider": service.backup,
                "fallback_on": "no_verified_quote_for_unit", "retry_primary_next_cycle": True,
                "query_deferred": False, "query_retry_at": None, "supported_adults": caps.get("supported_adults", []),
                "supported_cabins": caps.get("supported_cabins", []), "supported_stops": caps.get("supported_stops", []),
                "supported_airports": caps.get("supported_airports", []), "coverage": caps.get("coverage"),
                "supports_international": bool(caps.get("international_routes")), "international_routes": caps.get("international_routes", []),
                "international_providers": [name for name, info in caps["channels"].items() if info.get("international_routes")],
                "international_provider_limits": {name: info["international_limit"] for name, info in caps["channels"].items() if info.get("international_limit")},
                "price_basis": caps.get("price_basis"), "tax_included": None, "data_grain": caps.get("data_grain"),
                "reason_labels": caps.get("reason_labels", {}), "channels": channels, "providers": channels}
