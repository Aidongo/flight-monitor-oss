"""Explicit flight structure from fresh list payloads, with nullable unknowns.

Only travel fields are projected. No opaque fare tokens, request headers or
member/account fields are exported. Normal daily minima remain a separate API.
"""
import json
from datetime import datetime
from decimal import Decimal, InvalidOperation

from .models import FlightCandidate, FlightSearchDetails


def money(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
        return float(number) if number.is_finite() and 0 < number <= 50000 else None
    except (ValueError, TypeError, InvalidOperation):
        return None


def datetime_text(value):
    try:
        date = datetime.fromisoformat(value)
        return date.isoformat(timespec="minutes") if date.tzinfo is None else None
    except (ValueError, TypeError):
        return None


def category(transfers, stopovers):
    if transfers is not None and transfers > 0:
        return "connecting", False
    if transfers == 0 and stopovers is not None:
        return ("stopover", False) if stopovers > 0 else ("nonstop", True)
    return "unknown", None


def ctrip_candidates(obj):
    if not isinstance(obj, dict) or obj.get("ResponseStatus", {}).get("Ack") != "Success" or obj.get("rlt") != 0 or not isinstance(obj.get("fltitem"), list):
        raise ValueError("response_unsuccessful_or_missing_flight_list")
    candidates = []
    for item in obj["fltitem"]:
        if not isinstance(item, dict):
            continue
        raw_segments = item.get("mutilstn")
        segments, missing, evidence = [], [], []
        stopovers = 0
        known_stopovers = True
        if not isinstance(raw_segments, list) or not raw_segments:
            raw_segments = []
            missing.append("segments")
        for s in raw_segments:
            if not isinstance(s, dict):
                missing.append("segments")
                continue
            basic, dep, arr, dates = s.get("basinfo") or {}, s.get("dportinfo") or {}, s.get("aportinfo") or {}, s.get("dateinfo") or {}
            if "fsitem" not in s:
                known_stopovers = False
            elif s["fsitem"] is None:
                evidence.append("fsitem_explicit_null")
            elif isinstance(s["fsitem"], list):
                stopovers += len(s["fsitem"])
                evidence.append("fsitem_stopovers")
            else:
                known_stopovers = False
            segments.append({"origin_airport": dep.get("aport"), "destination_airport": arr.get("aport"),
                             "flight_no": basic.get("flgno"), "airline": basic.get("aircode"),
                             "departure": datetime_text(dates.get("ddate")), "arrival": datetime_text(dates.get("adate")),
                             "stopover_airports": [p.get("citycode") for p in (s.get("fsitem") or []) if isinstance(p, dict)] if isinstance(s.get("fsitem"), list) else [],
                             "transport": "other" if s.get("traininfor") or s.get("BusInfor") else "flight"})
        complete = bool(segments) and len(segments) == len(raw_segments) and all(s["transport"] == "flight" and all(s.get(k) for k in ("origin_airport", "destination_airport", "flight_no", "departure", "arrival")) for s in segments)
        chronological = complete and all(s["arrival"] > s["departure"] for s in segments) and all(a["arrival"] <= b["departure"] for a, b in zip(segments, segments[1:]))
        transfers = len(segments) - 1 if chronological else None
        if transfers is not None:
            evidence.append("complete_ordered_flight_segments")
        else:
            missing.append("complete_ordered_segments")
        stopovers = stopovers if known_stopovers and segments else None
        if stopovers is None:
            missing.append("stopover_count")
        kind, direct = category(transfers, stopovers)
        first, last = (segments[0], segments[-1]) if segments else ({}, {})
        policies = []
        for policy in item.get("policyinfo") or []:
            if not isinstance(policy, dict):
                continue
            cabins = policy.get("classinfor")
            cabin = None
            if isinstance(cabins, list) and cabins and all(isinstance(c, dict) and c.get("cgrd") is not None for c in cabins):
                grades = [c["cgrd"] for c in cabins]
                cabin = "economy" if all(g == 0 for g in grades) else "other"
            labels = " ".join(str(n.get("notecnt") or "") for n in policy.get("fnotelst") or [] if isinstance(n, dict) and n.get("notetype") in (None, 4))
            qty = policy.get("quantity")
            available = None
            if not isinstance(qty, bool) and str(qty).isdigit():
                available = int(qty) > 0
            elif "quantity" in policy and qty is None:
                available = False
            policies.append({"price": money(policy.get("tprice")), "price_basis": "source_policy_price_unverified",
                             "price_scope": "policy_component_unverified" if transfers else "single_flight_list_price",
                             "cabin": cabin, "cabin_label": labels, "available": available,
                             "availability_evidence": "quantity" if available is not None else "unknown"})
        value=FlightCandidate("ctrip", first.get("origin_airport"), last.get("destination_airport"),
                         first.get("departure", "")[:10] or None if first.get("departure") else None,
                         first.get("departure"), last.get("arrival"), "/".join(s.get("flight_no") or "?" for s in segments) or None,
                         "/".join(dict.fromkeys(s.get("airline") or "?" for s in segments)) or None,
                         kind, transfers, stopovers, direct, segments, policies, sorted(set(evidence)), sorted(set(missing))).to_dict()
        value["airport_change"] = any(a.get("destination_airport")!=b.get("origin_airport") for a,b in zip(segments,segments[1:]))
        candidates.append(value)
    return merge_candidates(candidates)


def tongcheng_candidates(obj):
    if not isinstance(obj, dict) or obj.get("success") is not True or str(obj.get("errorCode")) != "0" or not isinstance(obj.get("data"), dict):
        raise ValueError("response_unsuccessful_or_missing_flight_list")
    data = obj["data"]
    if isinstance(data.get("fps"), list):
        return tongcheng_connections(data)
    if not isinstance(data.get("fl"), list):
        raise ValueError("flight_list_missing")
    # Decode the response's filter labels rather than inventing a stop count.
    direct_codes = {(str(f.get("ft")), str(p.get("fc"))) for f in (data.get("fs") or []) + (data.get("cfs") or []) if isinstance(f, dict)
                    for p in f.get("fis") or [] if isinstance(p, dict) and p.get("fd") in ("仅看直飞", "直飞")}
    candidates = []
    for item in data["fl"]:
        if not isinstance(item, dict):
            continue
        dep, arr = datetime_text(item.get("dt")), datetime_text(item.get("at"))
        policies, direct_signal = [], False
        for policy in item.get("lps") or []:
            if not isinstance(policy, dict):
                continue
            for f in policy.get("fs") or []:
                if isinstance(f, dict) and any((str(f.get("ft")), str(code)) in direct_codes for code in f.get("fcs") or []):
                    direct_signal = True
            label = " ".join(str(p.get("td") or "") for p in policy.get("pts") or [] if isinstance(p, dict) and p.get("tt") == 2)
            cabin = "economy" if policy.get("ccid") == 1 and policy.get("dct") == 1 and "经济舱" in label else "other" if label and any(t in label for t in ("公务", "商务", "头等")) else None
            inventory = policy.get("not")
            available = None
            if inventory in (0, "0", -1, "-1"):
                available = False
            elif not isinstance(inventory, bool) and (str(inventory).isdigit() or inventory == "A"):
                available = str(inventory) != "0"
            policies.append({"price": money(policy.get("atp")), "price_basis": "source_policy_price_unverified", "cabin": cabin,
                             "price_scope": "single_flight_list_price",
                             "cabin_label": label, "available": available, "availability_evidence": "listed_inventory_hint" if available is not None else "unknown"})
        segment = {"origin_airport": item.get("dac"), "destination_airport": item.get("aac"), "flight_no": item.get("fn"),
                   "airline": item.get("asn") or item.get("ac"), "departure": dep, "arrival": arr, "transport": "flight"}
        complete = all(segment.get(k) for k in ("origin_airport", "destination_airport", "flight_no", "departure", "arrival")) and arr > dep
        transfers = 0 if complete else None
        stopovers = 0 if complete and direct_signal else None
        kind, direct = category(transfers, stopovers)
        evidence = ["response_filter_label_nonstop"] if stopovers == 0 else []
        missing = [] if stopovers == 0 else ["stopover_count"]
        candidates.append(FlightCandidate("tongcheng", item.get("dac"), item.get("aac"), dep[:10] if dep else None, dep, arr,
                         item.get("fn"), item.get("asn") or item.get("ac"), kind, transfers, stopovers, direct,
                         [segment], policies, evidence, missing))
    return merge_candidates(candidates)


def tongcheng_connections(data):
    candidates = []
    for item in data["fps"]:
        if not isinstance(item, dict):
            continue
        segments = [{"origin_airport": s.get("dac"), "destination_airport": s.get("aac"), "flight_no": s.get("fn"),
                     "airline": s.get("asn") or s.get("ac"), "departure": datetime_text(s.get("dt")), "arrival": datetime_text(s.get("at")),
                     "transport": "flight"} for s in item.get("ss") or [] if isinstance(s, dict)]
        complete = bool(segments) and all(all(s.get(k) for k in ("origin_airport", "destination_airport", "flight_no", "departure", "arrival")) for s in segments)
        ordered = complete and all(s["arrival"] > s["departure"] for s in segments) and all(a["arrival"] <= b["departure"] for a,b in zip(segments, segments[1:]))
        transfers = len(segments) - 1 if ordered else None
        # The endpoint gives complete connecting flights, but not a stopover
        # count inside each flight. Do not fill this absent field with zero.
        kind, direct = category(transfers, None)
        policies = []
        for p in item.get("lps") or []:
            if not isinstance(p, dict):
                continue
            label = " ".join(str(t.get("td") or "") for t in p.get("pts") or [] if isinstance(t,dict) and t.get("tt")==2)
            cabin = "economy" if p.get("ccid")==1 and "经济舱" in label else "other" if any(t in label for t in ("公务", "商务", "头等")) else None
            inventory = p.get("not")
            available = False if inventory in (0,"0",-1,"-1") else True if not isinstance(inventory,bool) and (str(inventory).isdigit() or inventory=="A") else None
            policies.append({"price": money(p.get("atp")), "price_basis": "source_policy_price_unverified", "price_scope": "itinerary_list_price",
                             "cabin": cabin, "cabin_label": label, "available": available, "availability_evidence": "listed_inventory_hint" if available is not None else "unknown"})
        first,last = (segments[0],segments[-1]) if segments else ({},{})
        value = FlightCandidate("tongcheng",first.get("origin_airport"),last.get("destination_airport"), first["departure"][:10] if first.get("departure") else None,
                                first.get("departure"),last.get("arrival"),"/".join(s.get("flight_no") or "?" for s in segments) or None,
                                "/".join(dict.fromkeys(s.get("airline") or "?" for s in segments)) or None,kind,transfers,None,direct,segments,policies,
                                ["complete_ordered_connecting_segments"] if ordered else [],["stopover_count"] if ordered else ["complete_ordered_segments","stopover_count"]).to_dict()
        value["transfer_city_name"] = item.get("sc")
        value["airport_change"] = any(a.get("destination_airport")!=b.get("origin_airport") for a,b in zip(segments,segments[1:]))
        candidates.append(value)
    return merge_candidates(candidates)


def merge_candidates(candidates):
    """One itinerary may occur repeatedly with different selling policies."""
    unique = {}
    for candidate in candidates:
        value = candidate.to_dict() if hasattr(candidate, "to_dict") else candidate
        key = json.dumps({k: value.get(k) for k in ("from_city", "to_city", "departure", "arrival", "flight_no", "segments")}, ensure_ascii=False, sort_keys=True)
        if key not in unique:
            unique[key] = value
        else:
            unique[key]["policies"].extend(value.get("policies", []))
    for value in unique.values():
        value["policies"] = list({json.dumps(p, sort_keys=True, ensure_ascii=False): p for p in value["policies"]}.values())
    return list(unique.values())


def parse_captured(platform, captured, origin, destination, date, cards):
    result = FlightSearchDetails(platform, origin, destination, date, rendered_cards=cards)
    from .international_flights import international_route
    international = international_route(origin, destination)
    parsed = []
    for record in captured:
        status = record.get("status", 200)
        result.http_statuses.append(status)
        if status != 200:
            result.errors.append("http_" + str(status))
            if international:
                parsed=[]
            continue
        try:
            obj = json.loads(record["text"])
            if international:
                from .international_flights import ctrip_candidates as ctrip_international, tongcheng_candidates as tongcheng_international
                values = ctrip_international(obj, origin, destination, date) if platform=="ctrip" else tongcheng_international(obj)
                # International polling results replace prior lists. Do not retain
                # a cheaper fare that disappeared from the latest snapshot.
                parsed = values
                continue
            parser = ctrip_candidates if platform == "ctrip" else tongcheng_candidates
            if platform == "tongcheng" and isinstance(obj.get("data"),dict) and any(obj["data"].get(k)!=v for k,v in (("d",origin),("a",destination),("dd",date))):
                raise ValueError("response_request_mismatch")
            parsed.extend(parser(obj))
        except (ValueError, TypeError, KeyError, AttributeError):
            result.errors.append("response_schema_unverified")
            if international:
                parsed=[]
    result.candidates = merge_candidates(parsed)
    if international:
        result.coverage = "international_itinerary_candidates"
    result.status = "candidates_received" if result.candidates else "unknown_or_failed"
    return result.to_dict()
