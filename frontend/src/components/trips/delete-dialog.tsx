import { useState } from "react";
import { Button } from "@/components/ui/button";
import { useApp } from "@/lib/context";
import { request, tripPath } from "@/lib/api";
import { Dialog, Notice } from "../common";
import type { Trip } from "@/lib/types";
export function DeleteDialog({
  trip,
  onClose,
}: {
  trip: Trip;
  onClose(): void;
}) {
  const app = useApp(),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  async function remove() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await request(tripPath(trip.id), { method: "DELETE", body: {} });
      if (app.navigation.trip === trip.id)
        app.navigate({ trip: null, revision: null, unit: null });
      app.refresh();
      app.notify("行程已删除，可在行程总览的已删除行程中恢复。");
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog open onClose={onClose} busy={busy} title="删除行程">
      <div className="dialog-body">
        <h3>{trip.title}</h3>
        <p className="muted">
          删除后停止后续监控，并从列表移除。历史报价和通知保留，可在“已删除行程”中恢复；恢复后需要手动启用。
        </p>
        {error && <Notice tone="danger">{error}</Notice>}
      </div>
      <footer className="dialog-footer">
        <span>可恢复删除</span>
        <div>
          <Button variant="outline" disabled={busy} onClick={onClose}>
            取消
          </Button>
          <Button
            variant="destructive"
            disabled={busy}
            onClick={() => void remove()}
          >
            {busy ? "删除中…" : "删除行程"}
          </Button>
        </div>
      </footer>
    </Dialog>
  );
}
