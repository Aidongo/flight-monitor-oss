#!/usr/bin/env python3
"""Reproduce the Google Flights internal search request observed on 2026-10-08.

Standard library + curl only. This is an experimental web endpoint, not a
supported public API. Missing prices and malformed results stay unknown.
"""
import base64
import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from urllib.parse import urlencode

ENDPOINT = "https://www.google.com/_/FlightsFrontendUi/data/travel.frontend.flights.FlightsFrontendService/GetShoppingResults"


def airports(text):
    values = list(dict.fromkeys(text.upper().split(",")))
    if not values or any(not re.fullmatch("[A-Z]{3}", value) for value in values):
        raise ValueError("Airport codes must be three letters, separated by commas")
    return values


def search_payload(origin, destination, travel_date, adults=1, cabin=1):
    date.fromisoformat(travel_date)
    if adults != 1:
        raise ValueError("This verified prototype supports one adult; multi-passenger price basis is unverified")
    if cabin not in (1, 2, 3, 4):
        raise ValueError("Cabin must be 1, 2, 3 or 4")
    segment = [None] * 15
    segment[0] = [[[code, 0] for code in origin]]
    segment[1] = [[[code, 0] for code in destination]]
    segment[3], segment[6], segment[14] = 2, travel_date, 3  # <= 1 stop, date, outbound
    main = [None] * 29
    main[2], main[4], main[5], main[6] = 2, [], cabin, [adults, 0, 0, 0]
    main[13], main[17], main[28] = [segment], 1, 0
    return [[], main, 2, 1, 0, 1]  # cheapest, include other flights


def form_body(payload):
    wrapped = [None, json.dumps(payload, separators=(",", ":"))]
    return urlencode({"f.req": json.dumps(wrapped, separators=(",", ":"))})


def response_payloads(text):
    text = text.lstrip()
    if "AF_initDataCallback" in text:
        key = re.search(r"key:\s*['\"]ds:1['\"]", text)
        data = text.find("data:", key.end()) if key else -1
        if data == -1:
            raise ValueError("Public search page returned no flight payload")
        value, _ = json.JSONDecoder().raw_decode(text, data + 5)
        yield value
        return
    if text.startswith(")]}'"):
        text = text[4:]
    decoder = json.JSONDecoder()
    offset, count = 0, 0
    while offset < len(text):
        while offset < len(text) and text[offset] in "0123456789 \r\n\t":
            offset += 1
        if offset >= len(text):
            break
        outer, offset = decoder.raw_decode(text, offset)
        if not isinstance(outer, list):
            raise ValueError("Unexpected RPC frame")
        for row in outer:
            if not isinstance(row, list) or not row or row[0] != "wrb.fr":
                continue
            if len(row) > 2 and isinstance(row[2], str):
                count += 1
                yield json.loads(row[2])
            else:
                raise ValueError("RPC rejected the request or returned no payload; HTTP 200 alone is insufficient")
    if not count:
        raise ValueError("No Google Flights RPC result in response")


def varint(data, offset):
    value = 0
    for shift in range(0, 70, 7):
        if offset >= len(data):
            raise ValueError("Incomplete protobuf")
        part = data[offset]
        offset += 1
        value |= (part & 127) << shift
        if part < 128:
            return value, offset
    raise ValueError("Invalid protobuf integer")


def proto_fields(data):
    offset = 0
    while offset < len(data):
        tag, offset = varint(data, offset)
        field, wire = tag >> 3, tag & 7
        if wire == 0:
            value, offset = varint(data, offset)
        elif wire == 2:
            length, offset = varint(data, offset)
            end = offset + length
            if end > len(data):
                raise ValueError("Invalid protobuf length")
            value, offset = data[offset:end], end
        elif wire in (1, 5):
            end = offset + (8 if wire == 1 else 4)
            if end > len(data):
                raise ValueError("Invalid fixed width protobuf field")
            value, offset = data[offset:end], end
        else:
            raise ValueError("Unsupported protobuf wire type")
        yield field, wire, value


def currency_from_token(token):
    if not isinstance(token, str):
        return None
    try:
        data = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        for field, wire, value in proto_fields(data):
            if field == 3 and wire == 2:
                for nested_field, nested_wire, nested in proto_fields(value):
                    if nested_field == 3 and nested_wire == 2:
                        currency = nested.decode("ascii")
                        return currency if re.fullmatch("[A-Z]{3}", currency) else None
    except (ValueError, UnicodeError):
        pass
    return None


def local_datetime(day, clock):
    if not isinstance(day, list) or len(day) != 3 or not isinstance(clock, list) or not 1 <= len(clock) <= 2:
        raise ValueError("Incomplete flight datetime")
    # Google encodes zero clock components as null or omits trailing zeroes.
    if any(type(v) is not int for v in day) or any(v is not None and type(v) is not int for v in clock):
        raise ValueError("Invalid datetime fields")
    return datetime(*day, clock[0] or 0, (clock[1] or 0) if len(clock) == 2 else 0).isoformat(timespec="minutes")


def decode_flights(text, origin, destination, travel_date, cabin=1, currency="CNY"):
    candidates, missing_price, rejected, row_count, seen = [], 0, [], 0, set()
    unpriced = []
    # Browser streaming responses contain interim boards and price metadata.
    # Use the final flight board, so stale provisional fares cannot become lows.
    selected = None
    for payload in response_payloads(text):
        if not isinstance(payload, list) or len(payload) < 4:
            raise ValueError("Google Flights search response shape changed")
        if any(isinstance(payload[i], list) for i in (2, 3)):
            selected = payload
    if selected is None:
        raise ValueError("Missing flight boards; cannot infer that the route has no flights")
    for payload in [selected]:
        boards = [payload[i] for i in (2, 3) if isinstance(payload[i], list)]
        if not boards or any(board and not isinstance(board[0], list) for board in boards):
            raise ValueError("Missing flight boards; cannot infer that the route has no flights")
        for board in boards:
            if not board:
                continue
            for raw in board[0]:
                row_count += 1
                try:
                    detail, price_block = raw[0], raw[1]
                    raw_legs = detail[2]
                    if not isinstance(raw_legs, list) or not 1 <= len(raw_legs) <= 2:
                        raise ValueError("More than one transfer or missing itinerary")
                    if len(detail) > 12 and detail[12] in (True, 1):
                        raise ValueError("Self-transfer quote excluded")
                    if len(raw) > 10 and raw[10] in (True, 1):
                        raise ValueError("Mixed cabin quote excluded")
                    legs = []
                    for leg in raw_legs:
                        if leg[16] != cabin:
                            raise ValueError("Cabin mismatch or unknown")
                        info = leg[22]
                        number = str(info[0]) + str(info[1])
                        if not re.fullmatch(r"(?:[A-Z]{2}|[A-Z][0-9]|[0-9][A-Z])\d{1,4}", number):
                            raise ValueError("Flight number unavailable")
                        legs.append({"flight_number": number, "airline": info[3] if len(info) > 3 else info[0], "origin": leg[3], "destination": leg[6], "departure": local_datetime(leg[20], leg[8]), "arrival": local_datetime(leg[21], leg[10]), "duration_minutes": leg[11]})
                    first, last = legs[0], legs[-1]
                    if first["origin"] not in origin or last["destination"] not in destination or first["departure"][:10] != travel_date:
                        raise ValueError("Route or departure date mismatch")
                    if len(legs) == 2 and legs[0]["destination"] != legs[1]["origin"]:
                        raise ValueError("Disconnected transfer itinerary")
                    if not isinstance(price_block, list) or not price_block or not isinstance(price_block[0], list):
                        raise ValueError("Malformed price block")
                    if not price_block[0]:
                        missing_price += 1
                        unpriced.append({"departure": first["departure"], "arrival": last["arrival"], "stops": len(legs)-1, "legs": legs})
                        continue
                    price = price_block[0][-1]
                    if type(price) not in (int, float) or price <= 0:
                        raise ValueError("Invalid price")
                    explicit_currency = currency_from_token(price_block[1] if len(price_block) > 1 else None)
                    if explicit_currency != currency:
                        raise ValueError("Currency mismatch or unknown")
                    minor = Decimal(str(price)) * 100
                    if not minor.is_finite() or minor != minor.to_integral_value():
                        raise ValueError("Invalid price precision")
                    identity = tuple((leg["flight_number"], leg["origin"], leg["destination"], leg["departure"]) for leg in legs)
                    identity += (int(minor),)
                    if identity in seen:
                        continue
                    seen.add(identity)
                    candidates.append({"price_minor": int(minor), "currency": explicit_currency, "price_basis": "single_adult", "stops": len(legs)-1, "departure": first["departure"], "arrival": last["arrival"], "duration_minutes": detail[9], "legs": legs, "source": "google_flights_page" if "AF_initDataCallback" in text else "google_flights_rpc", "tax_included": None, "baggage": None, "fare_rules": None})
                except (ValueError, TypeError, IndexError, KeyError) as error:
                    rejected.append(str(error))
    candidates.sort(key=lambda flight: (flight["price_minor"], flight["departure"]))
    status = "ok" if candidates else "partial" if row_count else "empty"
    return {"status": status, "coverage": "returned_candidates", "row_count": row_count, "priced_count": len(candidates), "missing_price_count": missing_price, "unpriced_flights": unpriced, "rejected_count": len(rejected), "rejection_reasons": sorted(set(rejected)), "flights": candidates}


def page_url(origin, destination, travel_date, cabin=1):
    def number(value):
        encoded = bytearray()
        while value >= 128:
            encoded.append((value & 127) | 128)
            value >>= 7
        return bytes(encoded) + bytes([value])
    def field(index, value):
        if isinstance(value, str):
            value = value.encode()
        if isinstance(value, bytes):
            return number(index * 8 + 2) + number(len(value)) + value
        return number(index * 8) + number(value)
    segment = field(2, travel_date) + field(5, 1)
    for index, codes in [(13, origin), (14, destination)]:
        for code in codes:
            segment += field(index, field(1, 1) + field(2, code))
    encoded = field(1, 28) + field(2, 2) + field(3, segment) + field(8, 1) + field(9, cabin) + field(14, 1) + field(19, 2)
    tfs = base64.urlsafe_b64encode(encoded).decode().rstrip("=")
    return "https://www.google.com/travel/flights?" + urlencode({"tfs": tfs, "hl": "zh-CN", "gl": "SG", "curr": "CNY"})
