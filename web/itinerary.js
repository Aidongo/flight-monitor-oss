"use strict";

// Presentation helpers for verified quotes; never fill missing intermediate times.
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.FlightItinerary = api;
})(typeof window !== "undefined" ? window : {}, function () {
  function readTimestamp(value) {
    if (typeof value !== "string") return null;
    const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?(Z|[+-]\d{2}:\d{2})$/.exec(value);
    if (!match) return null;
    const [, year, month, day, hour, minute, second = "00", offset] = match;
    const date = new Date(Date.UTC(+year, +month - 1, +day));
    const offsetHour = offset === "Z" ? 0 : +offset.slice(1, 3);
    const offsetMinute = offset === "Z" ? 0 : +offset.slice(4, 6);
    if (date.getUTCFullYear() !== +year || date.getUTCMonth() !== +month - 1 || date.getUTCDate() !== +day || +hour > 23 || +minute > 59 || +second > 59 || offsetHour > 14 || offsetMinute > 59 || (offsetHour === 14 && offsetMinute !== 0)) return null;
    const instant = Date.parse(value);
    if (!Number.isFinite(instant)) return null;
    return { value, instant, date: value.slice(0, 10), time: hour + ":" + minute, timezone: "UTC" + (offset === "Z" ? "+00:00" : offset) };
  }

  function difference(start, end) {
    return start && end ? (end.instant - start.instant) / 60000 : null;
  }

  function build(segments, expected = {}) {
    const result = { status: "partial", legs: [], connections: [], totalMinutes: null, flightMinutes: null, waitMinutes: null, parts: [] };
    if (!Array.isArray(segments) || !segments.length) return result;
    result.legs = segments.map(segment => {
      const departure = readTimestamp(segment.departure);
      const arrival = readTimestamp(segment.arrival);
      return { ...segment, departure, arrival, minutes: difference(departure, arrival) };
    });
    const first = result.legs[0], last = result.legs[result.legs.length - 1];
    const total = difference(first.departure, last.arrival);
    let invalid = Boolean(
      (expected.origin && first.origin !== expected.origin) ||
      (expected.destination && last.destination !== expected.destination) ||
      (Number.isInteger(expected.stops) && result.legs.length !== expected.stops + 1) ||
      (total !== null && total <= 0)
    );
    for (let i = 0; i < result.legs.length; i++) {
      const leg = result.legs[i];
      if (!leg.origin || !leg.destination || (leg.minutes !== null && leg.minutes <= 0)) invalid = true;
      if (!i) continue;
      const previous = result.legs[i - 1];
      const minutes = difference(previous.arrival, leg.departure);
      if (previous.destination !== leg.origin || (minutes !== null && minutes < 0)) invalid = true;
      result.connections.push({ airport: leg.origin, arrival: previous.arrival, departure: leg.departure, minutes, overnight: Boolean(previous.arrival && leg.departure && previous.arrival.date !== leg.departure.date) });
    }
    if (invalid) {
      result.status = "invalid";
      result.legs.forEach(leg => { leg.minutes = null; });
      result.connections.forEach(connection => { connection.minutes = null; connection.overnight = false; });
      return result;
    }
    result.totalMinutes = total;
    const allFlights = result.legs.every(leg => leg.minutes !== null);
    const allWaits = result.connections.every(connection => connection.minutes !== null);
    result.flightMinutes = allFlights ? result.legs.reduce((sum, leg) => sum + leg.minutes, 0) : null;
    result.waitMinutes = allWaits ? result.connections.reduce((sum, connection) => sum + connection.minutes, 0) : null;
    if (allFlights && allWaits) {
      result.status = "complete";
      result.legs.forEach((leg, index) => {
        result.parts.push({ type: "flight", minutes: leg.minutes });
        if (result.connections[index]) result.parts.push({ type: "wait", minutes: result.connections[index].minutes });
      });
    }
    return result;
  }

  function formatMinutes(value) {
    if (!Number.isFinite(value) || value < 0) return "待确认";
    const minutes = Math.round(value), hours = Math.floor(minutes / 60), remainder = minutes % 60;
    return (hours ? hours + "小时" : "") + (remainder || !hours ? remainder + "分" : "");
  }

  // This is a local calendar difference, intentionally separate from elapsed time.
  function dayOffset(timestamp, baseDate) {
    const parsed = readTimestamp(timestamp);
    if (!parsed || !readTimestamp(baseDate + "T00:00:00Z")) return null;
    return Math.round((Date.parse(parsed.date + "T00:00:00Z") - Date.parse(baseDate + "T00:00:00Z")) / 86400000);
  }


  const airportZones = { SIN: "Asia/Singapore", HKG: "Asia/Hong_Kong", KUL: "Asia/Kuala_Lumpur", FOC: "Asia/Shanghai", XMN: "Asia/Shanghai", CAN: "Asia/Shanghai", HGH: "Asia/Shanghai", SZX: "Asia/Shanghai" };
  function inTimezone(value, zone) {
    if (readTimestamp(value)) return value;
    if (!zone || typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?$/.test(value)) return null;
    const wall = readTimestamp(value + "Z");
    if (!wall) return null;
    try {
      const formatter = new Intl.DateTimeFormat("en-CA", { timeZone: zone, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" });
      const local = instant => Object.fromEntries(formatter.formatToParts(new Date(instant)).filter(part => part.type !== "literal").map(part => [part.type, part.value]));
      const offsetAt = instant => {
        const p = local(instant);
        return (Date.UTC(+p.year, +p.month-1, +p.day, +p.hour, +p.minute, +p.second) - instant) / 60000;
      };
      const offsets = new Set([-86400000, 0, 86400000].map(shift => offsetAt(wall.instant + shift)));
      const matches = [...offsets].filter(offset => {
        const p = local(wall.instant - offset * 60000);
        return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}:${p.second}` === value.padEnd(19, ":00");
      });
      // A repeated daylight-saving time is ambiguous, so keep it unknown.
      if (matches.length !== 1) return null;
      const offset = matches[0], magnitude = Math.abs(offset);
      const suffix = (offset >= 0 ? "+" : "-") + String(Math.floor(magnitude/60)).padStart(2,"0") + ":" + String(magnitude%60).padStart(2,"0");
      return value + suffix;
    } catch { return null; }
  }
  function fromQuote(quote, job = {}) {
    if (!quote) return build([]);
    const raw = Array.isArray(quote.segments) ? quote.segments : Array.isArray(quote.flight_segments) ? quote.flight_segments : [];
    const codes = location => Array.isArray(location?.airports) ? location.airports : [];
    const origin = quote.origin_airport, destination = quote.destination_airport;
    const topDateTime = side => quote[side + "_date"] && quote[side + "_time"] ? quote[side + "_date"] + "T" + quote[side + "_time"] : null;
    const zoneFor = (code, explicit) => explicit || (codes(job.origin).includes(code) ? job.origin.timezone : codes(job.destination).includes(code) ? job.destination.timezone : null) || airportZones[code];
    const entries = raw.length ? raw : quote.stops === 0 && origin && destination ? [{ origin_airport: origin, destination_airport: destination, departure: topDateTime("departure"), arrival: topDateTime("arrival"), flight_no: quote.flight_number, airline: quote.airline }] : [];
    const legs = entries.map((segment, index) => {
      if (!segment || typeof segment !== "object") return { origin: null, destination: null, departure: null, arrival: null };
      const a = segment.origin_airport || segment.origin, b = segment.destination_airport || segment.destination;
      const dateTime = side => segment[side] || (segment[side + "_date"] && segment[side + "_time"] ? segment[side + "_date"] + "T" + segment[side + "_time"] : null);
      return { origin: a, destination: b, flight: segment.flight_no || segment.flight_number, airline: segment.airline,
        departure: inTimezone(dateTime("departure"), zoneFor(a, segment.departure_timezone || (index === 0 ? quote.departure_timezone : null))),
        arrival: inTimezone(dateTime("arrival"), zoneFor(b, segment.arrival_timezone || (index === entries.length-1 ? quote.arrival_timezone : null))) };
    });
    return build(legs, { origin, destination, stops: quote.stops });
  }

  return { readTimestamp, build, formatMinutes, dayOffset, inTimezone, fromQuote };
});
