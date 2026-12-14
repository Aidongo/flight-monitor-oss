"""Explicit international list adapters with exact-request validation probes.

Business fields only. Fare/session tokens and account fields never leave JiPiao.
These are fresh list candidates, not confirmed booking offers or all flights.
"""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from .flight_details import category, merge_candidates, money
from .models import FlightCandidate

INTERNATIONAL_ROUTES = frozenset((a, b) for a, b in
                               (("FOC", "SIN"), ("XMN", "SIN"), ("SIN", "FOC"), ("SIN", "XMN")))
AIRPORT_TIMEZONES = {code: "Asia/Shanghai" for code in
                     ("SZX", "KMG", "PEK", "BJS", "SHA", "PVG", "CAN", "HGH", "CTU", "SIA", "CKG", "NKG", "WUH", "CSX", "XMN", "SYX", "HAK", "LJG", "DLU", "JHG", "DIG", "TCZ", "FOC", "TFU", "XIY", "TAO", "TNA", "NGB", "CGO", "WNZ", "HFE", "NNG", "HRB", "DLC", "SHE", "TSN", "WUX")}
AIRPORT_TIMEZONES.update(SIN="Asia/Singapore", HKG="Asia/Hong_Kong", BKK="Asia/Bangkok", DMK="Asia/Bangkok",
                         KUL="Asia/Kuala_Lumpur", TPE="Asia/Taipei", ICN="Asia/Seoul", SGN="Asia/Ho_Chi_Minh", HAN="Asia/Ho_Chi_Minh")
AIRPORT_TIMEZONES.update(CHC="Pacific/Auckland", ZQN="Pacific/Auckland", AKL="Pacific/Auckland", WLG="Pacific/Auckland", DUD="Pacific/Auckland",
                         SYD="Australia/Sydney", MEL="Australia/Melbourne", BNE="Australia/Brisbane", PER="Australia/Perth")
INTERNATIONAL_AIRPORT_NAMES = {"SIN":"新加坡", "HKG":"中国香港", "CHC":"基督城(新西兰)", "ZQN":"皇后镇(新西兰)",
                              "AKL":"奥克兰(新西兰)", "WLG":"惠灵顿(新西兰)", "DUD":"达尼丁(新西兰)",
                              "SYD":"悉尼(澳大利亚)", "MEL":"墨尔本(澳大利亚)", "BNE":"布里斯班", "PER":"珀斯(澳大利亚)"}


def international_route(origin, destination):
    return origin in INTERNATIONAL_AIRPORT_NAMES or destination in INTERNATIONAL_AIRPORT_NAMES


def supported_route(origin, destination, domestic_codes):
    return (origin, destination) in INTERNATIONAL_ROUTES or (not international_route(origin, destination) and origin in domestic_codes and destination in domestic_codes)


def local_time(value, airport, compact=False):
    if airport not in AIRPORT_TIMEZONES or not isinstance(value, str):
        return None
    try:
        dt = datetime.strptime(value, "%Y%m%d%H%M%S") if compact else datetime.fromisoformat(value)
        if dt.tzinfo is not None:
            return None
        return dt.replace(tzinfo=ZoneInfo(AIRPORT_TIMEZONES[airport]))
    except (ValueError, TypeError):
        return None


def expense(value):
    try:
        n = Decimal(str(value))
        return n if not isinstance(value, bool) and n.is_finite() and 0 <= n <= 50000 else None
    except (InvalidOperation, TypeError, ValueError):
        return None


def candidate(platform, segments, policies, stops, missing, city_name=None):
    complete = bool(segments) and all(all(s.get(k) for k in ("origin_airport", "destination_airport", "flight_no", "departure", "arrival")) and s.get("transport") == "flight" for s in segments)
    ordered = complete and all(datetime.fromisoformat(s["departure"]) < datetime.fromisoformat(s["arrival"]) for s in segments) and all(datetime.fromisoformat(a["arrival"]) <= datetime.fromisoformat(b["departure"]) for a, b in zip(segments, segments[1:]))
    transfers = len(segments)-1 if ordered else None
    kind, direct = category(transfers, stops)
    first, last = (segments[0], segments[-1]) if segments else ({}, {})
    if transfers is None:
        missing.append("complete_ordered_segments")
    if stops is None:
        missing.append("stopover_count")
    value = FlightCandidate(platform, first.get("origin_airport"), last.get("destination_airport"),
                            first["departure"][:10] if first.get("departure") else None,
                            first.get("departure"), last.get("arrival"),
                            "/".join(s.get("flight_no") or "?" for s in segments) or None,
                            "/".join(dict.fromkeys(s.get("airline") or "?" for s in segments)) or None,
                            kind, transfers, stops, direct, segments, policies,
                            ["international_complete_ordered_segments", "explicit_segment_stop_fields"] if ordered and stops is not None else [],
                            sorted(set(missing))).to_dict()
    value.update(market="international", departure_timezone=first.get("departure_timezone"), arrival_timezone=last.get("arrival_timezone"),
                 airport_change=any(a.get("destination_airport") != b.get("origin_airport") for a, b in zip(segments, segments[1:])),
                 transfer_city_name=city_name)
    return value


def ctrip_candidates(obj, origin, destination, date):
    if not isinstance(obj, dict) or obj.get("ResponseStatus", {}).get("Ack") != "Success" or obj.get("rst") not in (0, 1) or not isinstance(obj.get("segs"), list):
        raise ValueError("international_response_unsuccessful")
    cities = obj.get("condition", {}).get("citylst")
    if not isinstance(cities, list) or [c.get("city") for c in cities] != [origin, destination]:
        raise ValueError("international_request_mismatch")
    dates = [x.get("extval") for x in obj.get("extinfo") or [] if x.get("extype") == 1001]
    if dates != [date]:
        raise ValueError("international_request_mismatch")
    names = {c.get("city"):c.get("cityname") for c in (obj.get("clst") or []) + cities}
    out = []
    for item in obj["segs"]:
        segments, missing, stop_counts = [], [], []
        for raw in item.get("flgs") or []:
            dep, arr = raw.get("dportinfo") or {}, raw.get("aportinfo") or {}
            dates, basic = raw.get("dateinfo") or {}, raw.get("basinfo") or {}
            da, aa = dep.get("aport"), arr.get("aport")
            dt, at = local_time(dates.get("ddate"), da, True), local_time(dates.get("adate"), aa, True)
            declared = expense(dates.get("jtime"))
            if dt is not None and at is not None and (declared is None or abs((at-dt).total_seconds()/60-float(declared)) > 1):
                dt = at = None
                missing.append("flight_duration_timezone_unverified")
            fs = raw.get("fsitem")
            stop_counts.append(0 if raw.get("isstop") is False and fs == [] else len(fs) if raw.get("isstop") is True and isinstance(fs, list) and fs else None)
            segments.append({"origin_airport":da, "destination_airport":aa, "flight_no":basic.get("flgno"), "airline":basic.get("aircode"),
                             "departure":dt.isoformat(timespec="minutes") if dt else None, "arrival":at.isoformat(timespec="minutes") if at else None,
                             "departure_timezone":AIRPORT_TIMEZONES.get(da), "arrival_timezone":AIRPORT_TIMEZONES.get(aa),
                             "transport":"other" if item.get("trainList") else "flight"})
        policies = []
        for p in item.get("policys") or []:
            grades = p.get("grades")
            economy = isinstance(grades, list) and len(grades) == len(segments) and bool(grades) and all(g.get("classgrade") == 0 and g.get("flgno") == s.get("flight_no") for g, s in zip(grades, segments))
            quantity = p.get("quantity")
            available = int(quantity) > 0 if not isinstance(quantity, bool) and str(quantity).isdigit() else False if quantity is None and "quantity" in p else None
            currency = "CNY" if p.get("currency") in ("RMB", "CNY") else p.get("currency")
            for price in p.get("prices") or []:
                if price.get("psgtype") != 1:
                    continue
                fields = [expense(price.get(k)) for k in ("price", "fuel", "tax")]
                total = money(sum(fields)) if all(v is not None for v in fields) else None
                policies.append({"price":total, "currency":currency, "price_basis":"adult_fare_plus_fuel_plus_tax", "price_scope":"itinerary_list_price",
                                 "cabin":"economy" if economy else None, "available":available, "availability_evidence":"quantity", "tax_included":True,
                                 "currency_evidence":"source_policy_currency"})
        stops = sum(stop_counts) if stop_counts and all(s is not None for s in stop_counts) else None
        city = names.get((item.get("flgs") or [{}])[0].get("aportinfo", {}).get("city")) if len(segments) == 2 else None
        out.append(candidate("ctrip", segments, policies, stops, missing, city))
    return merge_candidates(out)


def tongcheng_candidates(obj):
    data = obj.get("data") if isinstance(obj, dict) else None
    if obj.get("code") != 200 or not isinstance(data, dict) or data.get("success") is not True or not isinstance(data.get("trips"), dict):
        raise ValueError("international_response_unsuccessful")
    out = []
    for item in data["trips"].values():
        segments, missing, stops = [], [], []
        for raw in item.get("segs") or []:
            da, aa = raw.get("d", {}).get("sc"), raw.get("a", {}).get("sc")
            dt, at = local_time(raw.get("dt"), da), local_time(raw.get("at"), aa)
            # Source exposes local time AND GMT+8 time; they must agree.
            for local, field in ((dt, "dtGmt8"), (at, "atGmt8")):
                bj = local_time(raw.get(field), "XMN")
                if local is None or bj is None or local.astimezone(timezone.utc) != bj.astimezone(timezone.utc):
                    dt = at = None
                    missing.append("flight_timezone_unverified")
            st, sts = raw.get("st"), raw.get("sts")
            stops.append(st if type(st) is int and st >= 0 and isinstance(sts, list) and len(sts) == st else None)
            flight = raw.get("f") or {}
            segments.append({"origin_airport":da, "destination_airport":aa, "flight_no":flight.get("c"), "airline":flight.get("nm") or flight.get("no"),
                             "departure":dt.isoformat(timespec="minutes") if dt else None, "arrival":at.isoformat(timespec="minutes") if at else None,
                             "departure_timezone":AIRPORT_TIMEZONES.get(da), "arrival_timezone":AIRPORT_TIMEZONES.get(aa),
                             "transport":"flight" if raw.get("eps", {}).get("t") == "FLIGHT" else "other"})
        p, prices = item.get("p") or {}, (item.get("p") or {}).get("p") or {}
        seat_hint = p.get("bl")
        available = seat_hint > 0 if type(seat_hint) is int and seat_hint >= 0 else None
        cabins = p.get("cbs")
        economy = p.get("cb") == "Y" and isinstance(cabins, list) and len(cabins) == len(segments) and all(c.get("cb") == "Y" for c in cabins)
        adult = prices.get("adt") or {}
        components = [expense(adult.get(k)) for k in ("tp","sp","tax")]
        tax_included = components[0] == components[1]+components[2] if all(c is not None for c in components) else None
        policies = [{"price":money(prices.get("adt", {}).get("tp")), "currency":"CNY", "price_basis":"source_adult_total_with_tax",
                     "price_scope":"itinerary_list_price", "cabin":"economy" if economy else None, "available":available,
                     "availability_evidence":"positive_list_seat_hint_bl", "tax_included":tax_included, "currency_evidence":"tongcheng_iflight_cny_market"}]
        count = sum(stops) if stops and all(s is not None for s in stops) else None
        city = (item.get("segs") or [{}])[0].get("a", {}).get("cnm") if len(segments) == 2 else None
        out.append(candidate("tongcheng", segments, policies, count, missing, city))
    return merge_candidates(out)
