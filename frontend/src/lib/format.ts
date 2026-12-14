import type {
  Job,
  LocationValue,
  Quote,
  Settings,
  TimeWindow,
  Trip,
} from "./types";
export const cabinLabels: Record<string, string> = {
  economy: "经济舱",
  premium_economy: "超级经济舱",
  business: "商务舱",
  first: "头等舱",
};
export const defaultWindows: TimeWindow[] = [
  { label: "凌晨", start: 0, end: 360 },
  { label: "上午", start: 360, end: 720 },
  { label: "下午", start: 720, end: 1020 },
  { label: "晚间", start: 1020, end: 1440 },
];
export const airportNames: Record<string, string> = {
  FOC: "福州",
  XMN: "厦门",
  SIN: "新加坡",
  HKG: "香港",
  CAN: "广州",
  KUL: "吉隆坡",
  HGH: "杭州",
  SZX: "深圳",
  SYD: "悉尼",
  BNE: "布里斯班",
  CHC: "基督城",
  ZQN: "皇后镇",
};
const airlines: Record<string, string> = {
  CZ: "南方航空",
  MF: "厦门航空",
  TR: "酷航",
  CX: "国泰航空",
  SQ: "新加坡航空",
  MH: "马来西亚航空",
  GJ: "长龙航空",
  ZH: "深圳航空",
  CA: "中国国航",
  MU: "东方航空",
  HU: "海南航空",
  JD: "首都航空",
  QF: "澳洲航空",
  NZ: "新西兰航空",
};
export const locationName = (value?: LocationValue) =>
  typeof value === "string" ? value : value?.name || "未知城市";
export const airlineName = (value?: string) =>
  value ? airlines[value] || value : "航空公司待确认";
export const airportName = (value?: string) =>
  value ? airportNames[value] || value : "机场待确认";
export const providerId = (quote?: Quote | null) =>
  quote?.channel ||
  quote?.provider ||
  String(quote?.source || "").replace(/^jipiao_/, "");
export function sourceName(value?: string, settings?: Settings) {
  const id = (value || "").replace(/^jipiao_/, "");
  return String(
    settings?.channels?.[id]?.label ||
      settings?.source_labels?.[value || ""] ||
      (
        {
          ctrip: "携程",
          tongcheng: "同程",
          jipiao: settings?.adapter_label || "JiPiao",
          google_flights: "Google Flights",
          google_flights_rpc: "Google Flights",
          google_flights_page: "Google Flights",
        } as Record<string, string>
      )[id] ||
      value ||
      "来源未提供",
  );
}
export function money(value?: number | null) {
  return Number.isSafeInteger(value) && Number(value) > 0
    ? `¥${(Number(value) / 100).toLocaleString("zh-CN", { minimumFractionDigits: Number(value) % 100 ? 2 : 0, maximumFractionDigits: 2 })}`
    : "—";
}
export function dateTime(value?: string, compact = false, seconds = false) {
  const date = new Date(value || "");
  return Number.isNaN(date.getTime())
    ? "—"
    : date.toLocaleString("zh-CN", {
        ...(compact ? {} : { year: "numeric" }),
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        ...(seconds ? { second: "2-digit" } : {}),
        hourCycle: "h23",
      });
}
export const flightTime = (value?: string) =>
  value?.match(/(?:^|T)(\d{2}:\d{2})/)?.[1] || value || "—";
export const minuteText = (value: number) =>
  `${String(Math.floor(value / 60)).padStart(2, "0")}:${String(value % 60).padStart(2, "0")}`;
export function windowText(value?: TimeWindow) {
  if (!value) return "时段未提供";
  const range = `${minuteText(value.start)}–${minuteText(value.end)}`,
    label = value.label.trim();
  return label && label !== range ? `${label} ${range}` : range;
}
export const textValue = (value: unknown) =>
  value === null || value === undefined || value === ""
    ? "未提供"
    : typeof value === "object"
      ? JSON.stringify(value)
      : String(value);
export const quoteBasis = (quote?: Quote | null) =>
  !quote
    ? "口径未提供"
    : `${quote.price_basis === "single_adult_list_price" ? "1 位成人" : quote.price_basis === "per_adult" ? "每位成人" : quote.price_kind === "total" ? "订单总价" : "候选价"} · ${quote.tax_included === true ? "含税" : quote.tax_included === false ? "未含税" : "税费未确认"}`;
export const intervalText = (seconds = 3600) =>
  seconds % 3600 === 0
    ? `每 ${seconds / 3600} 小时`
    : seconds % 60 === 0
      ? `每 ${seconds / 60} 分钟`
      : `每 ${seconds} 秒`;
export const tripStatus = (trip: Trip) =>
  trip.running
    ? "查询中"
    : trip.status === "paused" && !trip.last_run_at
      ? "待启动"
      : (
          {
            active: "监控中",
            paused: "已暂停",
            stopped: "已停止",
            completed: "已完成",
          } as Record<string, string>
        )[trip.status] || "未知状态";
export function safeBookingUrl(value?: string, settings?: Settings) {
  try {
    const url = new URL(value || "");
    if (url.protocol !== "https:" || url.username || url.password) return null;
    const configured = Object.values(settings?.channels || {}).some((c) => {
      const hosts = (c.booking_hosts || c.booking_domains || []) as string[],
        paths = (c.booking_paths || []) as string[];
      return (
        hosts.includes(url.hostname) &&
        (!paths.length || paths.some((p) => url.pathname.startsWith(p)))
      );
    });
    return configured ||
      (["google.com", "www.google.com"].includes(url.hostname) &&
        url.pathname.startsWith("/travel/flights")) ||
      (url.hostname === "m.ctrip.com" &&
        url.pathname.startsWith("/html5/flight/")) ||
      (url.hostname === "m.ly.com" && url.pathname.startsWith("/ft/touch/"))
      ? url.href
      : null;
  } catch {
    return null;
  }
}
export const jobSearch = (job: Job, quote?: Quote | null) =>
  [
    locationName(job.origin),
    locationName(job.destination),
    job.date,
    job.leg_label,
    windowText(job.window),
    job.stops === 0 ? "直飞" : "一次中转",
    quote?.airline,
    airlineName(quote?.airline),
    quote?.flight_number,
    quote?.departure_time,
    quote?.arrival_time,
    sourceName(providerId(quote)),
  ]
    .join(" ")
    .toLocaleLowerCase();
