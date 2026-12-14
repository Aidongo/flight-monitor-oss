import { ArrowRight, Plus, RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useApp } from "@/lib/context";
import {
  dateTime,
  intervalText,
  locationName,
  money,
  providerId,
  sourceName,
  tripStatus,
} from "@/lib/format";
import { Empty, Pill, Disclosure, Notice, Loading } from "../common";
import { TripActions } from "./actions";
import { useResource } from "@/hooks/use-resource";
import { request, tripPath } from "@/lib/api";
import { useState } from "react";
import type { Trip } from "@/lib/types";

export function Overview() {
  const app = useApp(),
    trips = app.state.trips;
  return (
    <>
      <div className="page-heading">
        <div>
          <p className="eyebrow">机票价格观察</p>
          <h1>我的行程</h1>
          <p className="muted">找到合适的价格，再决定出发。</p>
        </div>
        <Button onClick={() => app.edit()}>
          <Plus size={17} />
          新建行程
        </Button>
      </div>
      <div className="overview-stats">
        <div>
          <span>监控中</span>
          <strong>
            {trips.filter((t) => t.status === "active").length}
            <small> 个行程</small>
          </strong>
        </div>
        <div>
          <span>比较条件</span>
          <strong>
            {trips.reduce((n, t) => n + (t.bucket_count || 0), 0)}
            <small> 项</small>
          </strong>
        </div>
        <div>
          <span>已建立基线</span>
          <strong>
            {trips.reduce((n, t) => n + (t.summary?.historical_count || 0), 0)}
            <small> 项</small>
          </strong>
        </div>
        <p>
          {intervalText(app.settings.interval_seconds)}查询 · 只提醒历史新低
        </p>
      </div>
      {trips.length ? (
        <section className="trip-list" aria-label="行程列表">
          {trips.map((trip) => (
            <article className="trip-overview-row" key={trip.id}>
              <div className="trip-overview-main">
                <div className="trip-overview-name">
                  <button
                    onClick={() =>
                      app.navigate({
                        trip: trip.id,
                        revision: null,
                        unit: null,
                      })
                    }
                  >
                    <h2>{trip.title}</h2>
                  </button>
                  <Pill tone={trip.status === "active" ? "success" : "neutral"}>
                    {tripStatus(trip)}
                  </Pill>
                </div>
                <div className="overview-routes">
                  {trip.config.legs.map((leg, i) => (
                    <p key={i}>
                      <span>{leg.label || (i ? "返程" : "去程")}</span>
                      {leg.origins.map(locationName).join(" / ")}
                      <ArrowRight size={14} />
                      {leg.destinations.map(locationName).join(" / ")}
                      <time>{leg.date}</time>
                    </p>
                  ))}
                </div>
                <div className="overview-meta">
                  <span>{trip.bucket_count || 0} 个条件</span>
                  <span>最近查询 {dateTime(trip.last_run_at, true)}</span>
                  {trip.latest_run && (
                    <span>
                      有效 {trip.latest_run.quote_count ?? "—"} /{" "}
                      {trip.latest_run.job_total ?? "—"}
                    </span>
                  )}
                </div>
              </div>
              <div className="overview-leg-prices">
                {trip.config.legs.map((leg, i) => {
                  const summary = trip.summary?.leg_prices?.find(
                      (v) => v.leg_index === i,
                    ),
                    price = summary?.expired
                      ? "—"
                      : money(summary?.current_min_price_minor);
                  return (
                    <div key={i}>
                      <span>
                        {leg.label || (i ? "返程" : "去程")} · 已收录最低
                      </span>
                      <strong className={price === "—" ? "no-price" : ""}>
                        {price === "—" ? "暂无有效报价" : price}
                      </strong>
                      <small>
                        {price === "—"
                          ? "首次有效查询后建立记录"
                          : `${sourceName(providerId(summary?.quote), app.settings)} · ${dateTime(summary?.observed_at, true)}`}
                      </small>
                    </div>
                  );
                })}
              </div>
              <div className="overview-row-actions">
                <Button
                  variant="outline"
                  onClick={() =>
                    app.navigate({ trip: trip.id, revision: null, unit: null })
                  }
                >
                  查看报价
                  <ArrowRight size={16} />
                </Button>
                <TripActions trip={trip} compact />
              </div>
            </article>
          ))}
        </section>
      ) : (
        <Empty title="开始监控一次行程">
          添加路线、日期和出发时段，验证后即可启用。
          <br />
          <Button className="mt-4" onClick={() => app.edit()}>
            添加行程
          </Button>
        </Empty>
      )}
      <DeletedTrips />
    </>
  );
}
function DeletedTrips() {
  const app = useApp(),
    [open, setOpen] = useState(false),
    [busy, setBusy] = useState<string | null>(null),
    resource = useResource<{ trips: Trip[] }>(
      open ? "/api/trips/deleted" : null,
      0,
      app.refreshKey,
    );
  async function restore(trip: Trip) {
    if (busy) return;
    setBusy(trip.id);
    try {
      await request(tripPath(trip.id, "/restore"), {
        method: "POST",
        body: {},
      });
      app.refresh();
      resource.reload();
      app.notify("行程已恢复，保持暂停状态。请验证当前配置后再启用。");
    } catch (error) {
      app.notify((error as Error).message);
    } finally {
      setBusy(null);
    }
  }
  return (
    <details
      className="deleted-trips"
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary>
        已删除行程
        <RotateCcw size={15} />
      </summary>
      {open && (
        <div>
          {resource.loading ? (
            <Loading />
          ) : resource.error ? (
            <Notice tone="danger">
              {resource.error}
              <Button variant="ghost" onClick={resource.reload}>
                重试
              </Button>
            </Notice>
          ) : resource.data?.trips.length ? (
            resource.data.trips.map((trip) => (
              <div className="deleted-trip" key={trip.id}>
                <div>
                  <strong>{trip.title}</strong>
                  <p className="muted text-xs">
                    删除于 {dateTime(trip.deleted_at)}
                  </p>
                </div>
                <Button
                  variant="outline"
                  disabled={!!busy}
                  onClick={() => void restore(trip)}
                >
                  恢复行程
                </Button>
              </div>
            ))
          ) : (
            <p className="muted text-sm">暂无已删除行程。</p>
          )}
        </div>
      )}
    </details>
  );
}
