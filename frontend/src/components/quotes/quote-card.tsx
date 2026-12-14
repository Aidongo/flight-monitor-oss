import { ChevronDown, ChevronRight } from "lucide-react";
import { useApp } from "@/lib/context";
import {
  airlineName,
  cabinLabels,
  dateTime,
  flightTime,
  money,
  providerId,
  sourceName,
  windowText,
} from "@/lib/format";
import { cn } from "@/lib/utils";
import { Disclosure, Pill, Tabs } from "../common";
import { DayOffset, FlightTimeline, JourneySummary } from "./itinerary";
import { CollectionInfo, QuoteMetadata } from "./metadata";
import { PriceHistory } from "./price-history";
import type { PriceRow, Quote, Trip } from "@/lib/types";

export interface FareState {
  open: boolean;
  panel: string;
}
export function missingStatus(status?: string) {
  return (
    (
      {
        needs_login: "需重新登录",
        error: "询价失败",
        failed: "询价失败",
        unsupported: "暂未支持",
        expired: "时段已结束",
        completed: "时段已结束",
        partial: "报价覆盖不足",
        no_flights: "未取得有效报价",
      } as Record<string, string>
    )[status || ""] || "尚未取得报价"
  );
}
export function QuoteCard({
  row,
  trip,
  state,
  onChange,
  highlighted = false,
}: {
  row: PriceRow;
  trip: Trip;
  state: FareState;
  onChange(value: FareState): void;
  highlighted?: boolean;
}) {
  const app = useApp(),
    { current, historical, job } = row,
    quote = current?.quote;
  const expired = ["expired", "completed"].includes(current?.status || ""),
    priced = !expired && money(current?.price_minor) !== "—" && Boolean(quote);
  const candidates = row.candidates || current?.flights || [],
    panel =
      state.panel === "candidates" && !candidates.length
        ? "itinerary"
        : state.panel;
  const prefix = `fare-${job.key}`,
    tabs = [
      { value: "itinerary", label: priced ? "航程" : "查询状态" },
      { value: "history", label: "价格记录" },
      ...(candidates.length
        ? [{ value: "candidates", label: `其他报价 ${candidates.length}` }]
        : []),
      { value: "info", label: "预订说明" },
    ];
  const difference =
    priced && historical
      ? Number(current?.price_minor) - historical.price_minor
      : null;
  return (
    <article
      id={`quote-${job.key}`}
      className={cn(
        "quote-card",
        state.open && "expanded",
        highlighted && "highlighted",
        !priced && "unpriced",
      )}
      aria-label={`${job.leg_label} ${windowText(job.window)} ${job.stops === 0 ? "直飞" : "一次中转"}`}
    >
      <button
        className="quote-toggle"
        type="button"
        aria-expanded={state.open}
        aria-controls={`${prefix}-body`}
        onClick={() => onChange({ ...state, open: !state.open })}
      >
        <span className="quote-main">
          {priced && quote ? (
            <>
              <JourneySummary quote={quote} job={job} />
              <span className="quote-airline">
                {airlineName(quote.airline)}
                <span>{quote.flight_number || "航班号待确认"}</span>
              </span>
            </>
          ) : (
            <span className="missing-heading">
              <strong>{windowText(job.window)}</strong>
              <Pill tone={expired ? "neutral" : "warning"}>
                {missingStatus(current?.status)}
              </Pill>
            </span>
          )}
          <span className="quote-subline">
            {priced
              ? windowText(job.window)
              : job.stops === 0
                ? "直飞"
                : "一次中转"}
            <span>
              {quote
                ? sourceName(providerId(quote), app.settings)
                : "等待有效报价"}
            </span>
            <time dateTime={current?.observed_at}>
              采集 {dateTime(current?.observed_at, true)}
            </time>
          </span>
        </span>
        <span className="quote-price">
          {priced ? (
            <>
              <strong>{money(current?.price_minor)}</strong>
              <span>历史低 {money(historical?.price_minor)}</span>
              {difference !== null && (
                <small className={difference <= 0 ? "success" : "muted"}>
                  {difference <= 0
                    ? "已到历史最低"
                    : `高于历史低价 ${money(difference)}`}
                </small>
              )}
            </>
          ) : (
            <>
              <strong className="no-price">
                {expired ? "已结束" : "暂无报价"}
              </strong>
              <span>
                {historical
                  ? `历史低 ${money(historical.price_minor)}`
                  : "尚无历史低价"}
              </span>
            </>
          )}
        </span>
        {state.open ? (
          <ChevronDown className="quote-chevron" size={18} />
        ) : (
          <ChevronRight className="quote-chevron" size={18} />
        )}
      </button>
      {state.open && (
        <div className="fare-body" id={`${prefix}-body`}>
          <Tabs
            id={prefix}
            label="航班详情"
            value={panel}
            onChange={(value) => onChange({ open: true, panel: value })}
            items={tabs}
          />
          <div
            id={`${prefix}-itinerary-panel`}
            role="tabpanel"
            aria-labelledby={`${prefix}-itinerary-tab`}
            hidden={panel !== "itinerary"}
          >
            {priced && quote ? (
              <div className="fare-layout">
                <FlightTimeline quote={quote} job={job} />
                <aside className="fare-aside">
                  <h4>预订前确认</h4>
                  <dl>
                    <div>
                      <dt>乘客与舱位</dt>
                      <dd>
                        {job.adults} 位成人 ·{" "}
                        {cabinLabels[job.cabin] || job.cabin}
                      </dd>
                    </div>
                    <div>
                      <dt>税费</dt>
                      <dd>
                        {quote.tax_included === true
                          ? "已包含"
                          : quote.tax_included === false
                            ? "未包含"
                            : "未确认"}
                      </dd>
                    </div>
                    <div>
                      <dt>行李</dt>
                      <dd>
                        {typeof quote.baggage === "string"
                          ? quote.baggage
                          : "未确认"}
                      </dd>
                    </div>
                  </dl>
                  <p>税费、行李与最终成交价以渠道预订页为准。</p>
                </aside>
              </div>
            ) : (
              <div className="missing-detail">
                <h4>{missingStatus(current?.status)}</h4>
                <p>
                  {current?.error ||
                    (expired
                      ? "此出发时间段已经结束，保留历史记录。"
                      : "本次没有取得符合城市、时段及中转条件的可校验报价。")}
                </p>
                <CollectionInfo
                  observation={
                    current ? { ...current, error: undefined } : current
                  }
                />
              </div>
            )}
          </div>
          <div
            id={`${prefix}-history-panel`}
            role="tabpanel"
            aria-labelledby={`${prefix}-history-tab`}
            hidden={panel !== "history"}
          >
            <PriceHistory
              tripId={trip.id}
              revision={trip.revision}
              unit={job.key}
              active={panel === "history"}
            />
            {historical && (
              <Disclosure
                title={`历史最低 ${money(historical.price_minor)} · 首次收录 ${dateTime(historical.first_seen_at, true)}`}
              >
                <QuoteMetadata
                  quote={historical.quote}
                  job={job}
                  withTimeline
                />
              </Disclosure>
            )}
          </div>
          {candidates.length > 0 && (
            <div
              id={`${prefix}-candidates-panel`}
              role="tabpanel"
              aria-labelledby={`${prefix}-candidates-tab`}
              hidden={panel !== "candidates"}
            >
              <div className="panel-heading">
                <h4>本次已校验候选</h4>
                <span>{candidates.length} 条</span>
              </div>
              <div className="candidate-list">
                {candidates.map((candidate: Quote, i) => (
                  <div
                    className="candidate"
                    key={`${candidate.flight_number}:${candidate.departure_time}:${i}`}
                  >
                    <div className="candidate-summary">
                      <div>
                        <strong>
                          {flightTime(candidate.departure_time)} <span>→</span>{" "}
                          {flightTime(candidate.arrival_time)}
                          <DayOffset
                            date={candidate.arrival_date}
                            base={candidate.departure_date || job.date}
                          />
                        </strong>
                        {priced &&
                          quote &&
                          candidate.price_minor === current?.price_minor &&
                          providerId(candidate) === providerId(quote) &&
                          [
                            "flight_number",
                            "departure_time",
                            "arrival_time",
                            "origin_airport",
                            "destination_airport",
                          ].every((key) => candidate[key] === quote[key]) && (
                            <Pill tone="success">当前展示</Pill>
                          )}
                        <p>
                          {airlineName(candidate.airline)} ·{" "}
                          {candidate.flight_number} ·{" "}
                          {sourceName(providerId(candidate), app.settings)} ·{" "}
                          {candidate.stops === 0
                            ? "直飞"
                            : candidate.stops === 1
                              ? "一次中转"
                              : "中转情况待确认"}
                        </p>
                      </div>
                      <strong className="candidate-price">
                        {money(candidate.price_minor)}
                      </strong>
                    </div>
                    <Disclosure title="查看航程与预订信息">
                      <QuoteMetadata quote={candidate} job={job} withTimeline />
                    </Disclosure>
                  </div>
                ))}
              </div>
              <p className="muted text-xs">
                限于本次已校验返回范围，未校验候选不参与比较。
              </p>
            </div>
          )}
          <div
            id={`${prefix}-info-panel`}
            role="tabpanel"
            aria-labelledby={`${prefix}-info-tab`}
            hidden={panel !== "info"}
          >
            <h4>票价与预订信息</h4>
            <QuoteMetadata quote={quote} job={job} />
            <CollectionInfo observation={current} />
          </div>
        </div>
      )}
    </article>
  );
}
