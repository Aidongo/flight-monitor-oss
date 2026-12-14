"""Common live-quote gate used for every registered adapter."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo


def local_time(day, clock, zone):
    value = datetime.fromisoformat(day + "T" + clock)
    return value.replace(tzinfo=ZoneInfo(zone)) if value.tzinfo is None else value.astimezone(ZoneInfo(zone))


def valid_quote(quote, request, batch, capabilities, started, finished):
    try:
        if not isinstance(quote, dict) or quote.get("data_grain") != "itinerary":
            return False
        if batch.get("status") not in ("ok", "partial") or batch.get("data_grain") not in ("itinerary", "itinerary_candidates"):
            return False
        mode = capabilities.get("auth_mode", "saved_login")
        if mode == "saved_login" and (batch.get("session_status") != "verified" or quote.get("session_status") != "verified"):
            return False
        if mode == "api" and batch.get("auth_status") != "verified":
            return False
        if mode not in ("api", "saved_login"):
            return False
        if quote.get("provider") != request["provider"] or not quote.get("source"):
            return False
        if type(quote.get("price_minor")) is not int or not 0 < quote["price_minor"] <= capabilities.get("max_price_minor", 5000000):
            return False
        if any(quote.get(k) != request[k] for k in ("adults", "cabin", "currency")) or not quote.get("price_basis"):
            return False
        expected_basis = capabilities.get("price_basis")
        if expected_basis and quote["price_basis"] != expected_basis:
            return False
        if quote.get("tax_included") is not None and type(quote["tax_included"]) is not bool:
            return False
        if (quote.get("origin_airport"), quote.get("destination_airport"), quote.get("departure_date")) != (request["origin"], request["destination"], request["date"]):
            return False
        fetched = datetime.fromisoformat(quote["fetched_at"])
        if fetched.tzinfo is None or not started.timestamp() - 1 <= fetched.timestamp() <= finished.timestamp():
            return False
        depart = local_time(quote["departure_date"], quote["departure_time"], quote["departure_timezone"])
        arrive = local_time(quote["arrival_date"], quote["arrival_time"], quote["arrival_timezone"])
        if not 0 < (arrive - depart).total_seconds() <= 604800:
            return False
        if type(quote.get("stops")) is not int or quote["stops"] not in (0, 1):
            return False
        if quote.get("transfer_count") != quote["stops"]:
            return False
        if quote["stops"] == 0 and (quote.get("itinerary_type") != "nonstop" or quote.get("is_direct") is not True or quote.get("stopover_count") != 0):
            return False
        if quote["stops"] == 1 and (quote.get("itinerary_type") != "connecting" or quote.get("is_direct") is not False):
            return False
        if quote.get("departure_minute") != depart.hour * 60 + depart.minute:
            return False
        segments = quote.get("segments")
        if not isinstance(segments, list) or len(segments) != quote["stops"] + 1:
            return False
        if segments[0]["origin_airport"] != request["origin"] or segments[-1]["destination_airport"] != request["destination"]:
            return False
        if quote["flight_number"] != "/".join(s["flight_no"] for s in segments):
            return False
        times = [(datetime.fromisoformat(s["departure"]), datetime.fromisoformat(s["arrival"])) for s in segments]
        if any(a.tzinfo is None or b.tzinfo is None or a >= b for a, b in times):
            return False
        if times[0][0] != depart or times[-1][1] != arrive:
            return False
        if quote["stops"] == 1:
            a, b = segments
            if a["destination_airport"] != b["origin_airport"]:
                return False
            arrival = datetime.fromisoformat(a["arrival"])
            departure = datetime.fromisoformat(b["departure"])
            # Adapters must supply offsets for connecting itineraries.
            if arrival.tzinfo is None or departure.tzinfo is None or arrival > departure:
                return False
        return True
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def normalize_batch(batch, request, capabilities, started, finished):
    if not isinstance(batch, dict) or batch.get("schema_version") != 1 or batch.get("request") != request:
        return {"request": request, "status": "failed", "provider_status": "invalid_response", "flights": [], "errors": ["报价服务返回的请求条件或版本不匹配"]}
    result = dict(batch)
    source = batch.get("flights", [])
    if not isinstance(source, list):
        source = []
    result["flights"] = [q for q in source if valid_quote(q, request, batch, capabilities, started, finished)]
    if len(source) != len(result["flights"]):
        result["status"] = "partial" if result["flights"] else "failed"
        result["provider_status"] = "quote_received" if result["flights"] else "invalid_response"
        result["errors"] = list(result.get("errors", [])) + ["部分报价未通过粒度、时间、请求条件或认证校验"]
    return result
