import { describe, expect, it } from "vitest";
import {
  changeLeg,
  commitCities,
  initialDraft,
  parseMinute,
  readLocations,
  readTripPayload,
  readWindows,
  reverseReturn,
} from "./trip-form";
import { catalog, trip } from "@/test/fixtures";
describe("trip configuration contract", () => {
  it("preserves original airports and timezone while editing", () => {
    const payload = readTripPayload(initialDraft(trip, catalog), catalog, trip);
    expect(payload.legs[0].origins[0]).toEqual(trip.config.legs[0].origins[0]);
    expect(payload.legs[0].windows).toEqual([
      { label: "下午", start: "12:00", end: "17:00" },
      { label: "晚间", start: "17:00", end: "24:00" },
    ]);
  });
  it("retains custom locations outside the catalog", () => {
    const custom = {
      ...trip,
      config: {
        ...trip.config,
        legs: [
          {
            ...trip.config.legs[0],
            destinations: [
              {
                name: "自定义城市",
                airports: ["CHC"],
                timezone: "Pacific/Auckland",
              },
            ],
          },
        ],
      },
    };
    const payload = readTripPayload(
      initialDraft(custom, catalog),
      catalog,
      custom,
    );
    expect(payload.legs[0].destinations[0]).toEqual(
      custom.config.legs[0].destinations[0],
    );
  });
  it("commits comma-separated cities without dropping pending text", () => {
    expect(commitCities({ names: ["广州"], text: "广州，福州、厦门" })).toEqual(
      { names: ["广州", "福州", "厦门"], text: "" },
    );
  });
  it("keeps the return in sync until it is explicitly edited", () => {
    let d = initialDraft(undefined, catalog);
    d = changeLeg(d, 0, "origins", { names: ["广州"], text: "" });
    d = changeLeg(d, 0, "destinations", { names: ["福州"], text: "" });
    expect(d.legs[1].origins.names).toEqual(["福州"]);
    d = changeLeg(d, 1, "origins", { names: ["厦门"], text: "" });
    d = changeLeg(d, 0, "destinations", { names: ["香港"], text: "" });
    expect(d.legs[1].origins.names).toEqual(["厦门"]);
    expect(reverseReturn(d).legs[1].origins.names).toEqual(["香港"]);
  });
  it("supports adjacent custom windows including an end of 24:00", () => {
    const l = {
      ...initialDraft(trip, catalog).legs[0],
      mode: "custom" as const,
      windows: [
        { label: "", start: "17:00", end: "24:00" },
        { label: "早班", start: "6:00", end: "17:00" },
      ],
    };
    expect(readWindows(l, catalog.windows, 0)).toEqual([
      { label: "早班", start: "06:00", end: "17:00" },
      { label: "17:00–24:00", start: "17:00", end: "24:00" },
    ]);
  });
  it("rejects overlaps and crossing midnight", () => {
    const l = {
      ...initialDraft(trip, catalog).legs[0],
      mode: "custom" as const,
      windows: [
        { label: "", start: "6:00", end: "12:00" },
        { label: "", start: "11:00", end: "17:00" },
      ],
    };
    expect(() => readWindows(l, catalog.windows, 0)).toThrow("不能重叠");
    l.windows = [{ label: "", start: "22:00", end: "06:00" }];
    expect(() => readWindows(l, catalog.windows, 0)).toThrow("跨午夜");
  });
  it("rejects malformed times and a start of 24:00", () => {
    for (const value of ["06:60", "25:00", "7", "24:00"])
      expect(() => parseMinute(value, false, "field")).toThrow();
    expect(parseMinute("24:00", true, "field")).toBe(1440);
  });
  it("requires at least one window and stop type", () => {
    const d = initialDraft(trip, catalog);
    d.legs[0].presets = [];
    expect(() => readTripPayload(d, catalog, trip)).toThrow("至少选择一个");
    d.legs[0].presets = ["720:1020"];
    d.legs[0].stops = [];
    expect(() => readTripPayload(d, catalog, trip)).toThrow("至少选择一种");
  });
  it("checks return ordering and invalid calendar dates", () => {
    const d = initialDraft(trip, catalog);
    d.round = true;
    d.legs[1] = {
      ...d.legs[0],
      origins: d.legs[0].destinations,
      destinations: d.legs[0].origins,
      date: "2027-02-06",
    };
    expect(() => readTripPayload(d, catalog)).toThrow("不能早于");
    d.round = false;
    d.legs[0].date = "2027-02-30";
    expect(() => readTripPayload(d, catalog)).toThrow("出发日期");
  });
  it("requires complete, unique custom airports with a real timezone", () => {
    expect(() =>
      readLocations([
        { name: "自定义", airports: "XXXX", timezone: "Asia/Shanghai" },
      ]),
    ).toThrow("机场代码");
    expect(() =>
      readLocations([
        { name: "自定义", airports: "CHC", timezone: "invalid/zone" },
      ]),
    ).toThrow("时区");
    const l = {
      name: "自定义",
      airports: "chc,CHC",
      timezone: "Pacific/Auckland",
    };
    expect(readLocations([l]).get(l.name)?.airports).toEqual(["CHC"]);
    expect(() => readLocations([l, l])).toThrow("不能重复");
  });
  it("rejects the same city, more than five cities and excessive conditions", () => {
    const d = initialDraft(trip, catalog);
    d.legs[0].destinations.names = ["广州"];
    expect(() => readTripPayload(d, catalog)).toThrow("不能相同");
    d.legs[0].origins.names = ["A", "B", "C", "D", "E", "F"];
    expect(() => readTripPayload(d, catalog)).toThrow("1–5");
    d.legs[0].origins.names.pop();
    d.legs[0].destinations.names = ["G", "H", "I", "J", "K"];
    d.legs[0].mode = "custom";
    d.legs[0].windows = Array.from({ length: 8 }, (_, i) => ({
      label: "",
      start: `${i}:00`,
      end: `${i + 1}:00`,
    }));
    expect(() => readTripPayload(d, catalog)).toThrow("256");
  });
});
