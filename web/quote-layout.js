"use strict";
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.QuoteLayout = api;
})(typeof window !== "undefined" ? window : {}, function () {
  function identity(location) {
    const airports = [...new Set((location?.airports || []).map(code => String(code).toUpperCase()))].sort();
    return JSON.stringify([airports.length ? airports : String(location?.name || location || ""), location?.timezone || ""]);
  }
  function groups(legs = []) {
    const routes = [];
    legs.forEach((leg, index) => {
      for (const origin of leg.origins || []) for (const destination of leg.destinations || []) {
        const reverse = index === 1 && routes.find(route => route.members.length === 1 && route.members[0].leg === 0 && identity(route.origin) === identity(destination) && identity(route.destination) === identity(origin));
        if (reverse) reverse.members.push({ leg: index, origin, destination, date: leg.date, label: leg.label || "返程" });
        else routes.push({ id: JSON.stringify([index, identity(origin), identity(destination)]), origin, destination, members: [{ leg: index, origin, destination, date: leg.date, label: leg.label || (index === 0 ? "去程" : "返程") }] });
      }
    });
    return routes;
  }
  function matches(row, member) {
    return Number(row.job?.leg_index) === member.leg && identity(row.job?.origin) === identity(member.origin) && identity(row.job?.destination) === identity(member.destination);
  }
  function comparePrices(a, b, descending = false) {
    const valid = value => Number.isSafeInteger(value) && value > 0;
    if (!valid(a) || !valid(b)) return Number(valid(b)) - Number(valid(a));
    return descending ? b - a : a - b;
  }
  function sort(rows, mode = "current_asc") {
    return [...rows].sort((a, b) => {
      if (mode === "departure") return String(a.current?.quote?.departure_time || "99:99").localeCompare(String(b.current?.quote?.departure_time || "99:99"));
      const [kind, order] = mode.split("_");
      return comparePrices((kind === "historical" ? a.historical : a.current)?.price_minor, (kind === "historical" ? b.historical : b.current)?.price_minor, order === "desc");
    });
  }
  function lowestRow(rows, summary) {
    const price = summary?.current_min_price_minor;
    if (summary?.expired || !Number.isSafeInteger(price) || price <= 0) return null;
    const fields = ["origin_airport", "destination_airport", "departure_date", "departure_time", "arrival_time", "flight_number"];
    const provider = quote => quote?.channel || quote?.provider || String(quote?.source || "").replace(/^jipiao_/, "");
    return rows.find(row => Number(row.job?.leg_index) === Number(summary.leg_index)
      && row.current?.price_minor === price
      && !["expired", "completed"].includes(row.current?.status)
      && (!summary.observed_at || row.current?.observed_at === summary.observed_at)
      && fields.every(field => !summary.quote?.[field] || row.current?.quote?.[field] === summary.quote[field])
      && (!provider(summary.quote) || provider(row.current?.quote) === provider(summary.quote))) || null;
  }
  function quoteTarget(rows, legs, key) {
    const row = rows.find(value => value.job?.key === key);
    if (!row) return null;
    const group = groups(legs).find(value => value.members.some(member => matches(row, member)));
    return group ? { row, group, leg: Number(row.job.leg_index) } : null;
  }
  function series(records = []) {
    const points = records.map(point => ({ ...point, stamp: Date.parse(point.observed_at),
      price_minor: Number.isSafeInteger(point.price_minor) && point.price_minor > 0 ? point.price_minor : null
    })).filter(point => Number.isFinite(point.stamp)).sort((a, b) => a.stamp - b.stamp);
    const valid = points.filter(point => point.price_minor !== null);
    const low = valid.length ? Math.min(...valid.map(point => point.price_minor)) : null;
    const high = valid.length ? Math.max(...valid.map(point => point.price_minor)) : null;
    const span = valid.length ? Math.max(high - low, Math.round(high * .04), 100) : 100;
    const from = points[0]?.stamp, to = points[points.length - 1]?.stamp;
    let path = "", connecting = false;
    points.forEach(point => {
      point.x = to === from ? 320 : 20 + (point.stamp - from) / (to - from) * 600;
      point.y = point.price_minor === null ? null : 112 - (point.price_minor - (low - span * .15)) / (span * 1.3) * 72;
      if (point.y === null) { connecting = false; return; }
      path += `${connecting ? "L" : "M"}${point.x.toFixed(1)},${point.y.toFixed(1)} `;
      connecting = true;
    });
    return { points, validCount: valid.length, low, high, path: path.trim() };
  }
  function nearest(points, x) {
    if (!points.length || !Number.isFinite(x)) return -1;
    let result = 0, distance = Infinity;
    points.forEach((point, index) => {
      const next = Math.abs(point.x - x);
      if (next <= distance) { result = index; distance = next; }
    });
    return result;
  }
  return { identity, groups, matches, comparePrices, sort, lowestRow, quoteTarget, series, nearest };
});
