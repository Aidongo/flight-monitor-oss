import { ExternalLink } from "lucide-react";
import { useApp } from "@/lib/context";
import {
  airlineName,
  dateTime,
  money,
  providerId,
  quoteBasis,
  safeBookingUrl,
  sourceName,
  textValue,
} from "@/lib/format";
import { lifecycle } from "@/lib/domain";
import { Disclosure } from "../common";
import { FlightTimeline } from "./itinerary";
import type { Job, Observation, Quote, RecordValue } from "@/lib/types";
export const record = (value: unknown): RecordValue =>
  value && typeof value === "object" && !Array.isArray(value)
    ? (value as RecordValue)
    : {};
export const list = (value: unknown): unknown[] =>
  Array.isArray(value) ? value : [];
export function QuoteMetadata({
  quote,
  job,
  withTimeline = false,
}: {
  quote?: Quote | null;
  job?: Partial<Job>;
  withTimeline?: boolean;
}) {
  const app = useApp();
  if (!quote) return <p className="muted text-sm">航班信息未提供。</p>;
  const url = safeBookingUrl(quote.booking_url, app.settings),
    fields: [string, unknown][] = [
      [
        "航班",
        [airlineName(quote.airline), quote.flight_number]
          .filter(Boolean)
          .join(" · "),
      ],
      ["价格口径", quoteBasis(quote)],
      ["渠道", sourceName(providerId(quote), app.settings)],
      ["采集时间", dateTime(quote.fetched_at || quote.queried_at)],
      [
        "税费",
        quote.tax_included === true
          ? "已包含"
          : quote.tax_included === false
            ? "未包含"
            : "未确认；以预订页为准",
      ],
      ["行李", quote.baggage || "未确认；以预订页为准"],
      ...(quote.stopover_count !== undefined
        ? [
            [
              "途中经停",
              quote.stopover_count === null ? "未确认" : quote.stopover_count,
            ] as [string, unknown],
          ]
        : []),
      ...(quote.visible_promotion_price_minor
        ? [
            [
              "优惠参考",
              `${money(quote.visible_promotion_price_minor)}，条件未核验，不参与提醒`,
            ] as [string, unknown],
          ]
        : []),
    ];
  return (
    <div className="quote-metadata">
      {withTimeline && <FlightTimeline quote={quote} job={job} />}
      <dl>
        {fields.map(([key, value]) => (
          <div key={key}>
            <dt>{key}</dt>
            <dd>{textValue(value)}</dd>
          </div>
        ))}
      </dl>
      {url && (
        <a
          href={url}
          target="_blank"
          rel="noopener noreferrer"
          className="booking-link"
        >
          在 {sourceName(providerId(quote), app.settings)} 查看
          <ExternalLink size={14} />
        </a>
      )}
    </div>
  );
}
export function CollectionInfo({
  observation,
}: {
  observation?: Observation | null;
}) {
  const app = useApp(),
    values = observation?.provider_status || [];
  const counts = (value: unknown) =>
    Object.entries(record(value))
      .filter(([, n]) => Number(n) > 0)
      .map(
        ([key, n]) =>
          `${app.settings.reason_labels?.[key] || key} ${Number(n)} 条`,
      )
      .join("；");
  return (
    <>
      {values.length ? (
        <Disclosure title="采集记录">
          {values.map((value, i) => {
            const diag = record(value.diagnostics),
              types = record(diag.itinerary_counts),
              accepted = record(diag.accepted_counts),
              filtered = counts(diag.filtered_counts),
              pending = counts(value.unverified_in_unit);
            return (
              <div className="collection-provider" key={i}>
                <strong>
                  {String(
                    value.label ||
                      value.provider_label ||
                      sourceName(
                        String(value.channel || value.provider || ""),
                        app.settings,
                      ),
                  )}{" "}
                  ·{" "}
                  {value.role === "primary"
                    ? "主用"
                    : value.role === "backup"
                      ? "备用"
                      : "渠道"}{" "}
                  · 本单元收录 {Number(value.matched_count) || 0} 个报价
                </strong>
                <p>
                  {value.query_executed === false
                    ? "未发起询价：渠道能力尚未验证"
                    : diag.candidate_count == null
                      ? "旧查询未记录详细分类"
                      : `当天候选：直飞 ${Number(types.nonstop) || 0}、经停 ${Number(types.stopover) || 0}、中转 ${Number(types.connecting) || 0}；已校验：直飞 ${Number(accepted.nonstop) || 0}、中转 ${Number(accepted.connecting) || 0}`}
                </p>
                {filtered && <p>正常过滤：{filtered}</p>}
                {pending && <p className="warning">本单元待校验：{pending}</p>}
                {lifecycle.uniqueMessages(list(value.errors)).map((m) => (
                  <p className="warning" key={m}>
                    {m}
                  </p>
                ))}
              </div>
            );
          })}
          <p className="muted text-xs">
            正常过滤不计作采集失败；未校验候选不参与价格比较。数量限于本次返回范围。
          </p>
        </Disclosure>
      ) : null}
      {observation?.error && (
        <p className="warning text-sm">{observation.error}</p>
      )}
    </>
  );
}
