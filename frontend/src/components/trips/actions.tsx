import { useEffect, useRef, useState } from "react";
import {
  MoreHorizontal,
  Play,
  Pause,
  ShieldCheck,
  Pencil,
  Trash2,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useApp } from "@/lib/context";
import { lifecycle } from "@/lib/domain";
import type { Trip } from "@/lib/types";

export function TripActions({
  trip,
  compact = false,
}: {
  trip: Trip;
  compact?: boolean;
}) {
  const app = useApp(),
    validation = lifecycle.routeValidation(trip),
    busy = app.pending.has(trip.id),
    validating = validation.status === "running",
    completed = trip.status === "completed",
    [menuOpen, setMenuOpen] = useState(false),
    menu = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    if (!menuOpen) return;
    const pointer = (e: PointerEvent) => {
        if (!menu.current?.contains(e.target as Node)) setMenuOpen(false);
      },
      keyboard = (e: KeyboardEvent) => {
        if (e.key === "Escape") setMenuOpen(false);
      };
    document.addEventListener("pointerdown", pointer);
    document.addEventListener("keydown", keyboard);
    return () => {
      document.removeEventListener("pointerdown", pointer);
      document.removeEventListener("keydown", keyboard);
    };
  }, [menuOpen]);
  if (trip.is_historical)
    return <span className="muted text-xs">历史配置只读</span>;
  const managementBlocked = busy || trip.running || validating;
  const primary =
    trip.status === "active"
      ? { action: "pause", label: "暂停", icon: Pause, disabled: busy }
      : validation.can_enable
        ? {
            action:
              trip.status === "paused" && trip.last_run_at ? "resume" : "start",
            label: "启用监控",
            icon: Play,
            disabled: managementBlocked || completed,
          }
        : {
            action: "route-validation",
            label: validating
              ? "验证中…"
              : validation.status === "failed" || validation.stale
                ? "重新验证"
                : "验证航线",
            icon: ShieldCheck,
            disabled: managementBlocked || completed,
          };
  const more = (
    <details
      className="action-menu"
      ref={menu}
      open={menuOpen}
      onToggle={(e) => setMenuOpen(e.currentTarget.open)}
      onClickCapture={(e) => {
        if ((e.target as Element).closest("button")) setMenuOpen(false);
      }}
    >
      <summary aria-label={`${trip.title}的更多操作`}>
        <MoreHorizontal size={18} />
        <span>更多</span>
      </summary>
      <div className="action-menu-body">
        <Button
          variant="ghost"
          disabled={
            busy ||
            trip.running ||
            validating ||
            !validation.can_enable ||
            ["stopped", "completed"].includes(trip.status) ||
            app.settings.query_deferred
          }
          onClick={() => void app.action(trip, "run")}
        >
          立即查一次
        </Button>
        <Button
          variant="ghost"
          disabled={managementBlocked || completed || trip.status === "active"}
          onClick={() => void app.action(trip, "route-validation")}
        >
          重新验证航线
        </Button>
        {compact && (
          <>
            <Button
              variant="ghost"
              disabled={managementBlocked}
              onClick={() => app.edit(trip)}
            >
              <Pencil size={15} />
              编辑行程
            </Button>
            <Button
              variant="ghost"
              className="danger"
              disabled={managementBlocked}
              onClick={() => app.remove(trip)}
            >
              <Trash2 size={15} />
              删除行程
            </Button>
          </>
        )}
        {["active", "paused"].includes(trip.status) && (
          <Button
            variant="ghost"
            className="danger"
            disabled={busy}
            onClick={() => void app.action(trip, "stop")}
          >
            停止监控
          </Button>
        )}
      </div>
    </details>
  );
  return (
    <div className="trip-actions">
      {!compact && (
        <>
          <Button
            variant={trip.status === "active" ? "outline" : "default"}
            disabled={primary.disabled}
            onClick={() => void app.action(trip, primary.action)}
          >
            <primary.icon size={15} />
            {primary.label}
          </Button>
          <Button
            variant="ghost"
            disabled={managementBlocked}
            onClick={() => app.edit(trip)}
          >
            <Pencil size={15} />
            <span>编辑</span>
          </Button>
          <Button
            variant="ghost"
            className="danger delete-action"
            disabled={managementBlocked}
            onClick={() => app.remove(trip)}
          >
            <Trash2 size={15} />
            <span>删除</span>
          </Button>
        </>
      )}
      {more}
    </div>
  );
}
