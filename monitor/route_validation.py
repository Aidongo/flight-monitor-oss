"""Fresh route verification, separate from monitored prices and alert baselines."""
import hashlib
from datetime import datetime, timedelta, timezone

from .model import canonical, comparison_config, iso, make_jobs
from .quote_validation import local_time, valid_quote


def configuration_hash(config):
    return hashlib.sha256(comparison_config(config).encode()).hexdigest()


def route_plan(config):
    """Each exact airport pair/date is verified; city alternatives are not collapsed."""
    rows = {}
    for job in make_jobs(config):
        for origin in job["origin"]["airports"]:
            for destination in job["destination"]["airports"]:
                request = {"origin": origin, "destination": destination, "date": job["date"],
                           "adults": job["adults"], "cabin": job["cabin"], "currency": job["currency"]}
                key = canonical(request)
                row = rows.setdefault(key, {"request": request, "leg_index": job["leg_index"], "jobs": []})
                row["jobs"].append(job)
    return list(rows.values())


def precheck(config, capabilities):
    errors = []
    for field, supported, message in (("adults", "supported_adults", "当前渠道仅验证 1 位成人，请调整人数"),
                                       ("cabin", "supported_cabins", "当前渠道尚未验证该舱位"),
                                       ("currency", "supported_currencies", "当前渠道尚未验证该币种")):
        if config[field] not in capabilities.get(supported, []):
            errors.append({"code": "UNSUPPORTED_CONDITION", "message": message})
    if capabilities.get("data_grain") != "itinerary":
        errors.append({"code": "GRANULARITY_INSUFFICIENT", "message": "渠道缺少航班级报价，不能验证指定时间段"})
    plans = route_plan(config)
    if not plans:
        errors.append({"code": "EXPIRED", "message": "所有出发日期或时段均已结束"})
    known = set(capabilities.get("probe_airports", capabilities.get("supported_airports", [])))
    zones = capabilities.get("airport_timezones", {})
    seen = set()
    for plan in plans:
        request = plan["request"]
        for job in plan["jobs"]:
            if job["stops"] not in capabilities.get("supported_stops", []) and (job["leg_index"], "stops") not in seen:
                errors.append({"code": "UNSUPPORTED_STOPS", "leg_index": job["leg_index"], "message": "当前渠道尚未验证该直飞／中转类型"})
                seen.add((job["leg_index"], "stops"))
            for side in ("origin", "destination"):
                code = request[side]
                unknown = code not in known or code not in zones
                reason = ("机场尚未接入验证目录，请补齐机场资料" if unknown else
                          "行程时区与机场当地时区不符" if job[side]["timezone"] != zones[code] else None)
                if reason and (job["leg_index"], code, reason) not in seen:
                    errors.append({"code": "AIRPORT_UNKNOWN" if unknown else "AIRPORT_TIMEZONE_MISMATCH",
                                   "leg_index": job["leg_index"], "origin": request["origin"], "destination": request["destination"],
                                   "date": request["date"], "message": code + "：" + reason})
                    seen.add((job["leg_index"], code, reason))
    return errors


def matches(quote, job):
    try:
        return (quote["origin_airport"] in job["origin"]["airports"] and quote["destination_airport"] in job["destination"]["airports"]
                and quote["departure_date"] == job["date"] and quote["departure_timezone"] == job["origin"]["timezone"]
                and quote["arrival_timezone"] == job["destination"]["timezone"] and quote["stops"] == job["stops"]
                and job["window"]["start"] <= quote["departure_minute"] < job["window"]["end"]
                and local_time(quote["departure_date"], quote["departure_time"], quote["departure_timezone"]) >= datetime.now(timezone.utc))
    except (KeyError, TypeError, ValueError):
        return False


def result_for_route(plan, batch, provider_label):
    request = batch.get("request", {})
    accepted = batch.get("flights", [])
    matched = [quote for quote in accepted if any(matches(quote, job) for job in plan["jobs"])]
    uncovered = [{"window": job["window"]["label"], "start": job["window"]["start"], "end": job["window"]["end"],
                  "stops": job["stops"], "reason": "本次未取得该时段及直飞／中转条件下的有效报价，不代表无票"}
                 for job in plan["jobs"] if not any(matches(quote, job) for quote in accepted)]
    state = batch.get("provider_status", "unknown_or_failed")
    passed = bool(matched) and batch.get("status") in ("ok", "partial")
    failure_labels = {"needs_login": "登录态失效，请在原浏览器重新登录后再验证", "session_unknown": "未能确认登录态，未使用匿名报价",
                      "blocked": "渠道限制访问或要求安全验证，请完成验证后重试", "timeout": "询价超时，请稍后重新验证",
                      "profile_busy": "该渠道登录态正被其他进程使用，请稍后验证", "unsupported": "底层尚不支持该请求条件",
                      "granularity_insufficient": "仅取得全天最低价，不能验证所选时段及直飞／中转条件"}
    errors = [] if passed else [{"code": state.upper(), "message": failure_labels.get(state) or
                                ("航班候选未覆盖所选时段及直飞／中转条件，不代表无票" if accepted else "本次未取得可校验报价，不代表无票") }]
    if not passed:
        errors.extend({"code": "SOURCE_DETAIL", "message": str(error)} for error in batch.get("errors", []) if str(error))
    return {"leg_index": plan["leg_index"], "origin": request.get("origin"), "destination": request.get("destination"),
            "date": request.get("date"), "request": request, "provider": request.get("provider"), "provider_label": provider_label,
            "status": "passed" if passed else "failed", "provider_status": state, "session_status": batch.get("session_status", "unknown"),
            "query_executed": batch.get("query_executed", True), "checked_at": batch.get("finished_at") or iso(),
            "verified_quote_count": len(accepted), "matched_quote_count": len(matched), "coverage": "verified_itinerary_candidates",
            "uncovered_units": uncovered, "errors": errors, "warnings": list(batch.get("errors", [])) if passed else [],
            "unit_keys": sorted({job["key"] for job in plan["jobs"]}),
            "sample_quote": min(matched, key=lambda quote: quote["price_minor"]) if matched else None,
            "session_checks": batch.get("session_checks", []), "evidence_source": "fresh_authenticated_query"}


def existing_quote_results(config, quotes, capabilities):
    """Historical verified quotes establish capability only, never today's fare."""
    results = []
    for plan in route_plan(config):
        request = plan["request"]
        accepted = []
        for quote in quotes:
            try:
                quote = dict(quote)
                provider = quote["provider"]
                if provider not in capabilities.get("channels", {}):
                    continue
                fetched = datetime.fromisoformat(quote["fetched_at"])
                candidate_request = {**request, "provider": provider}
                if capabilities.get("adapter_id") == "jipiao":
                    from .jipiao_codec import local_datetime, valid_live_quote
                    if not valid_live_quote(quote, candidate_request, quote.get("session_status"), fetched-timedelta(seconds=1), fetched+timedelta(seconds=1)):
                        continue
                    if not quote.get("data_grain") and quote.get("stops") == 0 and quote.get("stops_evidence") == "single_segment_and_rendered_direct_card":
                        # This is the previous adapter's authenticated direct
                        # projection, not a route-date minimum. Reuse the same
                        # explicit evidence without modifying its stored fare.
                        quote.update(data_grain="itinerary", transfer_count=0, stopover_count=0, is_direct=True, itinerary_type="nonstop")
                        if not quote.get("segments"):
                            quote["segments"] = [{"origin_airport": quote["origin_airport"], "destination_airport": quote["destination_airport"],
                                "flight_no": quote["flight_number"], "departure": quote["departure_date"] + "T" + quote["departure_time"],
                                "arrival": quote["arrival_date"] + "T" + quote["arrival_time"], "transport": "flight"}]
                    quote["segments"] = [{**segment, "departure": local_datetime(segment["departure"], segment["origin_airport"]).isoformat(),
                                           "arrival": local_datetime(segment["arrival"], segment["destination_airport"]).isoformat()} for segment in quote.get("segments", [])]
                batch = {"status": "ok", "data_grain": "itinerary", "session_status": quote.get("session_status")}
                if valid_quote(quote, candidate_request, batch, capabilities, fetched-timedelta(seconds=1), fetched+timedelta(seconds=1)) and any(matches(quote, job) for job in plan["jobs"]):
                    signature = tuple(quote.get(key) for key in ("provider", "origin_airport", "destination_airport", "flight_number", "departure_date", "departure_time", "arrival_date", "arrival_time", "price_minor"))
                    if not any(tuple(q.get(key) for key in ("provider", "origin_airport", "destination_airport", "flight_number", "departure_date", "departure_time", "arrival_date", "arrival_time", "price_minor")) == signature for q in accepted):
                        accepted.append(quote)
            except (KeyError, TypeError, ValueError):
                continue
        if not accepted:
            return []
        provider = accepted[0]["provider"]
        batch = {"request": {**request, "provider": provider}, "status": "ok", "provider_status": "quote_received",
                 "session_status": "verified", "query_executed": False, "flights": [q for q in accepted if q["provider"] == provider],
                 "finished_at": max(q["fetched_at"] for q in accepted)}
        result = result_for_route(plan, batch, capabilities["channels"][provider].get("label", provider))
        result["evidence_source"] = "existing_verified_quotes"
        result["historical_snapshot"] = True
        results.append(result)
    return results
