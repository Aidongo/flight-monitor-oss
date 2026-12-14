"""Strict, credential-free extraction of authenticated flight list candidates.

The existing JiPiao FlightPrice is a route/date minimum, not a flight quote.
Flight quotes below require an actual list response AND a matching rendered card.
Neither list price nor availability hints establish a final bookable total.
"""
import re
from collections import Counter
from datetime import datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

PLATFORMS = ("ctrip", "tongcheng")
PRIMARY_PROVIDER, BACKUP_PROVIDER = PLATFORMS
DOMESTIC_AIRPORTS = frozenset(("SZX", "KMG", "PEK", "SHA", "PVG", "CAN", "HGH", "CTU", "CKG", "NKG", "WUH", "CSX", "XMN", "SYX", "HAK", "LJG", "DLU", "JHG", "DIG", "TCZ", "FOC"))
INTERNATIONAL_ROUTES = frozenset((("FOC","SIN"),("XMN","SIN"),("SIN","FOC"),("SIN","XMN")))
SUPPORTED_AIRPORTS = DOMESTIC_AIRPORTS | {"SIN"}
AIRPORT_TIMEZONES = {code:"Asia/Shanghai" for code in DOMESTIC_AIRPORTS | {"TFU","XIY","TAO","TNA","NGB","CGO","WNZ","HFE","NNG","HRB","DLC","SHE","TSN","WUX"}}
AIRPORT_TIMEZONES.update(SIN="Asia/Singapore", HKG="Asia/Hong_Kong", BKK="Asia/Bangkok", DMK="Asia/Bangkok", KUL="Asia/Kuala_Lumpur", TPE="Asia/Taipei", ICN="Asia/Seoul", SGN="Asia/Ho_Chi_Minh", HAN="Asia/Ho_Chi_Minh")
AIRPORT_TIMEZONES.update(CHC="Pacific/Auckland", ZQN="Pacific/Auckland", AKL="Pacific/Auckland", WLG="Pacific/Auckland", DUD="Pacific/Auckland",
                         SYD="Australia/Sydney", MEL="Australia/Melbourne", BNE="Australia/Brisbane", PER="Australia/Perth")
PROBE_AIRPORTS = DOMESTIC_AIRPORTS | {"SIN", "HKG", "CHC", "ZQN", "AKL", "WLG", "DUD", "SYD", "MEL", "BNE", "PER"}
PRICE_BASIS = "single_adult_list_price"
COVERAGE = "jipiao_domestic_itinerary_candidates"
INTERNATIONAL_COVERAGE = "jipiao_international_itinerary_candidates"


def supported_route(origin, destination):
    return (origin,destination) in INTERNATIONAL_ROUTES or (origin in DOMESTIC_AIRPORTS and destination in DOMESTIC_AIRPORTS)


def international_route(origin, destination):
    """Geography selects a parser, never grants a route permission."""
    return origin not in DOMESTIC_AIRPORTS or destination not in DOMESTIC_AIRPORTS


def price_minor(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        price = Decimal(str(value))
        minor = price * 100
        if not price.is_finite() or not 0 < price <= 50000 or minor != minor.to_integral_value():
            return None
        return int(minor)
    except (ValueError, TypeError, InvalidOperation):
        return None


def local_datetime(value, airport=None):
    if not isinstance(value, str):
        raise ValueError("missing local flight date/time")
    stamp = datetime.fromisoformat(value)
    name = AIRPORT_TIMEZONES.get(airport) if airport else "Asia/Shanghai"
    if name is None:
        raise ValueError("airport timezone unknown")
    zone = ZoneInfo(name)
    if stamp.tzinfo is not None:
        if airport is None or stamp.utcoffset() != stamp.replace(tzinfo=zone).utcoffset():
            raise ValueError("unexpected source timezone")
        return stamp.astimezone(zone)
    return stamp.replace(tzinfo=zone)


def matching_card(cards, number, departure, arrival, minor, provider):
    for card in cards:
        if card.get("times", [])[:2] != [departure.strftime("%H:%M"), arrival.strftime("%H:%M")]:
            continue
        if card.get("price_minor") != minor or card.get("stops") != 0 or card.get("currency_symbol") not in ("¥", "￥"):
            continue
        if provider == "tongcheng" and number not in card.get("flight_numbers", []):
            continue
        if card.get("unavailable"):
            continue
        return card
    return None


def transfer_city_key(city):
    """Country annotations may be visibly ellipsized; the city itself must be whole."""
    return re.split(r"[（(]", (city or "").removeprefix("中国"), maxsplit=1)[0].strip()


def transfer_city_matches(city, label, international=False):
    if not isinstance(city, str) or not city or not isinstance(label, str):
        return False
    if city in label:
        return True
    if not international:
        return False
    # Observed H5 labels render 悉尼(澳... and 奥克兰(... while the same
    # response names 悉尼(澳大利亚) and 奥克兰(新西兰). Accept only the complete
    # city word followed by an annotation/ellipsis/time boundary, never a
    # shortened city or arbitrary substring. Candidate uniqueness uses this
    # same key, so removing country text cannot merge ambiguous itineraries.
    key = transfer_city_key(city)
    return bool(key and re.search(r"(?<![\w\u4e00-\u9fff])" + re.escape(key) + r"(?:[（(]|\.{3}|…|\d+h|\n|$)", label))


def quote(provider, request, number, airline, departure, arrival, minor, queried_at, transfer_count=0):
    duration = (arrival - departure).total_seconds() / 60
    if not 0 < duration <= (10080 if transfer_count==1 else 1440) or departure.date().isoformat() != request["date"]:
        raise ValueError("invalid flight dates")
    if not isinstance(number, str) or len(number.split("/"))!=transfer_count+1 or any(not re.fullmatch(r"[A-Z0-9]{2}\d{2,5}",n) for n in number.split("/")):
        raise ValueError("invalid flight number")
    return {
        "source": "jipiao_" + provider, "provider": provider,
        "price_minor": minor, "currency": "CNY", "price_kind": "provider_quote",
        "price_basis": PRICE_BASIS, "currency_evidence": "domestic_zh_cn_rendered_yuan_list",
        "tax_included": None, "baggage": None, "fare_rules": None,
        "availability": "list_candidate_only", "restrictions_verified": False,
        "adults": 1, "cabin": "economy", "session_status": "verified",
        "queried_at": queried_at, "fetched_at": queried_at,
        "departure_date": departure.date().isoformat(), "departure_time": departure.strftime("%H:%M"),
        "arrival_date": arrival.date().isoformat(), "arrival_time": arrival.strftime("%H:%M"),
        "departure_minute": departure.hour * 60 + departure.minute,
        "departure_timezone": AIRPORT_TIMEZONES[request["origin"]], "arrival_timezone": AIRPORT_TIMEZONES[request["destination"]],
        "origin_airport": request["origin"], "destination_airport": request["destination"],
        "airline": airline, "flight_number": number, "duration_minutes": int(duration),
        "stops": transfer_count, "stops_evidence": "single_segment_and_rendered_direct_card" if transfer_count==0 else "jipiao_complete_connecting_segments_and_rendered_card",
        "transfer_info": None, "transport": "jipiao_saved_session",
    }


def extract_ctrip(obj, request, cards, queried_at):
    if not isinstance(obj, dict) or obj.get("ResponseStatus", {}).get("Ack") != "Success" or obj.get("rlt") != 0:
        raise ValueError("ctrip response unsuccessful")
    items = obj.get("fltitem")
    if not isinstance(items, list):
        raise ValueError("ctrip flight list missing")
    flights, rejected = [], 0
    for item in items:
        if not isinstance(item, dict):
            rejected += 1
            continue
        segments = item.get("mutilstn")
        # Connections have additional pricing components; do not substitute
        # their tprice for a validated complete itinerary quote.
        if item.get("segtpe") != 1 or not isinstance(segments, list) or len(segments) != 1:
            continue
        try:
            segment = segments[0]
            if "fsitem" not in segment or segment["fsitem"] not in (None, []):
                raise ValueError("stop count unavailable or intermediate stop")
            if segment.get("traininfor") or segment.get("BusInfor"):
                raise ValueError("non-flight segment")
            if segment.get("dportinfo", {}).get("aport") != request["origin"] or segment.get("aportinfo", {}).get("aport") != request["destination"]:
                raise ValueError("airport mismatch")
            number = segment["basinfo"]["flgno"]
            departure = local_datetime(segment["dateinfo"]["ddate"])
            arrival = local_datetime(segment["dateinfo"]["adate"])
            policies = item.get("policyinfo", [])
            found = False
            for policy in policies:
                if not isinstance(policy, dict):
                    continue
                cabins = policy.get("classinfor", [])
                if len(cabins) != 1 or cabins[0].get("cgrd") != 0:
                    continue
                labels = " ".join(str(n.get("notecnt") or "") for n in policy.get("fnotelst", []) if isinstance(n, dict))
                if "经济舱" not in labels or any(s in labels for s in ("超级经济", "高端经济", "公务", "商务", "头等")):
                    continue
                quantity = policy.get("quantity")
                if isinstance(quantity, bool) or not str(quantity).isdigit() or int(quantity) <= 0:
                    continue
                minor = price_minor(policy.get("tprice"))
                if minor is None or not matching_card(cards, number, departure, arrival, minor, "ctrip"):
                    continue
                flights.append(quote("ctrip", request, number, segment["basinfo"].get("aircode", ""), departure, arrival, minor, queried_at))
                found = True
            if not found:
                rejected += 1
        except (KeyError, ValueError, TypeError, AttributeError):
            rejected += 1
    return flights, {"listed_itineraries": len(items), "rejected_direct_candidates": rejected}


def extract_tongcheng(obj, request, cards, queried_at):
    if not isinstance(obj, dict) or obj.get("success") is not True or str(obj.get("errorCode")) != "0":
        raise ValueError("tongcheng response unsuccessful")
    data = obj.get("data")
    if not isinstance(data, dict) or any(data.get(k) != request[v] for k, v in (("d", "origin"), ("a", "destination"), ("dd", "date"))):
        raise ValueError("tongcheng route/date mismatch")
    items = data.get("fl")
    if not isinstance(items, list):
        raise ValueError("tongcheng flight list missing")
    flights, rejected = [], 0
    for item in items:
        try:
            if item.get("dac") != request["origin"] or item.get("aac") != request["destination"]:
                raise ValueError("airport mismatch")
            number = item["fn"]
            departure, arrival = local_datetime(item["dt"]), local_datetime(item["at"])
            found = False
            for policy in item.get("lps", []):
                labels = " ".join(str(n.get("td") or "") for n in policy.get("pts", []) if isinstance(n, dict))
                if policy.get("ccid") != 1 or policy.get("dct") != 1 or "经济舱" not in labels or any(s in labels for s in ("超级经济", "高端经济", "公务", "商务", "头等")):
                    continue
                # 'brs.al' is a baggage allowance, not a seat count. Only a
                # displayed, available flight card validates the list candidate.
                if policy.get("not") in (None, "", "0", 0, "-1", -1):
                    continue
                minor = price_minor(policy.get("atp"))
                if minor is None or not matching_card(cards, number, departure, arrival, minor, "tongcheng"):
                    continue
                flights.append(quote("tongcheng", request, number, item.get("asn", ""), departure, arrival, minor, queried_at))
                found = True
            if not found:
                rejected += 1
        except (KeyError, ValueError, TypeError, AttributeError):
            rejected += 1
    return flights, {"listed_itineraries": len(items), "rejected_direct_candidates": rejected}


def valid_live_quote(value, request, session, started_at, now):
    """Host-side check: malformed/stale/unverified child output never reaches best."""
    if not isinstance(value, dict) or session != "verified" or value.get("session_status") != "verified":
        return False
    if value.get("source") != "jipiao_" + request["provider"] or value.get("provider") != request["provider"]:
        return False
    if value.get("currency") != "CNY" or value.get("price_kind") != "provider_quote" or value.get("price_basis") != PRICE_BASIS or value.get("adults") != 1 or value.get("cabin") != "economy" or value.get("stops") not in (0,1):
        return False
    if type(value.get("price_minor")) is not int or price_minor(Decimal(value["price_minor"]) / 100) != value["price_minor"]:
        return False
    if value.get("origin_airport") != request["origin"] or value.get("destination_airport") != request["destination"] or value.get("departure_date") != request["date"]:
        return False
    try:
        fetched = datetime.fromisoformat(value["fetched_at"])
        if fetched.tzinfo is None or not started_at <= fetched <= now:
            return False
        international = international_route(request["origin"], request["destination"])
        if value.get("departure_timezone") != AIRPORT_TIMEZONES.get(request["origin"]) or value.get("arrival_timezone") != AIRPORT_TIMEZONES.get(request["destination"]):
            return False
        if international and (value.get("market")!="international" or value.get("source_currency")!="CNY" or value.get("currency_evidence") not in ("source_policy_currency","tongcheng_iflight_cny_market") or value.get("tax_included") is not True):
            return False
        depart = local_datetime(value["departure_date"] + " " + value["departure_time"], request["origin"])
        arrive = local_datetime(value["arrival_date"] + " " + value["arrival_time"], request["destination"])
        if value["stops"] == 1:
            segments = value.get("segments")
            if (value.get("provider") != "tongcheng" and not international) or value.get("source_price_scope") != "itinerary_list_price" or value.get("transfer_count") != 1 or value.get("is_direct") is not False or value.get("itinerary_type") != "connecting" or not isinstance(segments,list) or len(segments)!=2:
                return False
            times = [(local_datetime(s["departure"],s["origin_airport"]),local_datetime(s["arrival"],s["destination_airport"])) for s in segments]
            if not (segments[0]["origin_airport"]==request["origin"] and segments[-1]["destination_airport"]==request["destination"] and segments[0]["destination_airport"]==segments[1]["origin_airport"] and all(a<b for a,b in times) and times[0][1]<=times[1][0]):
                return False
            if value.get("stops_evidence")!="jipiao_complete_connecting_segments_and_rendered_card":
                return False
            return (0<(arrive-depart).total_seconds()<=604800 and value["departure_minute"]==depart.hour*60+depart.minute and depart==times[0][0] and arrive==times[-1][1]
                    and value["flight_number"]=="/".join(s["flight_no"] for s in segments))
        if value.get("structure_source")=="jipiao" and (value.get("transfer_count")!=0 or value.get("stopover_count")!=0 or value.get("is_direct") is not True or value.get("itinerary_type")!="nonstop"):
            return False
        if international:
            segments=value.get("segments")
            if value.get("source_price_scope")!="itinerary_list_price" or not isinstance(segments,list) or len(segments)!=1:
                return False
            segment=segments[0]
            if segment.get("origin_airport")!=request["origin"] or segment.get("destination_airport")!=request["destination"] or segment.get("flight_no")!=value["flight_number"] or local_datetime(segment["departure"],request["origin"])!=depart or local_datetime(segment["arrival"],request["destination"])!=arrive:
                return False
        return (0 < (arrive - depart).total_seconds() <= 86400
                and value["departure_minute"] == depart.hour * 60 + depart.minute
                and bool(re.fullmatch(r"[A-Z0-9]{2}\d{2,5}", value["flight_number"]))
                and value.get("stops_evidence") == "single_segment_and_rendered_direct_card")
    except (KeyError, ValueError, TypeError):
        return False


def extract_detail_candidates(search, request, queried_at):
    """Consume JiPiao's formal metadata, separating filtering from unknown data."""
    candidates, cards = search.get("candidates", []), search.get("rendered_cards", [])
    filtered, unverified, accepted, types = Counter(), Counter(), Counter(), Counter()
    issues, flights = [], []
    def reject(c, reason, normal=False):
        (filtered if normal else unverified)[reason] += 1
        if not normal:
            minute = None
            try:
                dt=local_datetime(c["departure"],request["origin"]);minute=dt.hour*60+dt.minute
            except (KeyError,TypeError,ValueError):pass
            issues.append({"reason":reason,"flight_number":c.get("flight_no"),"departure_minute":minute,
                           "transfer_count":c.get("transfer_count"),"itinerary_type":c.get("itinerary_type", "unknown")})
    signatures = Counter((c.get("departure"),c.get("arrival"),transfer_city_key(c.get("transfer_city_name"))) for c in candidates if c.get("transfer_count")==1)
    direct_signatures = Counter((c.get("departure"),c.get("arrival"),minor) for c in candidates if c.get("market")=="international" and c.get("transfer_count")==0
                                for minor in {price_minor(p.get("price")) for p in c.get("policies",[]) if p.get("available") is True and p.get("cabin")=="economy"})
    for c in candidates:
        types[c.get("itinerary_type","unknown")]+=1
        if c.get("platform") not in (None,request["provider"]):
            reject(c,"provider_mismatch");continue
        if c.get("from_city") and c.get("to_city") and (c["from_city"]!=request["origin"] or c["to_city"]!=request["destination"]):
            reject(c,"airport_not_selected",True);continue
        if c.get("depart_date") and c["depart_date"]!=request["date"]:
            reject(c,"date_not_selected",True);continue
        if any(s.get("transport") not in (None,"flight") for s in c.get("segments",[])):
            reject(c,"non_flight_transport",True);continue
        try:
            dep,arr=local_datetime(c["departure"],request["origin"]),local_datetime(c["arrival"],request["destination"])
        except (KeyError,ValueError,TypeError):
            reject(c,"date_time_missing");continue
        if not c.get("from_city") or not c.get("to_city") or not c.get("flight_no"):
            reject(c,"flight_fields_missing");continue
        count=c.get("transfer_count")
        if c.get("itinerary_type")=="stopover":
            reject(c,"stopover_not_selected",True);continue
        if c.get("airport_change"):
            reject(c,"airport_change_not_selected",True);continue
        if type(count) is int and count>1:
            reject(c,"more_than_one_transfer",True);continue
        if count not in (0,1) or (count==0 and (c.get("is_direct") is not True or c.get("stopover_count")!=0 or c.get("itinerary_type")!="nonstop")):
            reject(c,"stop_type_unknown");continue
        if len(c.get("segments",[]))!=count+1:
            reject(c,"flight_fields_missing");continue
        international = c.get("market") == "international"
        policies = [p for p in c.get("policies",[]) if p.get("cabin")=="economy"]
        if not policies:
            if any(p.get("cabin") is None for p in c.get("policies",[])):
                reject(c,"cabin_unknown")
            else:reject(c,"no_economy_policy",True)
            continue
        available=[p for p in policies if p.get("available") is True]
        if not available:
            if any(p.get("available") is None for p in policies):reject(c,"inventory_unknown")
            else:reject(c,"no_available_economy_policy",True)
            continue
        if count==1 and not any(p.get("price_scope")=="itinerary_list_price" for p in available):
            reject(c,"full_itinerary_price_unverified");continue
        if count==1 and signatures[(c.get("departure"),c.get("arrival"),transfer_city_key(c.get("transfer_city_name")))]!=1:
            reject(c,"ambiguous_itinerary");continue
        found=False
        eligible_cards=[]
        for card in cards:
            if card.get("times",[])[:2]!=[dep.strftime("%H:%M"),arr.strftime("%H:%M")] or card.get("currency_symbol") not in ("¥","￥") or card.get("unavailable"):
                continue
            kind=card.get("itinerary_type") or ("nonstop" if card.get("stops")==0 else "unknown")
            if kind!=c["itinerary_type"]:continue
            if request["provider"]=="tongcheng" and count==0 and c["flight_no"] not in card.get("flight_numbers",[]):continue
            if count==1:
                city=c.get("transfer_city_name")
                if not transfer_city_matches(city, card.get("transfer_label", ""), international) or signatures[(c.get("departure"),c.get("arrival"),transfer_city_key(city))]!=1:continue
                if not international and dep.date()!=arr.date() and f"{arr.month}月{arr.day}日"!=card.get("arrival_day_label"):continue
            if international and (arr.date()-dep.date()).days != card.get("arrival_day_offset",0):continue
            eligible_cards.append(card)
        reason="page_card_not_captured" if not eligible_cards else "price_display_mismatch"
        for policy in available:
            if international and policy.get("currency") != "CNY":
                reason="currency_unverified";continue
            if international and (policy.get("price_scope")!="itinerary_list_price" or policy.get("tax_included") is not True or policy.get("currency_evidence") not in ("source_policy_currency","tongcheng_iflight_cny_market")):
                reason="full_itinerary_price_unverified";continue
            minor=price_minor(policy.get("price"))
            if minor is None:
                reason="price_missing";continue
            if international and count==0 and direct_signatures[(c.get("departure"),c.get("arrival"),minor)]!=1:
                reason="ambiguous_itinerary";continue
            matched=next((card for card in eligible_cards if minor in ([card.get("price_minor")]+card.get("displayed_prices_minor",[]))),None)
            if not matched:continue
            try:
                q=quote(request["provider"],request,c["flight_no"],c.get("airline"),dep,arr,minor,queried_at,transfer_count=count)
            except ValueError:
                reason="flight_fields_missing";continue
            if count==1:
                q["transfer_info"]=c["segments"][0]["destination_airport"]
            q.update(itinerary_type=c["itinerary_type"],transfer_count=count,stopover_count=c.get("stopover_count"),is_direct=c.get("is_direct"),segments=c["segments"],
                     structure_source="jipiao",structure_evidence=c.get("evidence",[]),source_price_scope=policy.get("price_scope"))
            if international:
                q.update(market="international",source_currency=policy["currency"],currency_evidence=policy.get("currency_evidence"),tax_included=policy.get("tax_included"))
            q["display_price_basis"]="primary_list_price" if matched.get("price_minor")==minor else "displayed_original_price"
            if matched.get("price_minor") and matched["price_minor"]<minor:
                q["visible_promotion_price_minor"]=matched["price_minor"]
                q["promotion_conditions_verified"]=False
            flights.append(q);found=True
        if found:accepted[c["itinerary_type"]]+=1
        else:reject(c,reason)
    diagnostics={"candidate_count":len(candidates),"itinerary_counts":dict(types),"accepted_counts":dict(accepted),
                 "filtered_counts":dict(filtered),"unverified_counts":dict(unverified),"unverified":issues,
                 "rendered_cards":len(cards),"structure_source":"jipiao"}
    return flights,diagnostics


REASON_LABELS={"airport_not_selected":"机场不符", "date_not_selected":"日期不符", "stopover_not_selected":"经停航班", "airport_change_not_selected":"需要更换中转机场", "non_flight_transport":"包含其他交通方式", "more_than_one_transfer":"超过一次中转",
               "no_economy_policy":"无经济舱政策", "no_available_economy_policy":"经济舱政策不可用", "date_time_missing":"缺少日期或时间", "flight_fields_missing":"缺少航班字段",
               "stop_type_unknown":"直飞／中转信息未确认", "cabin_unknown":"舱位未确认", "inventory_unknown":"余票提示未确认", "full_itinerary_price_unverified":"中转整程价格未校验",
               "page_card_not_captured":"页面未覆盖候选", "price_display_mismatch":"接口价与展示价未匹配", "price_missing":"缺少有效票价", "ambiguous_itinerary":"页面候选无法唯一对应航段", "provider_mismatch":"渠道字段不符", "currency_unverified":"币种未确认为人民币"}
