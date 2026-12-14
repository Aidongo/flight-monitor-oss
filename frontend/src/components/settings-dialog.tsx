import { useState } from "react";
import { Bell, ShieldCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useApp } from "@/lib/context";
import { request } from "@/lib/api";
import { dateTime, intervalText, sourceName } from "@/lib/format";
import { lifecycle } from "@/lib/domain";
import { Dialog, Disclosure, Notice, Pill } from "./common";
import { list, record } from "./quotes/metadata";
export function SettingsDialog({
  open,
  onClose,
}: {
  open: boolean;
  onClose(): void;
}) {
  const app = useApp(),
    [busy, setBusy] = useState(false),
    [result, setResult] = useState<{ status: string; message: string } | null>(
      null,
    ),
    settings = app.settings;
  async function test() {
    if (busy) return;
    setBusy(true);
    setResult(null);
    try {
      setResult(
        await request("/api/notify-test", { method: "POST", body: {} }),
      );
    } catch (e) {
      setResult({ status: "failed", message: (e as Error).message });
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog
      open={open}
      onClose={onClose}
      busy={busy}
      title="服务与通知"
      description="当前配置与最近的渠道校验状态。"
    >
      <div className="dialog-body settings-body">
        <section>
          <h3>
            <ShieldCheck size={18} />
            询价渠道
          </h3>
          <p className="muted text-sm">
            {intervalText(settings.interval_seconds)}
            查询，主用优先；对应条件无有效报价时，按需串行尝试备用。下一轮重新优先主用。
          </p>
          <div className="provider-list">
            {Object.entries(settings.channels || settings.providers || {}).map(
              ([id, value]) => {
                const health = record(value.health),
                  session = String(
                    health.session_status || value.session_status || "unknown",
                  ),
                  checked = String(
                    health.finished_at ||
                      value.finished_at ||
                      health.queried_at ||
                      value.queried_at ||
                      "",
                  );
                return (
                  <article key={id}>
                    <header>
                      <strong>{sourceName(id, settings)}</strong>
                      <Pill>
                        {id === settings.primary_provider
                          ? "主用"
                          : id === settings.backup_provider
                            ? "备用"
                            : "渠道"}
                      </Pill>
                      <span
                        className={
                          session === "verified" ? "success" : "warning"
                        }
                      >
                        {session === "verified"
                          ? "登录态已校验"
                          : session === "needs_login"
                            ? "需重新登录"
                            : "登录态待校验"}
                      </span>
                    </header>
                    <p>
                      {checked
                        ? `最近校验 ${dateTime(checked)}`
                        : "暂无校验时间"}
                    </p>
                    <Disclosure title="渠道能力与登录说明">
                      <p>
                        {String(
                          value.capability_description ||
                            "能力范围以当前渠道配置为准。",
                        )}
                      </p>
                      <p>
                        {String(
                          value.login_hint ||
                            "复用已保存登录态，不使用匿名报价替代。",
                        )}
                      </p>
                      {lifecycle
                        .uniqueMessages(list(health.errors || value.errors))
                        .map((m) => (
                          <p className="warning" key={m}>
                            {m}
                          </p>
                        ))}
                    </Disclosure>
                  </article>
                );
              },
            )}
          </div>
          {settings.query_deferred && (
            <Notice>
              {String(settings.query_error || "询价暂不可用")}。保留历史价格。
            </Notice>
          )}
        </section>
        <section className="settings-notification">
          <h3>
            <Bell size={18} />
            本机系统通知
          </h3>
          <p className="muted text-sm">
            刷新历史最低价时提醒。提交成功与系统实际显示分开记录。
          </p>
          <Button variant="outline" onClick={() => void test()} disabled={busy}>
            {busy ? "提交中…" : "发送测试通知"}
          </Button>
          {result && (
            <Notice tone={result.status === "failed" ? "danger" : "info"}>
              {result.message}
            </Notice>
          )}
        </section>
        <Disclosure title="报价口径">
          <p>
            仅采用已校验航班候选；全天最低价不计入指定时段比较。税费、行李与最终成交价以渠道预订页为准。失败、空结果和登录失效单独记录。
          </p>
        </Disclosure>
      </div>
      <footer className="dialog-footer">
        <span>配置由后台服务管理</span>
        <Button variant="outline" disabled={busy} onClick={onClose}>
          完成
        </Button>
      </footer>
    </Dialog>
  );
}
