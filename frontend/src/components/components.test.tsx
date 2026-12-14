import { useState } from "react";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { AppContext } from "@/lib/context";
import { Tabs } from "./common";
import { TripEditor } from "./trips/editor";
import { TripActions } from "./trips/actions";
import { PriceHistory } from "./quotes/price-history";
import { QuoteCard } from "./quotes/quote-card";
import { QuoteBoard } from "./quotes/quote-board";
import { MonitorPanel } from "./trips/monitor-panel";
import { context, job, quote, trip } from "@/test/fixtures";
import type { PriceRow } from "@/lib/types";
afterEach(() => vi.unstubAllGlobals());
const wrap = (node: React.ReactNode) => (
  <AppContext.Provider value={context()}>{node}</AppContext.Provider>
);
const json = (data: unknown) => ({ ok: true, json: async () => data });
it("supports keyboard tab selection with linked panels", async () => {
  function Demo() {
    const [value, setValue] = useState("one");
    return (
      <Tabs
        id="demo"
        label="test tabs"
        value={value}
        onChange={setValue}
        items={[
          { value: "one", label: "一" },
          { value: "two", label: "二" },
        ]}
      />
    );
  }
  render(<Demo />);
  const first = screen.getByRole("tab", { name: "一" });
  first.focus();
  await userEvent.keyboard("{ArrowRight}");
  expect(screen.getByRole("tab", { name: "二" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  expect(screen.getByRole("tab", { name: "二" })).toHaveFocus();
  expect(first).toHaveAttribute("aria-controls", "demo-one-panel");
});
it.each([
  ["仅保存", false],
  ["保存并验证", true],
])(
  "%s submits start:false and leaves activation separate",
  async (label, verify) => {
    const fetcher = vi.fn((_url, options) =>
        Promise.resolve(
          json(
            options.method === "PUT"
              ? { trip }
              : { valid: true, errors: [], warnings: [], bucket_count: 4 },
          ),
        ),
      ),
      saved = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("fetch", fetcher);
    render(
      wrap(<TripEditor open trip={trip} onClose={() => {}} onSaved={saved} />),
    );
    await userEvent.click(screen.getByRole("button", { name: label }));
    await waitFor(() => expect(saved).toHaveBeenCalledWith(trip, verify));
    const write = fetcher.mock.calls.find(
      ([, options]) => options.method === "PUT",
    );
    expect(JSON.parse(write![1].body)).toMatchObject({
      start: false,
      adults: 1,
      cabin: "economy",
      legs: [
        {
          origins: [
            expect.objectContaining({
              airports: ["CAN"],
              timezone: "Asia/Shanghai",
            }),
          ],
        },
      ],
    });
    expect(
      fetcher.mock.calls.some(([url]) => String(url).endsWith("/start")),
    ).toBe(false);
  },
);
it("keeps a server validation error visible without closing the draft", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue({
      ok: false,
      status: 409,
      json: async () => ({ error: "正在询价，暂不可编辑" }),
    }),
  );
  const saved = vi.fn(),
    close = vi.fn();
  render(wrap(<TripEditor open trip={trip} onClose={close} onSaved={saved} />));
  await userEvent.click(screen.getByRole("button", { name: "仅保存" }));
  await screen.findByText("正在询价，暂不可编辑");
  expect(saved).not.toHaveBeenCalled();
  expect(close).not.toHaveBeenCalled();
  expect(screen.getByLabelText("行程名称")).toHaveValue(trip.title);
});
it("retains native date input events through subsequent form renders", async () => {
  const fetcher = vi.fn((_url, options) =>
    Promise.resolve(
      json(
        options.method === "PUT"
          ? { trip }
          : { valid: true, errors: [], warnings: [], bucket_count: 4 },
      ),
    ),
  );
  vi.stubGlobal("fetch", fetcher);
  render(
    wrap(
      <TripEditor
        open
        trip={trip}
        onClose={() => {}}
        onSaved={async () => {}}
      />,
    ),
  );
  const date = screen.getByLabelText("去程出发日期");
  fireEvent.input(date, { target: { value: "2027-02-08" } });
  await userEvent.type(screen.getByLabelText("行程名称"), "修改");
  await userEvent.click(screen.getByRole("button", { name: "仅保存" }));
  await waitFor(() =>
    expect(
      fetcher.mock.calls.some(([, options]) => options.method === "PUT"),
    ).toBe(true),
  );
  const write = fetcher.mock.calls.find(
    ([, options]) => options.method === "PUT",
  )!;
  expect(JSON.parse(write[1].body).legs[0].date).toBe("2027-02-08");
});
it("monitor details default to collapsed after activation without overriding user choice", async () => {
  const validation = {
    status: "passed",
    revision: 1,
    can_enable: true,
    results: [],
    errors: [],
    warnings: [],
  };
  const { rerender } = render(
    wrap(<MonitorPanel trip={trip} validation={validation} />),
  );
  expect(screen.getByRole("button", { name: /监控详情/ })).toHaveAttribute(
    "aria-expanded",
    "true",
  );
  rerender(
    wrap(
      <MonitorPanel
        trip={{ ...trip, status: "active" }}
        validation={validation}
      />,
    ),
  );
  expect(screen.getByRole("button", { name: /监控详情/ })).toHaveAttribute(
    "aria-expanded",
    "false",
  );
  await userEvent.click(screen.getByRole("button", { name: /监控详情/ }));
  rerender(
    wrap(
      <MonitorPanel
        trip={{
          ...trip,
          status: "active",
          last_run_at: "2026-10-10T10:00:00Z",
        }}
        validation={validation}
      />,
    ),
  );
  expect(screen.getByRole("button", { name: /监控详情/ })).toHaveAttribute(
    "aria-expanded",
    "true",
  );
});
it("never offers activation for an unverified or stale revision", () => {
  const old = {
    status: "passed",
    revision: 2,
    can_enable: true,
    results: [],
    errors: [],
    warnings: [],
  };
  render(wrap(<TripActions trip={{ ...trip, route_validation: old }} />));
  expect(
    screen.queryByRole("button", { name: "启用监控" }),
  ).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "重新验证" })).toBeEnabled();
});
it("makes historical configurations read-only", () => {
  render(wrap(<TripActions trip={{ ...trip, is_historical: true }} />));
  expect(screen.getByText("历史配置只读")).toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});
it("keeps failed and zero-price observations explicit", () => {
  render(
    wrap(
      <QuoteCard
        trip={trip}
        row={{
          job,
          current: {
            job,
            status: "needs_login",
            price_minor: 0,
            error: "登录失效",
          },
        }}
        state={{ open: true, panel: "itinerary" }}
        onChange={() => {}}
      />,
    ),
  );
  expect(screen.queryByText("¥0")).not.toBeInTheDocument();
  expect(screen.getByText("暂无报价")).toBeInTheDocument();
  expect(
    within(screen.getByRole("tabpanel", { name: "查询状态" })).getByText(
      "登录失效",
    ),
  ).toBeInTheDocument();
});
it("lets keyboard users inspect timestamp, missing status and exact cents", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      json({
        points: [
          {
            observed_at: "2026-10-10T08:00:00Z",
            price_minor: 52501,
            status: "quote_received",
            provider_label: "携程",
          },
          {
            observed_at: "2026-10-10T09:00:00Z",
            price_minor: null,
            status: "needs_login",
          },
        ],
        has_more: false,
      }),
    ),
  );
  render(
    wrap(<PriceHistory tripId={trip.id} revision={1} unit={job.key} active />),
  );
  const slider = await screen.findByRole("slider");
  expect(slider).toHaveAttribute(
    "aria-valuetext",
    expect.stringContaining("需重新登录"),
  );
  fireEvent.change(slider, { target: { value: "0" } });
  expect(slider).toHaveAttribute(
    "aria-valuetext",
    expect.stringContaining("¥525.01"),
  );
  expect(screen.getByRole("status")).toHaveTextContent("2026");
});
it("a minimum-price jump selects its city group and clears conflicting filters", async () => {
  const other = { name: "厦门", airports: ["XMN"], timezone: "Asia/Shanghai" },
    configured = {
      ...trip,
      config: {
        ...trip.config,
        legs: [{ ...trip.config.legs[0], origins: [job.origin, other] }],
      },
    },
    jobs = [job, { ...job, key: "second-unit", origin: other }];
  const rows: PriceRow[] = jobs.map((j) => ({
    job: j,
    current: {
      job: j,
      status: "quote_received",
      price_minor: 52500,
      quote: {
        ...quote,
        origin_airport:
          typeof j.origin === "object" ? j.origin.airports[0] : "CAN",
      },
    },
  }));
  const { rerender } = render(
    wrap(<QuoteBoard trip={configured} rows={rows} active />),
  );
  await userEvent.selectOptions(
    screen.getByRole("combobox", { name: "出发时段" }),
    "1020:1440",
  );
  expect(screen.getByText("没有匹配的报价条件")).toBeInTheDocument();
  rerender(
    wrap(
      <QuoteBoard
        trip={configured}
        rows={rows}
        active
        target={{ unit: "second-unit", nonce: 1 }}
      />,
    ),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: /厦门.*福州.*去程/ }),
    ).toHaveAttribute("aria-pressed", "true"),
  );
  expect(screen.getByRole("combobox", { name: "出发时段" })).toHaveValue("all");
  expect(document.getElementById("quote-second-unit")).toHaveClass(
    "highlighted",
    "expanded",
  );
  await userEvent.selectOptions(
    screen.getByRole("combobox", { name: "出发时段" }),
    "1020:1440",
  );
  rerender(
    wrap(
      <QuoteBoard
        trip={configured}
        rows={rows}
        active={false}
        target={{ unit: "second-unit", nonce: 1 }}
      />,
    ),
  );
  rerender(
    wrap(
      <QuoteBoard
        trip={configured}
        rows={[...rows]}
        active
        target={{ unit: "second-unit", nonce: 1 }}
      />,
    ),
  );
  expect(screen.getByRole("combobox", { name: "出发时段" })).toHaveValue(
    "1020:1440",
  );
});
it("opens uncovered conditions when a deep link targets a failed quote", async () => {
  const rows: PriceRow[] = [
    {
      job,
      current: {
        job,
        status: "needs_login",
        error: "登录失效",
        price_minor: null,
      },
    },
  ];
  render(
    wrap(
      <QuoteBoard
        trip={trip}
        rows={rows}
        active
        target={{ unit: job.key, nonce: 1 }}
      />,
    ),
  );
  await waitFor(() =>
    expect(document.querySelector("details.uncovered-list")).toHaveAttribute(
      "open",
    ),
  );
  expect(screen.getByRole("tabpanel", { name: "查询状态" })).toHaveTextContent(
    "登录失效",
  );
});
