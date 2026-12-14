import { useEffect, useMemo, useState } from "react";
import { ArrowLeftRight, Plus, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Dialog, Disclosure, Notice, SelectField } from "../common";
import { useApp } from "@/lib/context";
import { request, tripPath } from "@/lib/api";
import { lifecycle } from "@/lib/domain";
import { cabinLabels, minuteText } from "@/lib/format";
import {
  changeLeg,
  cityNames,
  commitCities,
  comparisonCount,
  FormError,
  initialDraft,
  readTripPayload,
  reverseReturn,
  windowKey,
  type CityDraft,
  type LegDraft,
} from "@/lib/trip-form";
import type { Preview, TimeWindow, Trip } from "@/lib/types";
function Cities({
  id,
  label,
  value,
  onChange,
  disabled,
  options,
}: {
  id: string;
  label: string;
  value: CityDraft;
  onChange(value: CityDraft): void;
  disabled: boolean;
  options: string[];
}) {
  return (
    <div className="city-field">
      <label htmlFor={id}>
        {label}
        <small>可选多个城市</small>
      </label>
      <div className="city-input">
        <div className="city-chips">
          {value.names.map((name) => (
            <span key={name}>
              {name}
              <button
                type="button"
                aria-label={`移除${label}${name}`}
                disabled={disabled}
                onClick={() =>
                  onChange({
                    ...value,
                    names: value.names.filter((v) => v !== name),
                  })
                }
              >
                <X size={13} />
              </button>
            </span>
          ))}
        </div>
        <Input
          id={id}
          list={`${id}-options`}
          value={value.text}
          onChange={(e) => onChange({ ...value, text: e.target.value })}
          placeholder={
            value.names.length ? "继续添加城市" : "输入城市或机场代码"
          }
          autoComplete="off"
          aria-describedby={`${id}-help`}
          onBlur={() => {
            if (value.text.trim()) onChange(commitCities(value));
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === "," || e.key === "，") {
              e.preventDefault();
              if (value.text.trim()) onChange(commitCities(value));
            }
            if (e.key === "Backspace" && !value.text && value.names.length)
              onChange({ ...value, names: value.names.slice(0, -1) });
          }}
        />
      </div>
      <datalist id={`${id}-options`}>
        {options.map((name) => (
          <option key={name} value={name} />
        ))}
      </datalist>
      <small id={`${id}-help`} className="field-help">
        回车或逗号确认 · 最多 5 个
      </small>
    </div>
  );
}
function Windows({
  leg,
  index,
  presets,
  onChange,
}: {
  leg: LegDraft;
  index: number;
  presets: TimeWindow[];
  onChange(key: keyof LegDraft, value: LegDraft[keyof LegDraft]): void;
}) {
  const id = `leg-${index}-windows`,
    label = index ? "返程" : "去程";
  return (
    <fieldset className="windows-field">
      <legend>
        出发时段 <small>按出发机场当地时间</small>
      </legend>
      <div
        className="mode-switch"
        id={id}
        tabIndex={-1}
        role="group"
        aria-label={`${label}时段设置`}
      >
        <Button
          type="button"
          variant={leg.mode === "preset" ? "secondary" : "ghost"}
          aria-pressed={leg.mode === "preset"}
          onClick={() => onChange("mode", "preset")}
        >
          常用时段
        </Button>
        <Button
          type="button"
          variant={leg.mode === "custom" ? "secondary" : "ghost"}
          aria-pressed={leg.mode === "custom"}
          onClick={() => onChange("mode", "custom")}
        >
          自定义
        </Button>
      </div>
      {leg.mode === "preset" ? (
        <div className="preset-windows">
          {presets.map((w) => (
            <label key={windowKey(w)}>
              <input
                type="checkbox"
                checked={leg.presets.includes(windowKey(w))}
                onChange={(e) =>
                  onChange(
                    "presets",
                    e.target.checked
                      ? [...leg.presets, windowKey(w)]
                      : leg.presets.filter((v) => v !== windowKey(w)),
                  )
                }
              />
              <span>
                {w.label}
                <small>
                  {minuteText(w.start)}–{minuteText(w.end)}
                </small>
              </span>
            </label>
          ))}
        </div>
      ) : (
        <div className="custom-windows">
          {leg.windows.map((w, i) => (
            <div className="custom-window" key={i}>
              <label>
                <span>名称（可选）</span>
                <Input
                  aria-label={`${label}时段 ${i + 1} 名称`}
                  value={w.label}
                  maxLength={40}
                  placeholder="早班"
                  onChange={(e) =>
                    onChange(
                      "windows",
                      leg.windows.map((v, j) =>
                        j === i ? { ...v, label: e.target.value } : v,
                      ),
                    )
                  }
                />
              </label>
              <label>
                <span>开始时间</span>
                <Input
                  id={`${id}-${i}-start`}
                  aria-label={`${label}时段 ${i + 1} 开始时间`}
                  value={w.start}
                  placeholder="06:00"
                  maxLength={5}
                  onChange={(e) =>
                    onChange(
                      "windows",
                      leg.windows.map((v, j) =>
                        j === i ? { ...v, start: e.target.value } : v,
                      ),
                    )
                  }
                />
              </label>
              <span className="time-separator">至</span>
              <label>
                <span>结束时间</span>
                <Input
                  id={`${id}-${i}-end`}
                  aria-label={`${label}时段 ${i + 1} 结束时间`}
                  value={w.end}
                  placeholder="12:00"
                  maxLength={5}
                  onChange={(e) =>
                    onChange(
                      "windows",
                      leg.windows.map((v, j) =>
                        j === i ? { ...v, end: e.target.value } : v,
                      ),
                    )
                  }
                />
              </label>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label={`删除${label}时段 ${i + 1}`}
                onClick={() =>
                  onChange(
                    "windows",
                    leg.windows.filter((_, j) => j !== i),
                  )
                }
              >
                <X size={15} />
              </Button>
            </div>
          ))}
          <Button
            type="button"
            variant="ghost"
            disabled={leg.windows.length >= 8}
            onClick={() =>
              onChange("windows", [
                ...leg.windows,
                { label: "", start: "", end: "" },
              ])
            }
          >
            <Plus size={15} />
            添加时段
          </Button>
          <p className="field-help">
            HH:MM · 结束支持 24:00 · 最多 8 段，不可重叠；跨午夜需拆为两段。
          </p>
        </div>
      )}
    </fieldset>
  );
}
export function TripEditor({
  open,
  trip,
  onClose,
  onSaved,
}: {
  open: boolean;
  trip?: Trip;
  onClose(): void;
  onSaved(trip: Trip, verify: boolean): Promise<void>;
}) {
  const app = useApp(),
    [draft, setDraft] = useState(() => initialDraft(trip, app.catalog)),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [preview, setPreview] = useState<Preview | null>(null),
    [previewError, setPreviewError] = useState(""),
    [checking, setChecking] = useState(false);
  const payload = useMemo(() => {
      try {
        return readTripPayload(draft, app.catalog, trip);
      } catch {
        return null;
      }
    }, [draft, app.catalog, trip]),
    payloadText = payload ? JSON.stringify(payload) : "";
  useEffect(() => {
    if (!open) return;
    setPreview(null);
    setPreviewError("");
    setChecking(false);
    if (!payloadText) return;
    let active = true;
    const controller = new AbortController(),
      timer = setTimeout(() => {
        setChecking(true);
        request<Preview>("/api/trips/validate", {
          method: "POST",
          body: {
            ...JSON.parse(payloadText),
            ...(trip ? { trip_id: trip.id } : {}),
          },
          signal: controller.signal,
        })
          .then((value) => {
            if (active) setPreview(value);
          })
          .catch((e) => {
            if (active) setPreviewError(e.message);
          })
          .finally(() => {
            if (active) setChecking(false);
          });
      }, 450);
    return () => {
      active = false;
      clearTimeout(timer);
      controller.abort();
    };
  }, [open, payloadText, trip?.id]);
  const change = (
      index: number,
      key: keyof LegDraft,
      value: LegDraft[keyof LegDraft],
    ) => setDraft((d) => changeLeg(d, index, key, value)),
    options = [
      ...new Set([
        ...app.catalog.cities.map((c) => c.name),
        ...draft.locations.map((l) => l.name).filter(Boolean),
      ]),
    ],
    count = comparisonCount(draft),
    routes = draft.legs
      .slice(0, draft.round ? 2 : 1)
      .reduce(
        (n, l) =>
          n + cityNames(l.origins).length * cityNames(l.destinations).length,
        0,
      );
  async function save(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    setError("");
    let value;
    try {
      value = readTripPayload(draft, app.catalog, trip);
    } catch (err) {
      setError((err as Error).message);
      if (err instanceof FormError) document.getElementById(err.field)?.focus();
      return;
    }
    const verify =
      (e.nativeEvent as SubmitEvent).submitter?.getAttribute("value") ===
      "validate";
    setBusy(true);
    try {
      const result = await request<{ trip: Trip }>(
        trip ? tripPath(trip.id) : "/api/trips",
        { method: trip ? "PUT" : "POST", body: { ...value, start: false } },
      );
      if (!result.trip?.id)
        throw new Error("服务未返回保存后的行程，请刷新确认。");
      await onSaved(result.trip, verify);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog
      open={open}
      onClose={onClose}
      busy={busy}
      wide
      title={trip ? "编辑行程" : "新建行程"}
      description="先设置监控条件，再验证航线并启用。"
    >
      <form onSubmit={(e) => void save(e)} className="trip-editor">
        <div className="dialog-body">
          <fieldset disabled={busy}>
            <div className="editor-basics">
              <label className="form-label">
                <span>行程名称</span>
                <Input
                  autoFocus
                  id="trip-title"
                  value={draft.title}
                  maxLength={160}
                  onChange={(e) =>
                    setDraft((d) => ({ ...d, title: e.target.value }))
                  }
                  placeholder="例如：春节新加坡往返"
                />
              </label>
              <div className="trip-mode" role="group" aria-label="行程类型">
                <Button
                  type="button"
                  variant={draft.round ? "secondary" : "ghost"}
                  aria-pressed={draft.round}
                  onClick={() => setDraft((d) => ({ ...d, round: true }))}
                >
                  往返
                </Button>
                <Button
                  type="button"
                  variant={!draft.round ? "secondary" : "ghost"}
                  aria-pressed={!draft.round}
                  onClick={() => setDraft((d) => ({ ...d, round: false }))}
                >
                  单程
                </Button>
              </div>
            </div>
            <div className="editor-legs">
              {draft.legs.slice(0, draft.round ? 2 : 1).map((leg, i) => (
                <section className="editor-leg" key={i}>
                  <div className="editor-leg-heading">
                    <h3>{i ? "返程" : "去程"}</h3>
                    {i === 1 && (
                      <Button
                        type="button"
                        variant="ghost"
                        onClick={() => setDraft(reverseReturn)}
                      >
                        <ArrowLeftRight size={14} />
                        按去程反向填入
                      </Button>
                    )}
                  </div>
                  <div className="editor-cities">
                    <Cities
                      id={`leg-${i}-origins`}
                      label={`${i ? "返程" : "去程"}出发城市`}
                      value={leg.origins}
                      onChange={(v) => change(i, "origins", v)}
                      disabled={busy}
                      options={options}
                    />
                    <Cities
                      id={`leg-${i}-destinations`}
                      label={`${i ? "返程" : "去程"}到达城市`}
                      value={leg.destinations}
                      onChange={(v) => change(i, "destinations", v)}
                      disabled={busy}
                      options={options}
                    />
                  </div>
                  <div className="editor-flight-options">
                    <label className="form-label">
                      <span>出发日期</span>
                      <Input
                        type="date"
                        id={`leg-${i}-date`}
                        aria-label={`${i ? "返程" : "去程"}出发日期`}
                        value={leg.date}
                        onInput={(e) =>
                          change(i, "date", e.currentTarget.value)
                        }
                        onChange={(e) => change(i, "date", e.target.value)}
                      />
                    </label>
                    <fieldset
                      className="stop-options"
                      id={`leg-${i}-stops`}
                      tabIndex={-1}
                    >
                      <legend>航程类型</legend>
                      {[0, 1].map((s) => (
                        <label key={s}>
                          <input
                            type="checkbox"
                            checked={leg.stops.includes(s)}
                            disabled={
                              !(
                                app.settings.supported_stops || [0, 1]
                              ).includes(s)
                            }
                            onChange={(e) =>
                              change(
                                i,
                                "stops",
                                e.target.checked
                                  ? [...leg.stops, s].sort()
                                  : leg.stops.filter((v) => v !== s),
                              )
                            }
                          />
                          {s === 0 ? "直飞" : "一次中转"}
                        </label>
                      ))}
                    </fieldset>
                  </div>
                  <Windows
                    leg={leg}
                    index={i}
                    presets={app.catalog.windows}
                    onChange={(k, v) => change(i, k, v)}
                  />
                </section>
              ))}
            </div>
            <div className="editor-passengers">
              <SelectField
                label="成人"
                value={String(draft.adults)}
                onChange={(v) => setDraft((d) => ({ ...d, adults: Number(v) }))}
                options={Array.from({ length: 9 }, (_, i) => ({
                  value: String(i + 1),
                  label: `${i + 1} 位成人`,
                  disabled: !(app.settings.supported_adults || [1]).includes(
                    i + 1,
                  ),
                }))}
              />
              <SelectField
                label="舱位"
                value={draft.cabin}
                onChange={(v) => setDraft((d) => ({ ...d, cabin: v }))}
                options={Object.entries(cabinLabels).map(([value, label]) => ({
                  value,
                  label,
                  disabled: !(
                    app.settings.supported_cabins || ["economy"]
                  ).includes(value),
                }))}
              />
              <p>仅展示当前询价渠道支持的乘客与舱位条件。</p>
            </div>
            <Disclosure
              title={`自定义城市与机场${draft.locations.length ? ` · ${draft.locations.length}` : ""}`}
            >
              <p className="field-help">
                目录外的城市需提供机场和时区；保存后仍需真实验证航线。
              </p>
              {draft.locations.map((location, i) => (
                <div className="location-editor" key={i}>
                  <label>
                    <span>城市名称</span>
                    <Input
                      id={`location-${i}-name`}
                      value={location.name}
                      onChange={(e) =>
                        setDraft((d) => ({
                          ...d,
                          locations: d.locations.map((l, j) =>
                            j === i ? { ...l, name: e.target.value } : l,
                          ),
                        }))
                      }
                    />
                  </label>
                  <label>
                    <span>机场代码</span>
                    <Input
                      aria-label={`自定义城市 ${i + 1} 机场代码`}
                      value={location.airports}
                      placeholder="HKG"
                      onChange={(e) =>
                        setDraft((d) => ({
                          ...d,
                          locations: d.locations.map((l, j) =>
                            j === i ? { ...l, airports: e.target.value } : l,
                          ),
                        }))
                      }
                    />
                  </label>
                  <label>
                    <span>IANA 时区</span>
                    <Input
                      id={`location-${i}-timezone`}
                      value={location.timezone}
                      placeholder="Asia/Hong_Kong"
                      onChange={(e) =>
                        setDraft((d) => ({
                          ...d,
                          locations: d.locations.map((l, j) =>
                            j === i ? { ...l, timezone: e.target.value } : l,
                          ),
                        }))
                      }
                    />
                  </label>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label={`删除自定义城市 ${i + 1}`}
                    onClick={() =>
                      setDraft((d) => ({
                        ...d,
                        locations: d.locations.filter((_, j) => j !== i),
                      }))
                    }
                  >
                    <X size={16} />
                  </Button>
                </div>
              ))}
              <Button
                type="button"
                variant="ghost"
                onClick={() =>
                  setDraft((d) => ({
                    ...d,
                    locations: [
                      ...d.locations,
                      { name: "", airports: "", timezone: "" },
                    ],
                  }))
                }
              >
                <Plus size={15} />
                添加城市
              </Button>
            </Disclosure>
          </fieldset>
          <div className="editor-estimate">
            <strong className={count > 256 ? "danger" : ""}>
              {count} 个比较单元
            </strong>
            <p>
              主用每轮约 {routes}{" "}
              次航线日期查询，时段共享查询，备用按需触发。最多 256 项。
            </p>
          </div>
          {checking && (
            <p className="muted text-sm" role="status">
              正在进行配置预检…
            </p>
          )}
          {preview &&
            lifecycle.uniqueMessages([...preview.errors, ...preview.warnings])
              .length > 0 && (
              <Notice tone={preview.errors.length ? "danger" : "info"}>
                配置预检：
                {lifecycle
                  .uniqueMessages([...preview.errors, ...preview.warnings])
                  .join("；")}
                。
              </Notice>
            )}
          {previewError && (
            <Notice>
              配置预检暂不可用：{previewError}。可仅保存后再验证。
            </Notice>
          )}
          {trip && preview?.change && (
            <p className="editor-change">
              {preview.change.new_baseline
                ? "比较条件发生变化：保存后暂停监控，使用新基线，需重新验证后启用。"
                : preview.change.changes_labels
                  ? "仅修改名称：保留历史基线与现有监控状态。"
                  : "比较条件未改变：保留历史基线。"}
            </p>
          )}
          {error && <Notice tone="danger">{error}</Notice>}
        </div>
        <footer className="dialog-footer">
          <span>保存不会自动启用监控</span>
          <div>
            <Button
              type="button"
              variant="ghost"
              disabled={busy}
              onClick={onClose}
            >
              取消
            </Button>
            <Button
              type="submit"
              variant="outline"
              value="save"
              disabled={busy}
            >
              {busy ? "保存中…" : "仅保存"}
            </Button>
            <Button
              type="submit"
              value="validate"
              disabled={
                busy ||
                (preview?.errors || []).some(
                  (e) => e.code === "INVALID_CONFIGURATION",
                )
              }
            >
              保存并验证
            </Button>
          </div>
        </footer>
      </form>
    </Dialog>
  );
}
