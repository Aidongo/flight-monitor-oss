import { defaultWindows, locationName, minuteText } from "./format";
import type { Catalog, Location, TimeWindow, Trip } from "./types";
export interface CityDraft {
  names: string[];
  text: string;
}
export interface WindowDraft {
  label: string;
  start: string;
  end: string;
}
export interface LegDraft {
  origins: CityDraft;
  destinations: CityDraft;
  date: string;
  stops: number[];
  mode: "preset" | "custom";
  presets: string[];
  windows: WindowDraft[];
}
export interface LocationDraft {
  name: string;
  airports: string;
  timezone: string;
}
export interface TripDraft {
  title: string;
  round: boolean;
  adults: number;
  cabin: string;
  legs: [LegDraft, LegDraft];
  locations: LocationDraft[];
  returnEdited: boolean;
}
export class FormError extends Error {
  constructor(
    message: string,
    public field: string,
  ) {
    super(message);
  }
}
export const windowKey = (w: TimeWindow) => `${w.start}:${w.end}`;
export const splitCities = (text: string) =>
  text
    .split(/[,，、;；\n]+/)
    .map((s) => s.trim())
    .filter(Boolean);
export function cityNames(value: CityDraft) {
  return [...new Set([...value.names, ...splitCities(value.text)])];
}
export function commitCities(value: CityDraft): CityDraft {
  return { names: cityNames(value), text: "" };
}
export function initialDraft(trip?: Trip, catalog?: Catalog): TripDraft {
  const presets = catalog?.windows.length ? catalog.windows : defaultWindows;
  const legs = [0, 1].map((i) => {
    const l = trip?.config.legs[i],
      windows = l?.windows || presets,
      allPreset = windows.every((w) =>
        presets.some(
          (p) => p.start === w.start && p.end === w.end && p.label === w.label,
        ),
      );
    return {
      origins: { names: (l?.origins || []).map(locationName), text: "" },
      destinations: {
        names: (l?.destinations || []).map(locationName),
        text: "",
      },
      date: l?.date || "",
      stops: [...(l?.stops || [0, 1])],
      mode: allPreset ? "preset" : "custom",
      presets: windows.map(windowKey),
      windows: windows.map((w) => ({
        label: w.label,
        start: minuteText(w.start),
        end: minuteText(w.end),
      })),
    } as LegDraft;
  }) as [LegDraft, LegDraft];
  const locations = new Map<string, LocationDraft>();
  trip?.config.legs.forEach((l) =>
    [...l.origins, ...l.destinations].forEach((v) => {
      if (typeof v !== "object") return;
      const known = catalog?.cities.find((c) => c.name === v.name);
      if (
        !known ||
        known.timezone !== v.timezone ||
        JSON.stringify(known.airports) !== JSON.stringify(v.airports)
      )
        locations.set(v.name, {
          name: v.name,
          airports: v.airports.join(", "),
          timezone: v.timezone,
        });
    }),
  );
  return {
    title: trip?.title || "",
    round: trip ? trip.config.legs.length === 2 : true,
    adults: trip?.config.adults || 1,
    cabin: trip?.config.cabin || "economy",
    legs,
    locations: [...locations.values()],
    returnEdited: Boolean(trip),
  };
}
export function changeLeg(
  draft: TripDraft,
  index: number,
  key: keyof LegDraft,
  value: LegDraft[keyof LegDraft],
): TripDraft {
  const legs = draft.legs.map((l, i) =>
      i === index ? { ...l, [key]: value } : l,
    ) as [LegDraft, LegDraft],
    cityChange = key === "origins" || key === "destinations";
  if (index === 0 && cityChange && !draft.returnEdited) {
    legs[1] = {
      ...legs[1],
      origins: { names: cityNames(legs[0].destinations), text: "" },
      destinations: { names: cityNames(legs[0].origins), text: "" },
    };
  }
  return {
    ...draft,
    legs,
    returnEdited: draft.returnEdited || (index === 1 && cityChange),
  };
}
export function reverseReturn(draft: TripDraft): TripDraft {
  const legs = [...draft.legs] as [LegDraft, LegDraft];
  legs[1] = {
    ...legs[1],
    origins: { names: cityNames(legs[0].destinations), text: "" },
    destinations: { names: cityNames(legs[0].origins), text: "" },
  };
  return { ...draft, legs, returnEdited: false };
}
export function parseMinute(value: string, end: boolean, field: string) {
  if (!/^\d{1,2}:\d{2}$/.test(value.trim()))
    throw new FormError("请用 HH:MM 格式填写时间。", field);
  const [hour, minute] = value.trim().split(":").map(Number);
  if (minute > 59 || hour > 24 || (hour === 24 && (minute !== 0 || !end)))
    throw new FormError("时间超出范围，只有结束时间可使用 24:00。", field);
  return hour * 60 + minute;
}
export function readWindows(
  leg: LegDraft,
  presets: TimeWindow[],
  index: number,
) {
  const label = index ? "返程" : "去程",
    field = `leg-${index}-windows`;
  if (leg.mode === "preset") {
    const chosen = presets.filter((w) => leg.presets.includes(windowKey(w)));
    if (!chosen.length)
      throw new FormError(`${label}至少选择一个出发时段。`, field);
    return chosen.map((w) => ({
      label: w.label,
      start: minuteText(w.start),
      end: minuteText(w.end),
    }));
  }
  if (!leg.windows.length || leg.windows.length > 8)
    throw new FormError(`${label}需要 1–8 个自定义时段。`, field);
  const windows = leg.windows
    .map((w, i) => {
      const start = parseMinute(w.start, false, `${field}-${i}-start`),
        end = parseMinute(w.end, true, `${field}-${i}-end`);
      if (start >= end)
        throw new FormError(
          `${label}时段结束必须晚于开始，跨午夜请拆为两段。`,
          `${field}-${i}-end`,
        );
      return {
        label: w.label.trim() || `${minuteText(start)}–${minuteText(end)}`,
        start,
        end,
        index: i,
      };
    })
    .sort((a, b) => a.start - b.start);
  const overlap = windows.find((w, i) => i > 0 && windows[i - 1].end > w.start);
  if (overlap)
    throw new FormError(
      `${label}自定义时段不能重叠。`,
      `${field}-${overlap.index}-start`,
    );
  return windows.map((w) => ({
    label: w.label,
    start: minuteText(w.start),
    end: minuteText(w.end),
  }));
}
export function readLocations(rows: LocationDraft[]) {
  const values = new Map<string, Location>();
  rows.forEach((r, i) => {
    const name = r.name.trim(),
      codes = [
        ...new Set(
          r.airports
            .toUpperCase()
            .split(/[,，、;；\s]+/)
            .filter(Boolean),
        ),
      ],
      timezone = r.timezone.trim();
    if (!name || !codes.length || codes.some((c) => !/^[A-Z]{3}$/.test(c)))
      throw new FormError(
        "城市名称和三字机场代码必须完整填写。",
        `location-${i}-name`,
      );
    if (values.has(name))
      throw new FormError("自定义城市名称不能重复。", `location-${i}-name`);
    try {
      new Intl.DateTimeFormat("zh-CN", { timeZone: timezone }).format();
    } catch {
      throw new FormError(
        "请输入有效的 IANA 时区，如 Asia/Shanghai。",
        `location-${i}-timezone`,
      );
    }
    if (!timezone)
      throw new FormError("请填写 IANA 时区。", `location-${i}-timezone`);
    values.set(name, { name, airports: codes, timezone });
  });
  return values;
}
export function comparisonCount(draft: TripDraft) {
  return draft.legs
    .slice(0, draft.round ? 2 : 1)
    .reduce(
      (n, l) =>
        n +
        cityNames(l.origins).length *
          cityNames(l.destinations).length *
          l.stops.length *
          (l.mode === "custom" ? l.windows.length : l.presets.length),
      0,
    );
}
export function readTripPayload(
  draft: TripDraft,
  catalog: Catalog,
  original?: Trip,
) {
  if (!draft.title.trim())
    throw new FormError("请填写行程名称。", "trip-title");
  const overrides = readLocations(draft.locations),
    presets = catalog.windows.length ? catalog.windows : defaultWindows;
  const legs = draft.legs.slice(0, draft.round ? 2 : 1).map((l, i) => {
    const label = i ? "返程" : "去程",
      origins = cityNames(l.origins),
      destinations = cityNames(l.destinations);
    for (const [kind, names] of [
      ["origins", origins],
      ["destinations", destinations],
    ] as const)
      if (!names.length || names.length > 5)
        throw new FormError(
          `${label}${kind === "origins" ? "出发" : "到达"}城市需要 1–5 个。`,
          `leg-${i}-${kind}`,
        );
    if (origins.some((n) => destinations.includes(n)))
      throw new FormError(
        `${label}出发城市与到达城市不能相同。`,
        `leg-${i}-destinations`,
      );
    const date = new Date(`${l.date}T00:00:00Z`);
    if (
      !/^\d{4}-\d{2}-\d{2}$/.test(l.date) ||
      !Number.isFinite(date.getTime()) ||
      date.toISOString().slice(0, 10) !== l.date
    )
      throw new FormError(`请选择${label}出发日期。`, `leg-${i}-date`);
    if (!l.stops.length || l.stops.some((s) => ![0, 1].includes(s)))
      throw new FormError(`${label}至少选择一种中转类型。`, `leg-${i}-stops`);
    const preserve = (names: string[], kind: "origins" | "destinations") =>
      names.map(
        (name) =>
          overrides.get(name) ||
          original?.config.legs[i]?.[kind].find(
            (v) => typeof v === "object" && v.name === name,
          ) ||
          name,
      );
    return {
      label: original?.config.legs[i]?.label || label,
      date: l.date,
      origins: preserve(origins, "origins"),
      destinations: preserve(destinations, "destinations"),
      stops: l.stops,
      windows: readWindows(l, presets, i),
    };
  });
  if (legs.length === 2 && legs[1].date < legs[0].date)
    throw new FormError("返程日期不能早于去程。", "leg-1-date");
  if (comparisonCount(draft) > 256)
    throw new FormError(
      "单个行程最多 256 个比较单元，请减少城市、时段或中转类型。",
      "trip-title",
    );
  return {
    title: draft.title.trim(),
    adults: draft.adults,
    cabin: draft.cabin,
    currency: "CNY",
    legs,
  };
}
