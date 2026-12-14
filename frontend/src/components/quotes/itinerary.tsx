import { ArrowRight } from "lucide-react";
import { itinerary } from "@/lib/domain";
import { airlineName, airportName, flightTime } from "@/lib/format";
import type { Job, Quote, Timestamp } from "@/lib/types";
export function DayOffset({ date, base }: { date?: string; base?: string }) {
  const days = base
    ? itinerary.dayOffset(date ? `${date}T00:00:00Z` : null, base)
    : 0;
  return days ? (
    <sup title={date}>
      {days > 0 ? "+" : ""}
      {days}
    </sup>
  ) : null;
}
export function JourneySummary({
  quote,
  job = {},
}: {
  quote: Quote;
  job?: Partial<Job>;
}) {
  const model = itinerary.fromQuote(quote, job),
    connection = model.connections[0],
    total =
      model.totalMinutes ??
      (Number(quote.duration_minutes) > 0
        ? Number(quote.duration_minutes)
        : null),
    direct = quote.stops === 0,
    via =
      connection?.airport ||
      (typeof quote.transfer_info === "string" ? quote.transfer_info : "");
  let position = 0;
  return (
    <span className="journey">
      <span className="journey-time departure">
        {flightTime(quote.departure_time)}
      </span>
      <span className="journey-code departure">
        {quote.origin_airport || "—"}
      </span>
      <span className="journey-duration">
        总耗时 <strong>{itinerary.formatMinutes(total)}</strong>
      </span>
      <span className="journey-track" aria-hidden="true">
        <svg viewBox="0 0 100 12" preserveAspectRatio="none">
          {model.status === "complete" ? (
            model.parts.map((part, i) => {
              const start = position;
              position += (part.minutes / Number(model.totalMinutes)) * 100;
              return (
                <line
                  key={i}
                  x1={start}
                  x2={position}
                  y1="6"
                  y2="6"
                  className={part.type === "wait" ? "waiting" : "flying"}
                />
              );
            })
          ) : (
            <line x1="0" x2="100" y1="6" y2="6" className="unknown" />
          )}
        </svg>
      </span>
      <span className={direct ? "journey-stop direct" : "journey-stop"}>
        {direct ? "直飞" : via ? `${airportName(via)} 中转` : "中转机场待确认"}
      </span>
      {!direct && (
        <span className="journey-wait">
          {connection?.minutes != null
            ? `等待 ${itinerary.formatMinutes(connection.minutes)}`
            : "中转时长待确认"}
          {connection?.overnight && <b>过夜</b>}
        </span>
      )}
      <span className="journey-time arrival">
        {flightTime(quote.arrival_time)}
        <DayOffset
          date={quote.arrival_date}
          base={quote.departure_date || job.date}
        />
      </span>
      <span className="journey-code arrival">
        {quote.destination_airport || "—"}
      </span>
    </span>
  );
}
function Point({
  time,
  airport,
  base,
  arrival = false,
}: {
  time: Timestamp | null;
  airport: string;
  base: string;
  arrival?: boolean;
}) {
  return (
    <div className={arrival ? "flight-point arrival" : "flight-point"}>
      <strong>
        {time?.time || "待确认"}
        <DayOffset date={time?.date} base={base} />
      </strong>
      <span>
        {airportName(airport)}
        <small>{airportName(airport) === airport ? "" : airport}</small>
      </span>
      <small className="point-date">
        {time
          ? `${time.date.slice(5).replace("-", "/")} · ${time.timezone}`
          : "当地日期与时间待确认"}
      </small>
    </div>
  );
}
export function FlightTimeline({
  quote,
  job = {},
}: {
  quote: Quote;
  job?: Partial<Job>;
}) {
  const model = itinerary.fromQuote(quote, job),
    base = quote.departure_date || job.date || "";
  if (model.status === "invalid" || !model.legs.length)
    return (
      <p className="warning text-sm">
        分段航程信息待校验；不推算中转等待时长。
      </p>
    );
  return (
    <section className="flight-timeline" aria-label="航程明细">
      <div className="timeline-heading">
        <h4>航程明细</h4>
        <span>各机场当地时间</span>
      </div>
      <div className="timeline-totals">
        <span>
          总耗时 <strong>{itinerary.formatMinutes(model.totalMinutes)}</strong>
        </span>
        {quote.stops ? (
          <>
            <span>乘机 {itinerary.formatMinutes(model.flightMinutes)}</span>
            <span>中转等待 {itinerary.formatMinutes(model.waitMinutes)}</span>
          </>
        ) : null}
      </div>
      <ol className="timeline-list" aria-label="航程时间轴">
        {model.legs.flatMap((leg, i) => {
          const connection = model.connections[i];
          return [
            <li className="timeline-flight" key={`leg-${i}`}>
              <svg
                className="timeline-dot"
                viewBox="0 0 12 12"
                aria-hidden="true"
              >
                <circle cx="6" cy="6" r="3.5" />
              </svg>
              <div>
                <div className="flight-label">
                  <span>第 {i + 1} 程</span>
                  <strong>{leg.flight || "航班号待确认"}</strong>
                  <span>{airlineName(leg.airline)}</span>
                </div>
                <div className="flight-schedule">
                  <Point
                    time={leg.departure}
                    airport={leg.origin}
                    base={base}
                  />
                  <div className="flight-duration">
                    <span>
                      乘机{" "}
                      <strong>{itinerary.formatMinutes(leg.minutes)}</strong>
                    </span>
                    <span className="flight-line" aria-hidden="true">
                      <ArrowRight size={18} />
                    </span>
                  </div>
                  <Point
                    time={leg.arrival}
                    airport={leg.destination}
                    base={base}
                    arrival
                  />
                </div>
              </div>
            </li>,
            ...(connection
              ? [
                  <li className="timeline-connection" key={`wait-${i}`}>
                    <svg
                      className="timeline-dot"
                      viewBox="0 0 12 12"
                      aria-hidden="true"
                    >
                      <circle cx="6" cy="6" r="3.5" />
                    </svg>
                    <div className="connection-content">
                      <strong>
                        {airportName(connection.airport)} ·{" "}
                        {connection.minutes == null
                          ? "中转时长待确认"
                          : `中转等待 ${itinerary.formatMinutes(connection.minutes)}`}
                      </strong>
                      {connection.overnight && (
                        <b className="overnight-label">过夜</b>
                      )}
                      <p>
                        {connection.arrival && connection.departure
                          ? `${connection.arrival.date.slice(5).replace("-", "/")} ${connection.arrival.time} → ${connection.departure.date.slice(5).replace("-", "/")} ${connection.departure.time}`
                          : "缺少上一程到达或下一程起飞时间"}
                      </p>
                    </div>
                  </li>,
                ]
              : []),
          ];
        })}
      </ol>
    </section>
  );
}
