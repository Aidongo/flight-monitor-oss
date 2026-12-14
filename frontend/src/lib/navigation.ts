export interface Navigation {
  trip: string | null;
  revision: number | null;
  unit: string | null;
}
export function parseHash(hash: string): Navigation {
  const p = new URLSearchParams(hash.replace(/^#/, "")),
    n = Number(p.get("revision"));
  return {
    trip: p.get("trip"),
    revision: Number.isSafeInteger(n) && n > 0 ? n : null,
    unit: p.get("unit"),
  };
}
export function navigationHash(value: Navigation) {
  const p = new URLSearchParams();
  if (value.trip) p.set("trip", value.trip);
  if (value.trip && value.revision) p.set("revision", String(value.revision));
  if (value.trip && value.unit) p.set("unit", value.unit);
  return p.size ? `#${p}` : "";
}
