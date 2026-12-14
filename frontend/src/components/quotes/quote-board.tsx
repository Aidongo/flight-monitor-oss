import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeftRight, ArrowRight } from "lucide-react";
import { layout } from "@/lib/domain";
import { locationName, money } from "@/lib/format";
import { cn } from "@/lib/utils";
import { Disclosure, Empty, Tabs } from "../common";
import {
  FilterBar,
  defaultFilters,
  matchesFilters,
  type Filters,
} from "./filters";
import { QuoteCard, type FareState } from "./quote-card";
import type { PriceRow, Trip } from "@/lib/types";
export interface QuoteJump {
  unit: string;
  nonce: number;
}
export function QuoteBoard({
  trip,
  rows,
  target,
  active,
}: {
  trip: Trip;
  rows: PriceRow[];
  target?: QuoteJump;
  active: boolean;
}) {
  const groups = useMemo(
      () => layout.groups(trip.config.legs),
      [trip.config.legs],
    ),
    [selected, setSelected] = useState(groups[0]?.id || ""),
    [leg, setLeg] = useState(0),
    [filters, setFilters] = useState<Filters>({ ...defaultFilters }),
    [fares, setFares] = useState<Record<string, FareState>>({}),
    [highlighted, setHighlighted] = useState(""),
    handledJump = useRef(""),
    [uncoveredOpen, setUncoveredOpen] = useState<Record<number, boolean>>({});
  const route = groups.find((g) => g.id === selected) || groups[0],
    jump = target?.unit
      ? layout.quoteTarget(rows, trip.config.legs, target.unit)
      : null;
  const jumpGroup = jump?.group.id,
    jumpLeg = jump?.leg;
  useEffect(() => {
    // Process explicit navigation once; polling and tab switches preserve filters.
    if (!active || !target || !jumpGroup) return;
    const token = `${target.unit}:${target.nonce}:${jumpGroup}`;
    if (handledJump.current === token) return;
    handledJump.current = token;
    setSelected(jumpGroup);
    setLeg(jumpLeg ?? 0);
    if (
      jump &&
      (money(jump.row.current?.price_minor) === "—" ||
        ["expired", "completed"].includes(jump.row.current?.status || ""))
    )
      setUncoveredOpen((values) => ({ ...values, [jump.leg]: true }));
    setFilters({ ...defaultFilters });
    setFares((values) => ({
      ...values,
      [target.unit]: { open: true, panel: "itinerary" },
    }));
    setHighlighted(target.unit);
    const frame = requestAnimationFrame(() => {
      const element = document.getElementById(`quote-${target.unit}`),
        toggle = element?.querySelector<HTMLButtonElement>(".quote-toggle");
      toggle?.focus({ preventScroll: true });
      element?.scrollIntoView({
        behavior: matchMedia("(prefers-reduced-motion: reduce)").matches
          ? "instant"
          : "smooth",
        block: "center",
      });
    });
    return () => cancelAnimationFrame(frame);
  }, [active, target?.unit, target?.nonce, jumpGroup, jumpLeg]);
  if (!route)
    return <Empty title="尚无监控条件">编辑行程后设置城市、日期和时段。</Empty>;
  const inGroup = rows.filter((row) =>
      route.members.some((member) => layout.matches(row, member)),
    ),
    filtered = layout.sort(
      inGroup.filter((row) => matchesFilters(row.job, row.current, filters)),
      filters.sort,
    ),
    visibleMembers = route.members.filter(
      (m) => filters.direction === "all" || String(m.leg) === filters.direction,
    );
  const paired = visibleMembers.length === 2,
    mobileLeg = visibleMembers.some((m) => m.leg === leg)
      ? leg
      : visibleMembers[0]?.leg;
  const renderRows = (values: PriceRow[]) =>
    values.map((row) => (
      <QuoteCard
        key={row.job.key}
        row={row}
        trip={trip}
        state={fares[row.job.key] || { open: false, panel: "itinerary" }}
        highlighted={row.job.key === highlighted}
        onChange={(value) =>
          setFares((all) => ({ ...all, [row.job.key]: value }))
        }
      />
    ));
  return (
    <section className="quote-board" aria-label="航班报价">
      <div className="route-picker" role="group" aria-label="城市组合">
        {groups.map((group) => (
          <button
            type="button"
            key={group.id}
            aria-pressed={group.id === route.id}
            className={cn("route-option", group.id === route.id && "selected")}
            onClick={() => {
              setSelected(group.id);
              setLeg(group.members[0].leg);
              setHighlighted("");
            }}
          >
            <span>{locationName(group.origin)}</span>
            {group.members.length === 2 ? (
              <ArrowLeftRight size={15} />
            ) : (
              <ArrowRight size={15} />
            )}
            <span>{locationName(group.destination)}</span>
            <small>
              {group.members.length === 2 ? "往返" : group.members[0].label}
            </small>
          </button>
        ))}
      </div>
      <FilterBar trip={trip} filters={filters} onChange={setFilters} />
      <div className="results-caption">
        <span>
          当前城市组合 <strong>{filtered.length}</strong> / {inGroup.length}{" "}
          个比较单元
        </span>
        <span>金额以人民币记录</span>
      </div>
      {!filtered.length ? (
        <Empty title="没有匹配的报价条件">可调整时段、方向或其他筛选。</Empty>
      ) : (
        <>
          <div className="mobile-leg-tabs">
            <Tabs
              variant="segment"
              label="查看去程或返程"
              value={String(mobileLeg)}
              onChange={(value) => setLeg(Number(value))}
              items={visibleMembers.map((m) => ({
                value: String(m.leg),
                label: m.label,
              }))}
            />
          </div>
          <div className={cn("quote-columns", paired && "paired")}>
            {visibleMembers.map((member) => {
              const values = filtered.filter((row) =>
                  layout.matches(row, member),
                ),
                priced = values.filter(
                  (row) =>
                    money(row.current?.price_minor) !== "—" &&
                    !["expired", "completed"].includes(
                      row.current?.status || "",
                    ),
                ),
                uncovered = values.filter((row) => !priced.includes(row));
              return (
                <section
                  key={member.leg}
                  className={cn(
                    "quote-column",
                    member.leg !== mobileLeg && "mobile-inactive",
                  )}
                  aria-label={`${member.label}报价`}
                >
                  <header className="quote-column-header">
                    <div>
                      <span>{member.label}</span>
                      <h3>
                        {locationName(member.origin)} <ArrowRight size={16} />{" "}
                        {locationName(member.destination)}
                      </h3>
                      <p>
                        {member.date} · 当地时间 · {trip.config.adults} 位成人
                      </p>
                    </div>
                  </header>
                  {renderRows(priced)}
                  {uncovered.length > 0 && (
                    <Disclosure
                      className="uncovered-list"
                      open={uncoveredOpen[member.leg] || false}
                      onOpenChange={(value) =>
                        setUncoveredOpen((all) => ({
                          ...all,
                          [member.leg]: value,
                        }))
                      }
                      title={`未取得有效报价的条件 · ${uncovered.length} 项`}
                    >
                      {renderRows(uncovered)}
                    </Disclosure>
                  )}
                  {!values.length && (
                    <Empty title="此方向暂无匹配条件">尝试重置筛选。</Empty>
                  )}
                  <footer className="quote-column-footer">
                    {priced.length} / {values.length} 项已取得报价
                  </footer>
                </section>
              );
            })}
          </div>
        </>
      )}
    </section>
  );
}
