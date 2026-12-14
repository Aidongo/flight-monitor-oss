"use strict";
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.UiLifecycle = api;
})(typeof window !== "undefined" ? window : {}, function () {
  const sidebarPreferenceKey = "flight-monitor.sidebar-collapsed";

  function readSidebarCollapsed(storageProvider) {
    try { return storageProvider().getItem(sidebarPreferenceKey) === "true"; }
    catch { return false; }
  }
  function saveSidebarCollapsed(collapsed, storageProvider) {
    try { storageProvider().setItem(sidebarPreferenceKey, String(Boolean(collapsed))); return true; }
    catch { return false; }
  }
  function uniqueMessages(values = []) {
    return [...new Set(values.map(value => typeof value === "string" ? value.trim() : String(value?.message || "").trim()).filter(Boolean))];
  }
  function routeValidation(trip, fallback) {
    const value = trip?.route_validation || fallback || {};
    const currentRevision = Number(trip?.current_revision ?? trip?.revision);
    const revision = Number(value.revision);
    const status = ["unverified", "running", "passed", "failed"].includes(value.status) ? value.status : "unverified";
    const matchingRevision = Number.isSafeInteger(currentRevision) && currentRevision > 0 && Number.isSafeInteger(revision) && revision > 0 && revision === currentRevision;
    const stale = Boolean((value.revision !== null && value.revision !== undefined || status !== "unverified") && (!matchingRevision || trip?.is_historical && revision !== Number(trip.revision)));
    return {
      ...value,
      status: stale ? "stale" : status,
      stale,
      can_enable: value.can_enable === true && status === "passed" && matchingRevision && !stale && !trip?.is_historical,
      results: Array.isArray(value.results) ? value.results : [],
      errors: Array.isArray(value.errors) ? value.errors : [],
      warnings: Array.isArray(value.warnings) ? value.warnings : []
    };
  }
  return { readSidebarCollapsed, saveSidebarCollapsed, uniqueMessages, routeValidation };
});
