"""Provider-neutral capability checks. No network request is made by a preflight."""
from .model import make_jobs


def supports_route(capabilities, channel, origin, destination):
    info = capabilities.get("channels", {}).get(channel, {})
    if info.get("route_scope") == "any":
        return True
    domestic = set(info.get("domestic_airports", capabilities.get("domestic_airports", [])))
    routes = info.get("international_routes", info.get("routes", []))
    return (origin in domestic and destination in domestic) or [origin, destination] in routes or (origin, destination) in routes


def supports_job_route(capabilities, channel, origin, destination, job):
    if supports_route(capabilities, channel, origin, destination):
        return True
    return any(grant.get("request") == {"provider": channel, "origin": origin, "destination": destination,
               "date": job["date"], "adults": job["adults"], "cabin": job["cabin"], "currency": job["currency"]}
               and job.get("key") in grant.get("unit_keys", []) for grant in capabilities.get("validated_route_requests", []))


def support_issue(job, capabilities):
    if job.get("adults") not in capabilities.get("supported_adults", []):
        return "当前报价渠道尚未验证该出行人数"
    if job.get("cabin") not in capabilities.get("supported_cabins", []):
        return "当前报价渠道尚未验证该舱位"
    if job.get("currency") not in capabilities.get("supported_currencies", ["CNY"]):
        return "当前报价渠道不支持该币种"
    if capabilities.get("data_grain") != "itinerary":
        return "当前渠道仅提供航线日期最低价，不能用于指定时段及直飞／中转监控"
    if job.get("stops") not in capabilities.get("supported_stops", []):
        return "当前报价渠道尚未验证该直飞／中转类型"
    channels = capabilities.get("channels", {})
    pairs = [(a, b) for a in job["origin"].get("airports", []) for b in job["destination"].get("airports", [])]
    if not pairs or not any(supports_job_route(capabilities, channel, a, b, job) for channel in channels for a, b in pairs):
        return "此航线或机场尚未验证，不能启动实时报价监控"
    zones = capabilities.get("airport_timezones", {})
    for side in ("origin", "destination"):
        if any(code in zones and zones[code] != job[side]["timezone"] for code in job[side]["airports"]):
            return "行程时区与渠道已验证的机场当地时区不符"
    return None


def preflight(config, capabilities):
    issues, warnings = [], []
    seen = set()
    jobs = make_jobs(config, include_expired=True)
    for job in jobs:
        reason = support_issue(job, capabilities)
        if reason:
            key = (job["leg_index"], reason)
            if key not in seen:
                seen.add(key)
                issues.append({"code": "UNSUPPORTED_CONDITION", "leg_index": job["leg_index"], "message": reason})
        else:
            pairs = [(a, b) for a in job["origin"]["airports"] for b in job["destination"]["airports"]]
            missing = [f"{a}→{b}" for a, b in pairs if not any(supports_job_route(capabilities, channel, a, b, job) for channel in capabilities["channels"])]
            if missing and (job["leg_index"], tuple(missing)) not in seen:
                seen.add((job["leg_index"], tuple(missing)))
                warnings.append({"code": "PARTIAL_AIRPORT_SUPPORT", "leg_index": job["leg_index"], "message": "部分机场组合尚未验证：" + "、".join(missing)})
    return {"valid": not issues, "errors": issues, "warnings": warnings}
