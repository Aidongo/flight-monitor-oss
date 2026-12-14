"use strict";
const test = require("node:test"), assert = require("node:assert/strict");
const insights = require("../web/quote-layout.js");
const point = (hour, price_minor, status = "quote_received") => ({ observed_at: `2026-10-10T${String(hour).padStart(2, "0")}:00:00Z`, price_minor, status, provider_label: "携程" });

test("history is ordered by real timestamp with proportionate spacing, without altering input", () => {
  const records = [point(9, 54000), point(1, 52500), point(2, 53000)];
  const original = JSON.stringify(records);
  const model = insights.series(records);
  assert.deepEqual(model.points.map(value => value.price_minor), [52500, 53000, 54000]);
  assert.equal(model.points[0].x, 20);
  assert.equal(model.points[1].x, 95);
  assert.equal(model.points[2].x, 620);
  assert.equal(JSON.stringify(records), original);
});

test("missing, failed and login-expired records break the line and remain selectable", () => {
  const model = insights.series([point(1, 52500), point(2, null, "needs_login"), point(3, 53000), point(4, null, "error"), point(5, 52000)]);
  assert.equal(model.points.length, 5);
  assert.equal(model.validCount, 3);
  assert.equal(model.low, 52000);
  assert.equal((model.path.match(/M/g) || []).length, 3);
  assert.equal((model.path.match(/L/g) || []).length, 0);
  assert.equal(insights.nearest(model.points, model.points[1].x), 1);
  assert.equal(model.points[1].price_minor, null);
  assert.equal(model.points[1].status, "needs_login");
});

test("zero, malformed or fractional prices cannot become a zero-fare chart point", () => {
  const model = insights.series([point(1, 0), point(2, -1), point(3, "52500"), point(4, 52500.2), point(5, 52500)]);
  assert.equal(model.validCount, 1);
  assert.equal(model.low, 52500);
  assert.ok(model.points.slice(0, 4).every(value => value.price_minor === null && value.y === null));
});

test("empty and single-point histories remain finite and preserve exact cents", () => {
  assert.deepEqual(insights.series().points, []);
  assert.equal(insights.nearest([], 320), -1);
  const model = insights.series([point(1, 52501)]);
  assert.equal(model.points[0].x, 320);
  assert.equal(model.points[0].price_minor, 52501);
  assert.ok(Number.isFinite(model.points[0].y));
  assert.equal(model.low, model.high);
  assert.equal(insights.nearest(model.points, -1000), 0);
});

test("invalid timestamps are omitted and nearest-record selection is clamped", () => {
  const model = insights.series([point(1, 52500), { observed_at: "invalid", price_minor: 1 }, point(9, 53000)]);
  assert.equal(model.points.length, 2);
  assert.equal(insights.nearest(model.points, -20), 0);
  assert.equal(insights.nearest(model.points, 900), 1);
  assert.equal(insights.nearest(model.points, NaN), -1);
});

test("same-second observations stay distinct and the most recent tie is selectable", () => {
  const model = insights.series([point(1, 52500), point(1, 52600)]);
  assert.equal(model.points.length, 2);
  assert.equal(insights.nearest(model.points, 320), 1);
  assert.deepEqual(model.points.map(value => value.price_minor), [52500, 52600]);
});
