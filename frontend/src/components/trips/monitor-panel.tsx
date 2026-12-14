import { useState } from "react";
import { ChevronDown, ShieldCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useApp } from "@/lib/context";
import { lifecycle } from "@/lib/domain";
import {
  cabinLabels,
  dateTime,
  intervalText,
  locationName,
  sourceName,
  windowText,
} from "@/lib/format";
import { cn } from "@/lib/utils";
import { Disclosure, Notice, Pill } from "../common";
import { record, list } from "../quotes/metadata";
import type { Message, RecordValue, RouteValidation, Trip } from "@/lib/types";

const labels: Record<string, string> = {
  passed: "航线验证通过",
  running: "正在验证航线",
  failed: "航线验证未通过",
  unverified: "航线待验证",
  stale: "配置已变更，需重新验证",
};
function validationLocation(value: unknown, trip: Trip) {
  if (value && typeof value === "object")
    return locationName(
      value as { name: string; airports: string[]; timezone: string },
    );
  const text = String(value || "城市未记录"),
    location = trip.config.legs
      .flatMap((l) => [...l.origins, ...l.destinations])
      .find(
        (l) =>
          typeof l === "object" &&
          (l.name === text || l.airports.includes(text)),
      );
  return location
    ? `${locationName(location)}${locationName(location) === text ? "" : ` (${text})`}`
    : text;
}
function belongs(warning: Message | string, result: RecordValue) {
  return (
    typeof warning === "object" &&
    warning.origin === result.origin &&
    warning.destination === result.destination &&
    (warning.leg_index === undefined ||
      Number(warning.leg_index) === Number(result.leg_index)) &&
    (!warning.date || warning.date === result.date)
  );
}
export function MonitorPanel({
  trip,
  validation,
}: {
  trip: Trip;
  validation: RouteValidation;
}) {
  const app = useApp(),
    [expanded, setExpanded] = useState<boolean | null>(null),
    open = expanded ?? !(trip.status === "active" && validation.can_enable);
  const messages = lifecycle.uniqueMessages(
      validation.errors.filter(
        (e) => typeof e === "string" || (!e.origin && !e.destination),
      ),
    ),
    total =
      Number(validation.progress?.total) ||
      trip.config.legs.reduce(
        (n, leg) => n + leg.origins.length * leg.destinations.length,
        0,
      ),
    done = Math.min(total, Number(validation.progress?.completed) || 0);
  const results = validation.results.length
    ? validation.results
    : Object.values(
        validation.errors.reduce<Record<string, RecordValue>>(
          (values, value) => {
            if (
              typeof value === "string" ||
              (!value.origin && !value.destination)
            )
              return values;
            const key = JSON.stringify([
              value.leg_index,
              value.origin,
              value.destination,
              value.date,
            ]);
            values[key] ||= {
              ...value,
              status: "failed",
              query_executed: false,
              errors: [],
            };
            (values[key].errors as unknown[]).push(value);
            return values;
          },
          {},
        ),
      );
  const sharedWarnings = lifecycle.uniqueMessages(
    validation.warnings.filter((w) => !results.some((r) => belongs(w, r))),
  );
  const busy =
      trip.running ||
      validation.status === "running" ||
      app.pending.has(trip.id) ||
      trip.status === "completed",
    historical = trip.is_historical;
  return (
    <section
      className={cn("monitor-panel", validation.can_enable && "verified")}
      aria-label="监控详情"
    >
      <button
        className="monitor-toggle"
        type="button"
        aria-expanded={open}
        aria-controls="monitor-info"
        onClick={() => setExpanded(!open)}
      >
        <span>
          <Pill tone={trip.status === "active" ? "success" : "neutral"}>
            {trip.running
              ? "查询中"
              : trip.status === "active"
                ? "监控中"
                : trip.status === "paused"
                  ? trip.last_run_at
                    ? "已暂停"
                    : "待启动"
                  : trip.status === "completed"
                    ? "已完成"
                    : "已停止"}
          </Pill>
          <span className={validation.can_enable ? "success" : "muted"}>
            {validation.can_enable ? "已验证" : labels[validation.status]}
          </span>
          <span className="monitor-latest">
            最近查询{" "}
            {trip.last_run_at ? dateTime(trip.last_run_at, true) : "尚未查询"}
          </span>
        </span>
        <span className="monitor-toggle-label">
          监控详情
          <ChevronDown size={16} className={open ? "rotated" : ""} />
        </span>
      </button>
      {open && (
        <div id="monitor-info" className="monitor-info">
          <dl className="monitor-facts">
            <div>
              <dt>监控条件</dt>
              <dd>
                <strong>{trip.bucket_count || 0}</strong> 项
              </dd>
            </div>
            <div>
              <dt>查询频率</dt>
              <dd>{intervalText(app.settings.interval_seconds)}</dd>
            </div>
            <div>
              <dt>乘客与舱位</dt>
              <dd>
                {trip.config.adults} 位成人 ·{" "}
                {cabinLabels[trip.config.cabin] || trip.config.cabin}
              </dd>
            </div>
            <div>
              <dt>配置版本</dt>
              <dd>
                {trip.revision} · {historical ? "历史" : "当前"}
              </dd>
            </div>
          </dl>
          {trip.latest_run && (
            <p className="monitor-progress">
              最近一轮：处理{" "}
              {trip.latest_run.processed_count ?? trip.latest_run.job_done ?? 0}
              /{trip.latest_run.job_total || 0} 项 · 有效报价{" "}
              {trip.latest_run.quote_count || 0} · 未覆盖{" "}
              {trip.latest_run.uncovered_count || 0} · 新低{" "}
              {trip.latest_run.low_count || 0}
            </p>
          )}
          <div className="validation-heading">
            <div>
              <h3>
                <ShieldCheck size={19} />
                {labels[validation.status] || labels.unverified}
              </h3>
              <p>
                {results.length
                  ? `${results.filter((r) => r.status === "passed").length} / ${results.length} 条航线通过`
                  : `${total} 条航线待验证`}
                {validation.checked_at &&
                  ` · 验证于 ${dateTime(validation.checked_at, true)}`}
              </p>
            </div>
            <div>
              {historical ? (
                <span className="muted text-sm">历史配置只读</span>
              ) : trip.status === "active" ? (
                <span className="muted text-sm">暂停监控后可重新验证</span>
              ) : (
                <>
                  <Button
                    variant="outline"
                    disabled={busy}
                    onClick={() => void app.action(trip, "route-validation")}
                  >
                    {validation.status === "running"
                      ? "验证中…"
                      : validation.can_enable
                        ? "重新验证"
                        : "验证航线"}
                  </Button>
                  {validation.can_enable && (
                    <Button
                      disabled={busy}
                      onClick={() =>
                        void app.action(
                          trip,
                          trip.last_run_at ? "resume" : "start",
                        )
                      }
                    >
                      启用监控
                    </Button>
                  )}
                </>
              )}
            </div>
          </div>
          {validation.status === "running" && (
            <div role="status">
              <p>
                已完成 {done} / {total}{" "}
                条航线。按主用、备用顺序校验，不会自动启用监控。
              </p>
              <progress
                aria-label="航线验证进度"
                max={total || 1}
                value={done}
              />
            </div>
          )}
          {!["passed", "running"].includes(validation.status) && (
            <p className="muted text-sm">
              {historical
                ? "已有验证结果仅供查看，启用请切换当前配置。"
                : validation.status === "failed"
                  ? "部分航线没有取得符合条件的有效报价；当前结果不代表无票。"
                  : "使用已保存的登录态实际询价，通过后再启用监控。"}
            </p>
          )}
          <div className="validation-results">
            {results.map((result, i) => {
              const passed = result.status === "passed",
                uncovered = list(result.uncovered_units),
                errors = lifecycle.uniqueMessages(list(result.errors)),
                warnings = lifecycle.uniqueMessages(
                  validation.warnings.filter(
                    (w) =>
                      belongs(w, result) &&
                      !(
                        passed &&
                        uncovered.length &&
                        typeof w === "object" &&
                        w.code === "PARTIAL_TIME_COVERAGE"
                      ),
                  ),
                );
              return (
                <article
                  className="validation-result"
                  key={JSON.stringify([
                    result.leg_index,
                    result.origin,
                    result.destination,
                    result.date,
                    i,
                  ])}
                >
                  <div className="validation-route">
                    <div>
                      <strong>
                        {validationLocation(result.origin, trip)} <span>→</span>{" "}
                        {validationLocation(result.destination, trip)}
                      </strong>
                      <p>
                        {String(result.date || "日期未记录")} ·{" "}
                        {String(
                          result.provider_label ||
                            sourceName(
                              String(result.provider || ""),
                              app.settings,
                            ),
                        )}
                        {passed
                          ? ` · 已校验候选 ${Number(result.matched_quote_count) || 0} 条`
                          : ""}
                      </p>
                    </div>
                    <Pill tone={passed ? "success" : "warning"}>
                      {passed
                        ? "已通过"
                        : result.status === "running"
                          ? "验证中"
                          : result.session_status === "needs_login" ||
                              result.provider_status === "needs_login"
                            ? "需重新登录"
                            : "未通过"}
                    </Pill>
                  </div>
                  {!passed && (
                    <p className="warning text-sm">
                      {errors.join("；") ||
                        (result.query_executed === false
                          ? "未执行询价，需确认渠道能力或登录状态"
                          : "未取得可采用报价，请检查渠道登录态和查询结果")}
                    </p>
                  )}
                  {uncovered.length > 0 && passed && (
                    <Disclosure title={`未覆盖条件 · ${uncovered.length} 项`}>
                      <ul className="coverage-list">
                        {uncovered.map((value, j) => {
                          const unit = record(value),
                            win = record(unit.window);
                          return (
                            <li key={j}>
                              <strong>
                                {typeof unit.window === "string"
                                  ? unit.window
                                  : windowText({
                                      label: String(win.label || ""),
                                      start: Number(win.start ?? unit.start),
                                      end: Number(win.end ?? unit.end),
                                    })}{" "}
                                ·{" "}
                                {Number(unit.stops) === 0 ? "直飞" : "一次中转"}
                              </strong>
                              <span>
                                {String(
                                  unit.reason || "本次未取得有效候选报价",
                                )}
                              </span>
                            </li>
                          );
                        })}
                      </ul>
                    </Disclosure>
                  )}
                  {warnings.length > 0 && (
                    <Disclosure title={`报价说明 · ${warnings.length} 项`}>
                      <ul className="explanation-list">
                        {warnings.map((w) => (
                          <li key={w}>{w}</li>
                        ))}
                      </ul>
                    </Disclosure>
                  )}
                </article>
              );
            })}
          </div>
          {messages.length > 0 && <Notice>{messages.join("；")}</Notice>}
          {sharedWarnings.length > 0 && (
            <Disclosure title={`验证与报价说明 · ${sharedWarnings.length} 项`}>
              <ul className="explanation-list">
                {sharedWarnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            </Disclosure>
          )}
          <Disclosure title="监控条件与比较口径">
            <ul className="condition-list">
              {trip.config.legs.map((leg, i) => (
                <li key={i}>
                  <strong>
                    {leg.label} · {leg.date}
                  </strong>
                  <p>
                    {leg.origins.map(locationName).join(" / ")} →{" "}
                    {leg.destinations.map(locationName).join(" / ")}
                  </p>
                  <p>
                    {leg.windows.map(windowText).join("；")} ·{" "}
                    {leg.stops
                      .map((s) => (s === 0 ? "直飞" : "一次中转"))
                      .join(" / ")}
                  </p>
                </li>
              ))}
            </ul>
            <p className="muted text-sm">
              各城市组合、出发时段和中转类型分别建立历史最低基线。首次查询记录基线，后续刷新历史新低时提交本机通知。当天最低价不替代指定时段报价。
            </p>
            {trip.next_run_at && (
              <p className="muted text-sm">
                下次计划查询 {dateTime(trip.next_run_at)}
              </p>
            )}
          </Disclosure>
          {trip.last_error && <Notice>{trip.last_error}</Notice>}
        </div>
      )}
    </section>
  );
}
