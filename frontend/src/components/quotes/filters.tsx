import { Search, SlidersHorizontal, RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SelectField } from "../common";
import { useApp } from "@/lib/context";
import { useState } from "react";
import {
  minuteText,
  money,
  providerId,
  sourceName,
  jobSearch,
} from "@/lib/format";
import type { Job, Observation, Trip } from "@/lib/types";
export interface Filters {
  direction: string;
  window: string;
  stops: string;
  status: string;
  provider: string;
  search: string;
  sort: string;
}
export const defaultFilters: Filters = {
  direction: "all",
  window: "all",
  stops: "all",
  status: "all",
  provider: "all",
  search: "",
  sort: "current_asc",
};
export function matchesFilters(
  job: Job,
  observation: Observation | null | undefined,
  f: Filters,
) {
  const priced = money(observation?.price_minor) !== "—";
  return (
    (f.direction === "all" || f.direction === String(job.leg_index)) &&
    (f.window === "all" ||
      f.window === `${job.window?.start}:${job.window?.end}`) &&
    (f.stops === "all" || f.stops === String(job.stops)) &&
    (f.status === "all" ||
      (f.status === "priced" && priced) ||
      (f.status === "missing" && !priced) ||
      (f.status === "failed" &&
        ["error", "failed"].includes(observation?.status || "")) ||
      f.status === observation?.status) &&
    (f.provider === "all" || f.provider === providerId(observation?.quote)) &&
    (!f.search.trim() ||
      jobSearch(job, observation?.quote).includes(
        f.search.trim().toLocaleLowerCase(),
      ))
  );
}
export function FilterBar({
  trip,
  filters,
  onChange,
  history = false,
}: {
  trip: Trip;
  filters: Filters;
  onChange(value: Filters): void;
  history?: boolean;
}) {
  const app = useApp(),
    [more, setMore] = useState(false),
    change = (key: keyof Filters, value: string) =>
      onChange({ ...filters, [key]: value });
  const windows = new Map<string, string>();
  trip.config.legs.forEach((leg, i) => {
    if (filters.direction !== "all" && filters.direction !== String(i)) return;
    leg.windows.forEach((w) =>
      windows.set(
        `${w.start}:${w.end}`,
        `${w.label} ${minuteText(w.start)}–${minuteText(w.end)}`,
      ),
    );
  });
  const reset = history
    ? { ...defaultFilters, sort: "default" }
    : defaultFilters;
  const sorts = [
    ...(history ? [{ value: "default", label: "最新轮次" }] : []),
    { value: "current_asc", label: "价格升序" },
    { value: "current_desc", label: "价格降序" },
    ...(!history
      ? [
          { value: "departure", label: "起飞时间" },
          { value: "historical_asc", label: "历史价升序" },
          { value: "historical_desc", label: "历史价降序" },
        ]
      : []),
  ];
  return (
    <div className="filter-bar">
      <div className="filter-primary">
        <SelectField
          compact
          label="行程方向"
          value={filters.direction}
          onChange={(v) =>
            onChange({ ...filters, direction: v, window: "all" })
          }
          options={[
            { value: "all", label: "全部方向" },
            ...trip.config.legs.map((l, i) => ({
              value: String(i),
              label: l.label || (i ? "返程" : "去程"),
            })),
          ]}
        />
        <SelectField
          compact
          label="出发时段"
          value={filters.window}
          onChange={(v) => change("window", v)}
          options={[
            { value: "all", label: "全部时段" },
            ...Array.from(windows, ([value, label]) => ({ value, label })),
          ]}
        />
        <SelectField
          compact
          label="价格排序"
          value={filters.sort}
          onChange={(v) => change("sort", v)}
          options={sorts}
        />
        <div className="filter-actions">
          <Button
            variant="ghost"
            aria-expanded={more}
            onClick={() => setMore((v) => !v)}
          >
            <SlidersHorizontal size={15} />
            更多筛选
          </Button>
          <Button
            variant="ghost"
            aria-label="重置筛选"
            title="重置筛选"
            disabled={JSON.stringify(filters) === JSON.stringify(reset)}
            onClick={() => onChange({ ...reset })}
          >
            <RotateCcw size={15} />
          </Button>
        </div>
      </div>
      {more && (
        <div className="filter-extra">
          <SelectField
            label="直飞／中转"
            value={filters.stops}
            onChange={(v) => change("stops", v)}
            options={[
              { value: "all", label: "全部航程" },
              { value: "0", label: "直飞" },
              { value: "1", label: "一次中转" },
            ]}
          />
          <SelectField
            label="报价状态"
            value={filters.status}
            onChange={(v) => change("status", v)}
            options={[
              { value: "all", label: "全部状态" },
              { value: "priced", label: "已取得报价" },
              { value: "missing", label: "未取得报价" },
              { value: "needs_login", label: "需重新登录" },
              { value: "failed", label: "询价失败" },
              { value: "unsupported", label: "能力未支持" },
            ]}
          />
          <SelectField
            label="报价渠道"
            value={filters.provider}
            onChange={(v) => change("provider", v)}
            options={[
              { value: "all", label: "全部渠道" },
              ...Object.keys(app.settings.channels || {}).map((id) => ({
                value: id,
                label: sourceName(id, app.settings),
              })),
            ]}
          />
          <label className="search-field">
            <span>城市或航班号</span>
            <div>
              <Search size={16} aria-hidden="true" />
              <Input
                value={filters.search}
                onChange={(e) => change("search", e.target.value)}
                placeholder="如：厦门、MF851"
              />
            </div>
          </label>
        </div>
      )}
    </div>
  );
}
