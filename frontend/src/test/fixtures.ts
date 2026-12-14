import type { AppContextValue } from "@/lib/context";
import type { Catalog, Job, Quote, Trip } from "@/lib/types";
export const catalog: Catalog = {
  cities: [
    { name: "广州", airports: ["CAN"], timezone: "Asia/Shanghai" },
    { name: "福州", airports: ["FOC"], timezone: "Asia/Shanghai" },
  ],
  windows: [
    { label: "下午", start: 720, end: 1020 },
    { label: "晚间", start: 1020, end: 1440 },
  ],
};
export const trip: Trip = {
  id: "test-trip",
  title: "隔离测试行程",
  revision: 1,
  current_revision: 1,
  status: "paused",
  bucket_count: 4,
  config: {
    adults: 1,
    cabin: "economy",
    currency: "CNY",
    legs: [
      {
        label: "去程",
        date: "2027-02-07",
        origins: [catalog.cities[0]],
        destinations: [catalog.cities[1]],
        stops: [0, 1],
        windows: catalog.windows,
      },
    ],
  },
};
export const job: Job = {
  key: "test-unit",
  leg_index: 0,
  leg_label: "去程",
  origin: catalog.cities[0],
  destination: catalog.cities[1],
  date: "2027-02-07",
  window: catalog.windows[0],
  stops: 0,
  adults: 1,
  cabin: "economy",
};
export const quote: Quote = {
  price_minor: 52500,
  airline: "MF",
  flight_number: "MF8324",
  origin_airport: "CAN",
  destination_airport: "FOC",
  departure_time: "13:05",
  arrival_time: "14:40",
  departure_date: "2027-02-07",
  arrival_date: "2027-02-07",
  duration_minutes: 95,
  stops: 0,
  channel: "ctrip",
  tax_included: null,
  price_basis: "single_adult_list_price",
  fetched_at: "2026-10-10T08:26:00Z",
};
export function context(
  overrides: Partial<AppContextValue> = {},
): AppContextValue {
  return {
    state: { trips: [trip], settings: {}, notifications: [] },
    settings: {
      supported_adults: [1],
      supported_cabins: ["economy"],
      channels: { ctrip: { label: "携程" } },
    },
    catalog,
    navigation: { trip: trip.id, revision: null, unit: null },
    refreshKey: 0,
    refresh() {},
    notify() {},
    navigate() {},
    edit() {},
    remove() {},
    async action() {},
    pending: new Set(),
    ...overrides,
  };
}
