"use strict";
const test = require("node:test"), assert = require("node:assert/strict");
const layout = require("../web/quote-layout.js");
const place = (name, ...airports) => ({ name, airports, timezone: "Asia/Shanghai" });
const XMN = place("厦门", "XMN"), FOC = place("福州", "FOC"), SIN = { ...place("新加坡", "SIN"), timezone: "Asia/Singapore" };

test("multiple cities pair only their exact reverse itinerary", () => {
  const groups = layout.groups([{ origins: [FOC, XMN], destinations: [SIN], date: "2027-02-07" }, { origins: [SIN], destinations: [XMN, FOC], date: "2027-02-11" }]);
  assert.equal(groups.length, 2);
  assert.deepEqual(groups.map(g => g.members.map(m => m.leg)), [[0, 1], [0, 1]]);
  assert.ok(layout.matches({ job: { leg_index: 1, origin: SIN, destination: XMN } }, groups[1].members[1]));
  assert.ok(!layout.matches({ job: { leg_index: 1, origin: SIN, destination: FOC } }, groups[1].members[1]));
});

test("unmatched return and one-way routes are never hidden", () => {
  const CAN = place("广州", "CAN"), HGH = place("杭州", "HGH"), SZX = place("深圳", "SZX");
  const groups = layout.groups([{ origins: [CAN], destinations: [HGH] }, { origins: [HGH], destinations: [CAN, SZX] }]);
  assert.equal(groups.length, 2);
  assert.equal(groups[0].members.length, 2);
  assert.equal(groups[1].members[0].leg, 1);
  assert.equal(groups[1].destination.name, "深圳");
  assert.equal(layout.groups([{ origins: [CAN], destinations: [FOC] }])[0].members.length, 1);
});

test("airport aliases normalize but mixed airport scopes remain separate", () => {
  assert.equal(layout.identity(place("厦门机场", "xmn")), layout.identity(XMN));
  const city = place("上海", "PVG", "SHA"), airport = place("浦东", "PVG");
  const groups = layout.groups([{ origins: [city], destinations: [SIN] }, { origins: [SIN], destinations: [airport] }]);
  assert.equal(groups.length, 2);
  assert.ok(groups.every(g => g.members.length === 1));
});

test("price sorting retains missing prices at the end in either direction", () => {
  const rows = [null, 203000, 191000].map(price_minor => ({ current: { price_minor } }));
  assert.deepEqual(layout.sort(rows, "current_asc").map(r => r.current.price_minor), [191000, 203000, null]);
  assert.deepEqual(layout.sort(rows, "current_desc").map(r => r.current.price_minor), [203000, 191000, null]);
  assert.deepEqual(rows.map(r => r.current.price_minor), [null, 203000, 191000]);
});

test("minimum navigation uses the recorded flight and observation when prices tie", () => {
  const rows = [
    { job: { key: "xmn-morning", leg_index: 0 }, current: { price_minor: 191000, observed_at: "2026-10-10T08:00:00Z", quote: { provider: "ctrip", flight_number: "MF851", departure_time: "09:25" } } },
    { job: { key: "xmn-evening", leg_index: 0 }, current: { price_minor: 191000, observed_at: "2026-10-10T08:01:00Z", quote: { provider: "ctrip", flight_number: "MF879", departure_time: "17:50" } } },
    { job: { key: "return", leg_index: 1 }, current: { price_minor: 191000 } }
  ];
  const summary = { leg_index: 0, current_min_price_minor: 191000, observed_at: rows[1].current.observed_at, quote: rows[1].current.quote };
  assert.equal(layout.lowestRow(rows, summary).job.key, "xmn-evening");
  assert.equal(layout.lowestRow(rows, { ...summary, observed_at: "2026-10-10T09:00:00Z" }), null);
  assert.equal(layout.lowestRow(rows, { ...summary, quote: { ...summary.quote, provider: "tongcheng" } }), null);
});

test("a historical floor or absent current fare cannot become a current navigation target", () => {
  const rows = [{ job: { leg_index: 0 }, current: { price_minor: 52500 }, historical: { price_minor: 29000 } }];
  assert.equal(layout.lowestRow(rows, { leg_index: 0, historical_min_price_minor: 29000 }), null);
  for (const current_min_price_minor of [0, -1, null, "52500", 52500.5]) {
    assert.equal(layout.lowestRow(rows, { leg_index: 0, current_min_price_minor }), null);
  }
  assert.equal(layout.lowestRow(rows, { leg_index: 0, current_min_price_minor: 52500, expired: true }), null);
});

test("a return minimum selects its reverse city group rather than the initially visible city", () => {
  const legs = [{ origins: [FOC, XMN], destinations: [SIN] }, { origins: [SIN], destinations: [FOC, XMN] }];
  const rows = [{ job: { key: "sin-xmn", leg_index: 1, origin: SIN, destination: XMN } }];
  const target = layout.quoteTarget(rows, legs, "sin-xmn");
  assert.equal(target.leg, 1);
  assert.equal(target.group.origin.name, "厦门");
  assert.deepEqual(target.group.members.map(member => member.leg), [0, 1]);
  assert.equal(layout.quoteTarget(rows, legs, "old-revision-unit"), null);
});

test("an open-jaw return target remains its own route", () => {
  const HKG = place("香港", "HKG"), CHC = place("基督城", "CHC"), ZQN = place("皇后镇", "ZQN");
  const legs = [{ origins: [HKG], destinations: [CHC] }, { origins: [ZQN], destinations: [HKG] }];
  const row = { job: { key: "return-zqn-hkg", leg_index: 1, origin: ZQN, destination: HKG } };
  const target = layout.quoteTarget([row], legs, row.job.key);
  assert.equal(target.group.members.length, 1);
  assert.equal(target.group.origin.name, "皇后镇");
  assert.equal(target.leg, 1);
});
