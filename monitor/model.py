"""Validated trip configuration and independent comparison units."""
import hashlib
import json
import re
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_WINDOWS = [
    {"label": "凌晨", "start": 0, "end": 360},
    {"label": "上午", "start": 360, "end": 720},
    {"label": "下午", "start": 720, "end": 1020},
    {"label": "晚间", "start": 1020, "end": 1440},
]
_CITIES = [
    ("福州", "Asia/Shanghai", ["FOC"]), ("厦门", "Asia/Shanghai", ["XMN"]),
    ("新加坡", "Asia/Singapore", ["SIN"]), ("北京", "Asia/Shanghai", ["PEK", "PKX"]),
    ("上海", "Asia/Shanghai", ["SHA", "PVG"]), ("广州", "Asia/Shanghai", ["CAN"]),
    ("深圳", "Asia/Shanghai", ["SZX"]), ("杭州", "Asia/Shanghai", ["HGH"]),
    ("成都", "Asia/Shanghai", ["CTU", "TFU"]), ("重庆", "Asia/Shanghai", ["CKG"]),
    ("南京", "Asia/Shanghai", ["NKG"]), ("西安", "Asia/Shanghai", ["XIY"]),
    ("香港", "Asia/Hong_Kong", ["HKG"]), ("台北", "Asia/Taipei", ["TPE", "TSA"]),
    ("东京", "Asia/Tokyo", ["NRT", "HND"]), ("大阪", "Asia/Tokyo", ["KIX", "ITM"]),
    ("首尔", "Asia/Seoul", ["ICN", "GMP"]), ("曼谷", "Asia/Bangkok", ["BKK", "DMK"]),
    ("吉隆坡", "Asia/Kuala_Lumpur", ["KUL", "SZB"]), ("伦敦", "Europe/London", ["LHR", "LGW", "STN", "LTN", "LCY"]),
    ("纽约", "America/New_York", ["JFK", "EWR", "LGA"]), ("洛杉矶", "America/Los_Angeles", ["LAX"]),
    ("巴黎", "Europe/Paris", ["CDG", "ORY"]), ("悉尼", "Australia/Sydney", ["SYD"]),
    ("基督城", "Pacific/Auckland", ["CHC"]), ("皇后镇", "Pacific/Auckland", ["ZQN"]),
    ("奥克兰", "Pacific/Auckland", ["AKL"]),
]
CITIES = [{"name": n, "timezone": tz, "airports": airports} for n, tz, airports in _CITIES]
CATALOG = {c["name"]: c for c in CITIES}
for city in CITIES:
    for code in city["airports"]:
        CATALOG[code] = {**city, "name": code, "airports": [code]}


def utcnow():
    return datetime.now(timezone.utc)


def iso(value=None):
    return (value or utcnow()).astimezone(timezone.utc).isoformat(timespec="seconds")


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def minute(value, allow_end=False):
    if isinstance(value, int) and not isinstance(value, bool):
        result = value
    elif isinstance(value, str):
        try:
            hour, mins = map(int, value.split(":"))
        except (ValueError, AttributeError):
            raise ValueError("时间格式应为 HH:MM")
        if mins < 0 or mins >= 60 or hour < 0 or hour > 24 or (hour == 24 and mins):
            raise ValueError("时间超出有效范围")
        result = hour * 60 + mins
    else:
        raise ValueError("时间格式无效")
    if result < 0 or result > (1440 if allow_end else 1439):
        raise ValueError("时间超出有效范围")
    return result


def normalize_location(value):
    if isinstance(value, str):
        key = value.strip()
        if key not in CATALOG:
            raise ValueError(f"城市 {key} 的时区未配置，请在高级配置中提供 name、timezone 和 airports")
        value = CATALOG[key]
    if not isinstance(value, dict):
        raise ValueError("城市格式无效")
    name = str(value.get("name", "")).strip()
    tz = str(value.get("timezone", ""))
    if not name or len(name) > 80:
        raise ValueError("城市名称不能为空且不能超过 80 字")
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"无效时区：{tz}")
    airports = value.get("airports", [])
    if not isinstance(airports, list) or any(not isinstance(a, str) or len(a) != 3 or not a.isascii() or not a.isalpha() for a in airports):
        raise ValueError("机场代码应为三个英文字母")
    return {"name": name, "timezone": tz, "airports": sorted(set(a.upper() for a in airports))}


def normalize_windows(values):
    if not isinstance(values, list) or not 1 <= len(values) <= 8:
        raise ValueError("至少选择一个时间段，最多八个")
    result = []
    for value in values:
        if not isinstance(value, dict):
            raise ValueError("时间段格式无效")
        start, end = minute(value.get("start")), minute(value.get("end"), True)
        if start >= end:
            raise ValueError("时间段结束必须晚于开始；跨午夜需拆成两个区间")
        result.append({"label": str(value.get("label") or f"{start // 60:02}:{start % 60:02}–{end // 60:02}:{end % 60:02}")[:40], "start": start, "end": end})
    result.sort(key=lambda w: w["start"])
    if any(a["end"] > b["start"] for a, b in zip(result, result[1:])):
        raise ValueError("同一方向的时间段不得重叠")
    return result


def normalize_config(payload):
    if not isinstance(payload, dict):
        raise ValueError("行程配置应为对象")
    try:
        adults = int(payload.get("adults", 1))
    except (ValueError, TypeError):
        raise ValueError("成人数应为整数")
    if isinstance(payload.get("adults"), bool) or str(payload.get("adults", adults)) not in (str(adults),) or not 1 <= adults <= 9:
        raise ValueError("成人数应为 1 至 9 的整数")
    cabin = payload.get("cabin", "economy")
    if cabin not in ("economy", "premium_economy", "business", "first"):
        raise ValueError("舱位无效")
    if payload.get("currency", "CNY") != "CNY":
        raise ValueError("当前监控按 CNY 记录，暂不混合其他币种")
    data_source = payload.get("data_source", "jipiao")
    if not isinstance(data_source, str) or not re.fullmatch(r"[a-z][a-z0-9_:-]{0,63}", data_source):
        raise ValueError("数据源无效")
    legs = payload.get("legs")
    if not isinstance(legs, list) or not 1 <= len(legs) <= 2:
        raise ValueError("行程需要一个或两个出行方向")
    cleaned = []
    for index, leg in enumerate(legs):
        if not isinstance(leg, dict):
            raise ValueError("出行方向配置无效")
        try:
            departure_date = date.fromisoformat(leg["date"]).isoformat()
        except (KeyError, ValueError, TypeError):
            raise ValueError("出发日期应为 YYYY-MM-DD")
        locations = {}
        for key in ("origins", "destinations"):
            values = leg.get(key)
            if not isinstance(values, list) or not 1 <= len(values) <= 5:
                raise ValueError("每个方向需要 1 至 5 个出发和到达城市")
            locs = [normalize_location(v) for v in values]
            locations[key] = list({canonical(v): v for v in locs}.values())
        if any(o["name"] == d["name"] for o in locations["origins"] for d in locations["destinations"]):
            raise ValueError("出发与到达城市不能相同")
        stops = leg.get("stops", payload.get("stops", [0, 1]))
        if not isinstance(stops, list) or not stops or any(type(s) is not int or s not in (0, 1) for s in stops):
            raise ValueError("中转类型只支持 0（直飞）和 1（一次中转）")
        cleaned.append({"label": str(leg.get("label") or ("去程" if index == 0 else "返程"))[:40], "date": departure_date, **locations, "windows": normalize_windows(leg.get("windows", payload.get("windows", DEFAULT_WINDOWS))), "stops": sorted(set(stops))})
    if len(cleaned) == 2 and cleaned[1]["date"] < cleaned[0]["date"]:
        raise ValueError("返程日期不能早于去程")
    config = {"adults": adults, "cabin": cabin, "currency": "CNY", "price_kind": "provider_quote", "data_source": data_source, "legs": cleaned}
    if len(make_jobs(config, include_expired=True)) > 256:
        raise ValueError("单行程最多 256 个比较单元，请减少城市或时间段")
    return config


def make_jobs(config, now=None, include_expired=False):
    now = now or utcnow()
    jobs, seen = [], set()
    for index, leg in enumerate(config["legs"]):
        for origin in leg["origins"]:
            local = now.astimezone(ZoneInfo(origin["timezone"]))
            expired_date = date.fromisoformat(leg["date"]) < local.date()
            for destination in leg["destinations"]:
                for window in leg["windows"]:
                    if not include_expired and (expired_date or (leg["date"] == local.date().isoformat() and window["end"] <= local.hour * 60 + local.minute)):
                        continue
                    for stops in leg["stops"]:
                        job = {"leg_index": index, "leg_label": leg["label"], "origin": origin, "destination": destination, "date": leg["date"], "window": window, "stops": stops, "adults": config["adults"], "cabin": config["cabin"], "currency": config["currency"], "price_kind": config["price_kind"]}
                        # Preserve old key hashes for configurations saved before sources were explicit.
                        if "data_source" in config:
                            job["data_source"] = config["data_source"]
                        comparison = {k: v for k, v in job.items() if k not in ("leg_index", "leg_label")}
                        comparison["window"] = {k: v for k, v in window.items() if k != "label"}
                        key = hashlib.sha256(canonical(comparison).encode()).hexdigest()
                        if key not in seen:
                            jobs.append({**job, "key": key})
                            seen.add(key)
    return jobs


def route_key(job):
    """A route fetch supplies all selected windows and stop buckets in one cycle."""
    return canonical({key: job[key] for key in ("origin", "destination", "date", "adults", "cabin", "currency", "price_kind")})


def comparison_config(config):
    """Display labels never change a price namespace or restart monitoring."""
    result = json.loads(canonical(config))
    for leg in result["legs"]:
        leg.pop("label", None)
        for window in leg["windows"]:
            window.pop("label", None)
    return canonical(result)
