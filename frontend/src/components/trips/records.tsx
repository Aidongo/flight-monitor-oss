import { useState } from "react";
import { ArrowRight, ChevronLeft, ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApp } from "@/lib/context";
import { useResource } from "@/hooks/use-resource";
import { queryString, tripPath } from "@/lib/api";
import { layout } from "@/lib/domain";
import {
  dateTime,
  locationName,
  money,
  sourceName,
  providerId,
  windowText,
} from "@/lib/format";
import {
  Disclosure,
  Empty,
  Loading,
  Notice,
  Pill,
  SelectField,
} from "../common";
import { FilterBar, defaultFilters, matchesFilters } from "../quotes/filters";
import { CollectionInfo, QuoteMetadata } from "../quotes/metadata";
import { missingStatus } from "../quotes/quote-card";
import type { Job, PageData, Trip } from "@/lib/types";

function JobLabel({ job }: { job: Job }) {
  return (
    <div className="job-label">
      <strong>
        {locationName(job.origin)} <ArrowRight size={14} />{" "}
        {locationName(job.destination)}
      </strong>
      <span>
        {job.leg_label} · {job.date} · {windowText(job.window)} ·{" "}
        {job.stops === 0 ? "直飞" : "一次中转"}
      </span>
    </div>
  );
}
function Pagination({
  data,
  onChange,
  loading,
}: {
  data: PageData;
  onChange(page: number): void;
  loading: boolean;
}) {
  const page = data.page || 1,
    pages = data.total_pages || 1;
  return pages > 1 || page > 1 ? (
    <nav className="pagination" aria-label="记录分页">
      <Button
        variant="outline"
        disabled={page <= 1 || loading}
        onClick={() => onChange(page - 1)}
      >
        <ChevronLeft size={16} />
        上一页
      </Button>
      <span>
        {page} / {pages}
      </span>
      <Button
        variant="outline"
        disabled={page >= pages || loading}
        onClick={() => onChange(page + 1)}
      >
        下一页
        <ChevronRight size={16} />
      </Button>
    </nav>
  ) : null;
}
export function HistoryRecords({
  trip,
  active,
}: {
  trip: Trip;
  active: boolean;
}) {
  const app = useApp(),
    [filters, setFilters] = useState({ ...defaultFilters, sort: "default" }),
    [page, setPage] = useState(1),
    [dates, setDates] = useState({ from: "", to: "" }),
    [range, setRange] = useState(dates),
    [error, setError] = useState("");
  const resource = useResource<PageData>(
      active
        ? `${tripPath(trip.id, "/history")}?${queryString({ revision: trip.revision, page, page_size: 10, date_from: range.from, date_to: range.to })}`
        : null,
      10000,
      app.refreshKey,
    ),
    filtering = Object.entries(filters).some(
      ([k, v]) =>
        v !==
        (k === "sort"
          ? "default"
          : defaultFilters[k as keyof typeof defaultFilters]),
    );
  const rounds = (resource.data?.rounds || [])
    .map((run) => ({
      ...run,
      filtered: (run.observations || [])
        .filter((o) => matchesFilters(o.job, o, filters))
        .sort((a, b) =>
          filters.sort === "default"
            ? 0
            : layout.comparePrices(
                a.price_minor,
                b.price_minor,
                filters.sort === "current_desc",
              ),
        ),
    }))
    .filter((run) => !filtering || run.filtered.length);
  return (
    <section aria-label="查询历史">
      <FilterBar trip={trip} filters={filters} onChange={setFilters} history />
      <form
        className="history-date-controls"
        onSubmit={(e) => {
          e.preventDefault();
          if (dates.from && dates.to && dates.from > dates.to) {
            setError("开始日期不能晚于结束日期。");
            return;
          }
          setError("");
          setPage(1);
          setRange({ ...dates });
          resource.reload();
        }}
      >
        <label>
          <span>开始日期</span>
          <Input
            type="date"
            aria-label="查询开始日期"
            value={dates.from}
            onInput={(e) => {
              const value = e.currentTarget.value;
              setDates((d) => ({ ...d, from: value }));
            }}
            onChange={(e) => setDates((d) => ({ ...d, from: e.target.value }))}
          />
        </label>
        <span className="muted">至</span>
        <label>
          <span>结束日期</span>
          <Input
            type="date"
            aria-label="查询结束日期"
            value={dates.to}
            onInput={(e) => {
              const value = e.currentTarget.value;
              setDates((d) => ({ ...d, to: value }));
            }}
            onChange={(e) => setDates((d) => ({ ...d, to: e.target.value }))}
          />
        </label>
        <Button variant="outline" disabled={resource.loading}>
          查询
        </Button>
      </form>
      {(error || resource.error) && (
        <Notice tone="danger">{error || resource.error}</Notice>
      )}
      {resource.loading && !resource.data ? (
        <Loading text="正在读取查询轮次…" />
      ) : !resource.data ? (
        <Empty title="无法读取查询历史" retry={resource.reload}>
          请检查本机服务。
        </Empty>
      ) : (
        <>
          <div className="results-caption">
            共 {resource.data.total} 轮
            {filtering && ` · 本页匹配 ${rounds.length} 轮`}
            <span>筛选作用于当前页</span>
          </div>
          {!rounds.length ? (
            <Empty title={filtering ? "本页没有匹配记录" : "尚无查询历史"}>
              {filtering
                ? "可翻页、重置筛选或缩小查询日期范围。"
                : "每轮查询会保留报价、未覆盖和失败记录。"}
            </Empty>
          ) : (
            <div className="history-list">
              {rounds.map((run) => (
                <details className="history-round" key={run.id}>
                  <summary>
                    <span>
                      <strong>{dateTime(run.started_at)}</strong>
                      <Pill
                        tone={
                          run.status === "failed"
                            ? "danger"
                            : run.status === "partial"
                              ? "warning"
                              : "neutral"
                        }
                      >
                        {(
                          {
                            running: "查询中",
                            completed: "完成",
                            partial: "部分覆盖",
                            failed: "失败",
                            cancelled: "已中断",
                            interrupted: "已中断",
                          } as Record<string, string>
                        )[run.status] || run.status}
                      </Pill>
                    </span>
                    <span className="round-counts">
                      处理 {run.processed_count ?? run.job_done ?? 0}/
                      {run.job_total || 0} · 有效 {run.quote_count || 0} ·
                      未覆盖 {run.uncovered_count || 0} · 新低{" "}
                      {run.low_count || 0}
                      <ChevronRight size={16} />
                    </span>
                  </summary>
                  <div>
                    {run.filtered.map((o, i) => (
                      <article
                        className="history-observation"
                        key={`${o.job.key}:${i}`}
                      >
                        <div className="record-row">
                          <JobLabel job={o.job} />
                          <strong className="record-price">
                            {money(o.price_minor) !== "—"
                              ? money(o.price_minor)
                              : missingStatus(o.status)}
                          </strong>
                        </div>
                        <Disclosure title="查看航班与采集记录">
                          <QuoteMetadata
                            quote={o.quote}
                            job={o.job}
                            withTimeline
                          />
                          <CollectionInfo observation={o} />
                        </Disclosure>
                      </article>
                    ))}
                    {!run.filtered.length && (
                      <p className="muted text-sm">此轮未产生观测记录。</p>
                    )}
                  </div>
                </details>
              ))}
            </div>
          )}
          <Pagination
            data={resource.data}
            onChange={setPage}
            loading={resource.loading}
          />
        </>
      )}
    </section>
  );
}
const notificationLabels: Record<string, string> = {
  pending: "等待提交",
  submitting: "正在提交",
  submitted: "已提交系统",
  unconfirmed: "提交结果未确认",
  failed: "提交失败",
  superseded: "已被后续通知替代",
};
export function NotificationRecords({
  trip,
  active,
}: {
  trip: Trip;
  active: boolean;
}) {
  const app = useApp(),
    [scope, setScope] = useState("current"),
    [page, setPage] = useState(1);
  const resource = useResource<PageData>(
    active
      ? `${tripPath(trip.id, "/notifications")}?${queryString({ revision: trip.revision, scope, page, page_size: 20 })}`
      : null,
    10000,
    app.refreshKey,
  );
  return (
    <section aria-label="低价通知">
      <div className="notification-toolbar">
        <SelectField
          compact
          label="通知范围"
          value={scope}
          onChange={(v) => {
            setScope(v);
            setPage(1);
          }}
          options={[
            {
              value: "current",
              label: trip.is_historical
                ? `所选配置 ${trip.revision}`
                : "当前配置",
            },
            { value: "all", label: "全部配置（含历史）" },
          ]}
        />
        <span>{resource.data?.total || 0} 条通知</span>
      </div>
      {resource.error && <Notice tone="danger">{resource.error}</Notice>}
      {resource.loading && !resource.data ? (
        <Loading text="正在读取通知…" />
      ) : !resource.data ? (
        <Empty title="无法读取通知" retry={resource.reload}>
          请检查本机服务。
        </Empty>
      ) : (
        <>
          {!(resource.data.items || []).length ? (
            <Empty title="还没有低价通知">
              首次查询建立基线；刷新历史新低后记录系统提交状态。
            </Empty>
          ) : (
            <div className="notification-list">
              {resource.data.items!.map((n) => (
                <article className="notification-item" key={n.id}>
                  <header>
                    <div>
                      <h3>
                        {n.payload?.title ||
                          n.payload?.trip_title ||
                          "航班价格更新"}
                      </h3>
                      <p>
                        {dateTime(n.created_at)} · 配置{" "}
                        {n.revision || n.payload?.revision || "未记录"} ·{" "}
                        {(n.channel_labels || []).join(" / ")}
                      </p>
                    </div>
                    <Pill
                      tone={
                        n.status === "failed"
                          ? "danger"
                          : n.status === "submitted"
                            ? "success"
                            : "warning"
                      }
                    >
                      {notificationLabels[n.status] || "未知状态"}
                    </Pill>
                  </header>
                  {(n.payload?.events || []).map((event, i) => (
                    <div className="notification-event" key={i}>
                      <div className="record-row">
                        <JobLabel job={event.job} />
                        <div className="notification-price">
                          {event.previous_price_minor && (
                            <del>{money(event.previous_price_minor)}</del>
                          )}
                          <strong>{money(event.price_minor)}</strong>
                        </div>
                      </div>
                      <p className="muted text-sm">
                        {sourceName(providerId(event.quote), app.settings)} ·{" "}
                        {event.quote?.flight_number}
                      </p>
                      <div className="notification-event-actions">
                        <Button
                          variant="ghost"
                          disabled={!event.job.key}
                          onClick={() =>
                            app.navigate({
                              trip: trip.id,
                              revision:
                                n.revision ||
                                n.payload?.revision ||
                                trip.revision,
                              unit: event.job.key,
                            })
                          }
                        >
                          查看对应报价
                          <ArrowRight size={15} />
                        </Button>
                        <Disclosure title="票价与预订信息">
                          <QuoteMetadata
                            quote={event.quote}
                            job={event.job}
                            withTimeline
                          />
                        </Disclosure>
                      </div>
                    </div>
                  ))}
                  {n.error && <Notice tone="danger">{n.error}</Notice>}
                </article>
              ))}
            </div>
          )}
          <Pagination
            data={resource.data}
            onChange={setPage}
            loading={resource.loading}
          />
        </>
      )}
    </section>
  );
}
