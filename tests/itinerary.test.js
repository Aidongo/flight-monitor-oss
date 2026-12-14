"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const itinerary = require("../web/itinerary.js");

const overnight = [
  { origin: "FOC", destination: "CAN", departure: "2027-02-07T16:15:00+08:00", arrival: "2027-02-07T18:00:00+08:00" },
  { origin: "CAN", destination: "SIN", departure: "2027-02-08T13:55:00+08:00", arrival: "2027-02-08T16:45:00+08:00" }
];

test("whole journey separates flight and overnight waiting time", () => {
  const result = itinerary.build(overnight, { origin: "FOC", destination: "SIN", stops: 1 });
  assert.equal(result.status, "complete");
  assert.equal(result.totalMinutes, 1470);
  assert.equal(result.flightMinutes, 275);
  assert.equal(result.waitMinutes, 1195);
  assert.equal(result.connections[0].overnight, true);
  assert.equal(result.parts.reduce((sum, part) => sum + part.minutes, 0), result.totalMinutes);
  assert.equal(itinerary.formatMinutes(result.waitMinutes), "19小时55分");
  assert.equal(itinerary.dayOffset(overnight[1].arrival, "2027-02-07"), 1);
});

test("elapsed time uses offsets while arrival labels use local calendar dates", () => {
  const result = itinerary.build([{ origin: "SIN", destination: "LHR", departure: "2027-02-07T22:00:00+08:00", arrival: "2027-02-08T05:00:00+01:00" }], { stops: 0 });
  assert.equal(result.totalMinutes, 840);
  assert.equal(result.waitMinutes, 0);
  assert.equal(result.status, "complete");
  assert.equal(itinerary.dayOffset("2027-02-08T05:00:00+01:00", "2027-02-07"), 1);
  assert.equal(itinerary.readTimestamp("2027-02-08T05:00:00+01:00").timezone, "UTC+01:00");
});

test("missing intermediate times keep waiting unknown, never infer it from total", () => {
  const result = itinerary.build([{ ...overnight[0], arrival: null }, overnight[1]], { stops: 1 });
  assert.equal(result.status, "partial");
  assert.equal(result.totalMinutes, 1470);
  assert.equal(result.flightMinutes, null);
  assert.equal(result.waitMinutes, null);
  assert.equal(result.connections[0].minutes, null);
  assert.deepEqual(result.parts, []);
  assert.equal(itinerary.formatMinutes(result.waitMinutes), "待确认");
});

test("overlapping flight times and disconnected routes are rejected", () => {
  for (const second of [{ ...overnight[1], departure: "2027-02-07T17:55:00+08:00" }, { ...overnight[1], origin: "HKG" }]) {
    const result = itinerary.build([overnight[0], second], { stops: 1 });
    assert.equal(result.status, "invalid");
    assert.equal(result.totalMinutes, null);
    assert.equal(result.waitMinutes, null);
    assert.deepEqual(result.parts, []);
  }
});

test("naive or impossible timestamps do not generate flight durations", () => {
  for (const timestamp of ["2027-02-07T16:15:00", "2027-02-30T16:15:00+08:00", "2027-02-07T25:15:00+08:00", "2027-02-07T16:15:00+14:30"]) assert.equal(itinerary.readTimestamp(timestamp), null);
  const result = itinerary.build([{ ...overnight[0], departure: "2027-02-07T16:15:00" }], { stops: 0 });
  assert.equal(result.status, "partial");
  assert.equal(result.totalMinutes, null);
});

test("expected route, stop count, and multi-day labels remain explicit", () => {
  assert.equal(itinerary.build(overnight, { origin: "XMN", stops: 1 }).status, "invalid");
  assert.equal(itinerary.build(overnight, { stops: 0 }).status, "invalid");
  assert.equal(itinerary.dayOffset("2027-02-09T16:45:00+08:00", "2027-02-07"), 2);
  assert.equal(itinerary.dayOffset("2027-02-06T16:45:00-08:00", "2027-02-07"), -1);
});


test("JiPiao timestamp fields normalize without fabricating intermediate time", () => {
  const quote = { stops: 1, origin_airport: "FOC", destination_airport: "SIN", departure_timezone: "Asia/Shanghai", arrival_timezone: "Asia/Singapore", segments: [
    { origin_airport: "FOC", destination_airport: "CAN", departure: "2027-02-07T08:15:00+08:00", arrival: "2027-02-07T10:10:00+08:00", flight_no: "CZ8780" },
    { origin_airport: "CAN", destination_airport: "SIN", departure: "2027-02-07T12:30:00+08:00", arrival: "2027-02-07T16:45:00+08:00", flight_no: "CZ3039" }
  ] };
  const model = itinerary.fromQuote(quote);
  assert.equal(model.totalMinutes, 510);
  assert.equal(model.waitMinutes, 140);
  assert.equal(model.flightMinutes, 370);
  quote.segments[0].arrival = null;
  assert.equal(itinerary.fromQuote(quote).waitMinutes, null);
});

test("legacy quotes use explicit timezone evidence; naive unknown airports stay unknown", () => {
  assert.equal(itinerary.inTimezone("2026-10-16T23:45", "Asia/Shanghai"), "2026-10-16T23:45+08:00");
  assert.equal(itinerary.inTimezone("2026-10-16T23:45", null), null);
  const quote = { stops: 0, origin_airport: "SZX", destination_airport: "HGH", segments: [{ origin_airport: "SZX", destination_airport: "HGH", departure: "2026-10-16T23:45", arrival: "2026-10-17T01:55" }] };
  assert.equal(itinerary.fromQuote(quote).totalMinutes, 130);
  quote.segments[0].destination_airport = quote.destination_airport = "UNKNOWN";
  assert.equal(itinerary.fromQuote(quote).totalMinutes, null);
});

test("daylight-saving missing and repeated local times are not guessed", () => {
  assert.equal(itinerary.inTimezone("2026-03-08T02:30", "America/New_York"), null);
  assert.equal(itinerary.inTimezone("2026-11-01T01:30", "America/New_York"), null);
  assert.equal(itinerary.inTimezone("2026-07-01T12:00", "America/New_York"), "2026-07-01T12:00-04:00");
});
