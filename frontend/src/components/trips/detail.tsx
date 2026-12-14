import { useEffect, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  CornerDownLeft,
  ChevronDown,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useApp } from "@/lib/context";
import { useResource } from "@/hooks/use-resource";
import { queryString, tripPath } from "@/lib/api";
import { layout, lifecycle } from "@/lib/domain";
import {
  dateTime,
  locationName,
  money,
  providerId,
  sourceName,
} from "@/lib/format";
import { Empty, Loading, Notice, SelectField, Tabs } from "../common";
import { QuoteBoard, type QuoteJump } from "../quotes/quote-board";
import { TripActions } from "./actions";
import { MonitorPanel } from "./monitor-panel";
import { HistoryRecords, NotificationRecords } from "./records";
import type { Detail, LocationValue, Trip } from "@/lib/types";
function Endpoint({ values }: { values: LocationValue[] }) {
  return (
    <div className="trip-endpoint">
      <strong>{values.map(locationName).join(" / ")}</strong>
      <small>
        {[
          ...new Set(
            values.flatMap((v) => (typeof v === "object" ? v.airports : [])),
          ),
        ].join(" / ")}
      </small>
    </div>
  );
}
function DateLabel({ date }: { date: string }) {
  const parsed = new Date(`${date}T00:00:00Z`),
    valid =
      Number.isFinite(parsed.getTime()) &&
      parsed.toISOString().slice(0, 10) === date;
  return (
    <time dateTime={date}>
      <strong>
        {valid
          ? `${Number(date.slice(5, 7))}月${Number(date.slice(8, 10))}日`
          : date}
      </strong>
      <span>
        {valid &&
          `${date.slice(0, 4)} · 周${"日一二三四五六"[parsed.getUTCDay()]}`}
      </span>
    </time>
  );
}
export function TripDetail() {
  const app = useApp(),
    { trip: id, revision } = app.navigation;
  const live = app.state.trips.find((t) => t.id === id),
    resource = useResource<Detail>(
      id
        ? `${tripPath(id)}${revision ? `?${queryString({ revision })}` : ""}`
        : null,
      live?.running || live?.route_validation?.status === "running"
        ? 2000
        : 10000,
      app.refreshKey,
    );
  return (
    <div className="detail-page">
      <Button
        variant="ghost"
        className="back-link"
        onClick={() => app.navigate({ trip: null, revision: null, unit: null })}
      >
        <ArrowLeft size={16} />
        行程总览
      </Button>
      {resource.error && (
        <Notice tone="danger">
          {resource.error}
          {resource.data && "；下方保留上次读取的数据，请留意采集时间。"}
        </Notice>
      )}
      {resource.loading && !resource.data ? (
        <Loading text="正在读取行程报价…" />
      ) : resource.data ? (
        <TripContent
          key={`${id}:${resource.data.trip.revision}`}
          detail={resource.data}
          live={live}
        />
      ) : (
        <Empty title="无法读取行程" retry={resource.reload}>
          行程可能已删除，或本机服务暂时不可用。
        </Empty>
      )}
    </div>
  );
}
function TripContent({ detail, live }: { detail: Detail; live?: Trip }) {
  const app = useApp(),
    trip = detail.trip,
    validation = lifecycle.routeValidation(trip, detail.route_validation),
    [tab, setTab] = useState("prices"),
    [routesOpen, setRoutesOpen] = useState(false),
    [jump, setJump] = useState<QuoteJump | undefined>(() =>
      app.navigation.unit ? { unit: app.navigation.unit, nonce: 0 } : undefined,
    ),
    prefix = `trip-${trip.id}`;
  useEffect(() => {
    if (app.navigation.unit) {
      setTab("prices");
      setJump((j) => ({
        unit: app.navigation.unit!,
        nonce: (j?.nonce || 0) + 1,
      }));
    }
  }, [app.navigation]);
  const goToMinimum = (unit: string) => {
    setTab("prices");
    setJump((j) => ({ unit, nonce: (j?.nonce || 0) + 1 }));
    app.navigate({
      trip: trip.id,
      revision: trip.is_historical ? trip.revision : null,
      unit,
    });
  };
  return (
    <>
      <section className="trip-hero">
        <div className="trip-hero-heading">
          <div>
            <span className="eyebrow">行程监控</span>
            <h1>{trip.title}</h1>
          </div>
          <TripActions trip={trip} />
        </div>
        <div className="trip-leg-overviews">
          {trip.config.legs.map((leg, i) => {
            const price = trip.summary?.leg_prices?.find(
                (p) => p.leg_index === i,
              ),
              priced =
                !price?.expired &&
                money(price?.current_min_price_minor) !== "—",
              row = priced ? layout.lowestRow(detail.prices, price) : null;
            return (
              <article className="trip-leg-overview" key={i}>
                <div className="trip-leg-route">
                  <div className="trip-leg-topline">
                    <span className={i ? "leg-label return" : "leg-label"}>
                      {leg.label || (i ? "返程" : "去程")}
                    </span>
                    <DateLabel date={leg.date} />
                    <button
                      type="button"
                      className="mobile-route-toggle"
                      aria-expanded={routesOpen}
                      aria-controls={`route-${trip.id}-${i}`}
                      onClick={() => setRoutesOpen((value) => !value)}
                    >
                      路线
                      <ChevronDown
                        size={14}
                        className={routesOpen ? "rotated" : ""}
                      />
                    </button>
                  </div>
                  <div
                    id={`route-${trip.id}-${i}`}
                    className={`trip-leg-path${routesOpen ? " shown" : ""}`}
                  >
                    <Endpoint values={leg.origins} />
                    <ArrowRight size={20} aria-hidden="true" />
                    <Endpoint values={leg.destinations} />
                  </div>
                </div>
                <div className="leg-price-overview">
                  <span>
                    {trip.is_historical ? "历史配置低价" : "已收录最低"}
                  </span>
                  {row ? (
                    <button
                      className="minimum-jump"
                      onClick={() => goToMinimum(row.job.key)}
                      title="切换城市组合并定位对应航班"
                      aria-label={`查看${leg.label}最低价 ${money(price?.current_min_price_minor)} 对应的航班`}
                    >
                      <strong>{money(price?.current_min_price_minor)}</strong>
                      <CornerDownLeft size={17} />
                    </button>
                  ) : priced ? (
                    <strong className="minimum-price">
                      {money(price?.current_min_price_minor)}
                    </strong>
                  ) : (
                    <strong className="minimum-empty">
                      {price?.expired ? "时段已结束" : "暂无有效报价"}
                    </strong>
                  )}
                  <small>
                    历史低 {money(price?.historical_min_price_minor)}
                  </small>
                  <p>
                    {priced
                      ? `${sourceName(providerId(price?.quote), app.settings)} · ${dateTime(price?.observed_at || price?.quote?.fetched_at || price?.quote?.queried_at, true)} 采集`
                      : "等待有效采集"}
                  </p>
                </div>
              </article>
            );
          })}
        </div>
      </section>
      {trip.is_historical && (
        <Notice tone="info">
          正在查看历史配置 {trip.revision}
          ，数据仅供回看。启用或修改请切换当前配置。
        </Notice>
      )}
      <MonitorPanel trip={trip} validation={validation} />
      <section className="detail-workspace">
        <div className="detail-toolbar">
          <Tabs
            id={prefix}
            label="行程数据"
            value={tab}
            onChange={setTab}
            items={[
              { value: "prices", label: "报价" },
              { value: "history", label: "查询历史" },
              {
                value: "notifications",
                label: (
                  <>
                    通知
                    <span className="tab-count">
                      {detail.notifications?.length || 0}
                    </span>
                  </>
                ),
              },
            ]}
          />
          {detail.revisions.length > 1 && (
            <SelectField
              compact
              label="查看配置"
              value={String(trip.revision)}
              onChange={(v) =>
                app.navigate({
                  trip: trip.id,
                  revision:
                    Number(v) ===
                    Number(trip.current_revision || live?.revision)
                      ? null
                      : Number(v),
                  unit: null,
                })
              }
              options={detail.revisions.map((r) => ({
                value: String(r.revision),
                label: `配置 ${r.revision} · ${sourceName(r.data_source, app.settings)}${r.revision === (trip.current_revision || live?.revision) ? "（当前）" : "（历史）"}`,
              }))}
            />
          )}
        </div>
        <div
          id={`${prefix}-prices-panel`}
          role="tabpanel"
          aria-labelledby={`${prefix}-prices-tab`}
          hidden={tab !== "prices"}
        >
          <QuoteBoard
            trip={trip}
            rows={detail.prices}
            target={jump}
            active={tab === "prices"}
          />
        </div>
        <div
          id={`${prefix}-history-panel`}
          role="tabpanel"
          aria-labelledby={`${prefix}-history-tab`}
          hidden={tab !== "history"}
        >
          <HistoryRecords trip={trip} active={tab === "history"} />
        </div>
        <div
          id={`${prefix}-notifications-panel`}
          role="tabpanel"
          aria-labelledby={`${prefix}-notifications-tab`}
          hidden={tab !== "notifications"}
        >
          <NotificationRecords trip={trip} active={tab === "notifications"} />
        </div>
      </section>
    </>
  );
}
