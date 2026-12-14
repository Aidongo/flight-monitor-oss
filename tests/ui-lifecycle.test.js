"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const UiLifecycle = require("../web/ui-lifecycle.js");

test("only a passed current revision with explicit permission can enable monitoring", () => {
  const trip = { revision: 4, route_validation: { revision: 4, status: "passed", can_enable: true } };
  assert.equal(UiLifecycle.routeValidation(trip).can_enable, true);
  for (const status of ["unverified", "running", "failed", "partial", "unknown"]) {
    assert.equal(UiLifecycle.routeValidation({ ...trip, route_validation: { ...trip.route_validation, status } }).can_enable, false);
  }
  for (const can_enable of [false, "true", 1, null, undefined]) {
    assert.equal(UiLifecycle.routeValidation({ ...trip, route_validation: { ...trip.route_validation, can_enable } }).can_enable, false);
  }
});

test("an obsolete validation cannot enable the changed comparison configuration", () => {
  const value = UiLifecycle.routeValidation({ revision: 5, route_validation: { revision: 4, status: "passed", can_enable: true } });
  assert.equal(value.status, "stale");
  assert.equal(value.can_enable, false);
  assert.equal(value.stale, true);
});

test("missing revision or absent validation does not inherit permission", () => {
  for (const revision of [undefined, null, 0, -1, "wrong"]) {
    assert.equal(UiLifecycle.routeValidation({ revision: 2, route_validation: { revision, status: "passed", can_enable: true } }).can_enable, false);
  }
  assert.deepEqual(UiLifecycle.routeValidation({ revision: 2 }).results, []);
  assert.equal(UiLifecycle.routeValidation({ revision: 2 }).status, "unverified");
});

test("historical configuration stays read-only even if the current revision passed", () => {
  const value = UiLifecycle.routeValidation({ revision: 3, current_revision: 4, is_historical: true, route_validation: { revision: 4, status: "passed", can_enable: true } });
  assert.equal(value.can_enable, false);
  assert.equal(value.status, "stale");
});

test("current trip validation takes precedence over a stale detail fallback", () => {
  const value = UiLifecycle.routeValidation({ revision: 3, route_validation: { revision: 3, status: "running", can_enable: false, results: null } }, { revision: 3, status: "passed", can_enable: true });
  assert.equal(value.can_enable, false);
  assert.equal(value.status, "running");
  assert.deepEqual(value.results, []);
});

test("sidebar collapse preference persists without assuming a storage implementation", () => {
  const values = new Map();
  const provider = () => ({ getItem: key => values.get(key), setItem: (key, value) => values.set(key, value) });
  assert.equal(UiLifecycle.readSidebarCollapsed(provider), false);
  assert.equal(UiLifecycle.saveSidebarCollapsed(true, provider), true);
  assert.equal(UiLifecycle.readSidebarCollapsed(provider), true);
  UiLifecycle.saveSidebarCollapsed(false, provider);
  assert.equal(UiLifecycle.readSidebarCollapsed(provider), false);
});

test("blocked localStorage getter, read or write leaves sidebar controls usable", () => {
  const fail = () => { throw new Error("Access denied"); };
  for (const provider of [fail, () => ({ getItem: fail, setItem: fail }), () => null]) {
    assert.equal(UiLifecycle.readSidebarCollapsed(provider), false);
    assert.equal(UiLifecycle.saveSidebarCollapsed(true, provider), false);
  }
});

test("repeated preflight messages are deduplicated but distinct route causes remain", () => {
  assert.deepEqual(UiLifecycle.uniqueMessages([{ message: "此航线尚未验证" }, { message: "此航线尚未验证" }, "需要恢复登录态", " ", { message: "HKG → CHC 查询失败" }, { message: "ZQN → HKG 查询失败" }]), ["此航线尚未验证", "需要恢复登录态", "HKG → CHC 查询失败", "ZQN → HKG 查询失败"]);
});
