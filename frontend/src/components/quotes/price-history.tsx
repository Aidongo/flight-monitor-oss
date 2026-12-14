import { useState } from "react";
import { RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useResource } from "@/hooks/use-resource";
import { tripPath, queryString } from "@/lib/api";
import { layout } from "@/lib/domain";
import { dateTime, money } from "@/lib/format";
import { Disclosure, Loading, Notice } from "../common";
import type { SeriesData, SeriesPoint } from "@/lib/types";
const pointStatus = (point: SeriesPoint) =>
  point.price_minor !== null
    ? `${point.provider_label || "来源未提供"}${point.status === "partial" ? " · 部分覆盖" : ""}`
    : (
        {
          needs_login: "需重新登录",
          error: "询价失败",
          failed: "询价失败",
          unsupported: "能力未支持",
          expired: "时段已结束",
          completed: "时段已结束",
        } as Record<string, string>
      )[point.status] || "本次未取得有效报价";
export function PriceHistory({
  tripId,
  revision,
  unit,
  active,
}: {
  tripId: string;
  revision: number;
  unit: string;
  active: boolean;
}) {
  const resource = useResource<SeriesData>(
      active
        ? `${tripPath(tripId, "/series")}?${queryString({ revision, unit_key: unit })}`
        : null,
    ),
    [selection, setSelection] = useState<number | null>(null);
  const model = layout.series(resource.data?.points || []),
    index = Math.min(
      model.points.length - 1,
      Math.max(0, selection ?? model.points.length - 1),
    ),
    point = model.points[index];
  return (
    <div className="price-history">
      <div className="panel-heading">
        <h4>价格记录</h4>
        <Button
          variant="ghost"
          disabled={resource.loading}
          onClick={() => {
            setSelection(null);
            resource.reload();
          }}
        >
          <RefreshCw size={14} />
          刷新收录
        </Button>
      </div>
      {resource.error && <Notice tone="danger">{resource.error}</Notice>}
      {resource.loading && !resource.data ? (
        <Loading text="正在读取收录记录…" />
      ) : !point ? (
        <p className="muted text-sm">此条件尚无价格收录记录。</p>
      ) : (
        <>
          <div
            className="series-readout"
            role="status"
            aria-live="polite"
            aria-atomic="true"
          >
            <div>
              <span>收录时间 · 本机时间</span>
              <time dateTime={point.observed_at}>
                {dateTime(point.observed_at, false, true)}
              </time>
              <small>{pointStatus(point)}</small>
            </div>
            <strong className={point.price_minor == null ? "no-price" : ""}>
              {point.price_minor === null
                ? "未取得报价"
                : money(point.price_minor)}
            </strong>
          </div>
          {model.validCount > 1 ? (
            <>
              <div className="series-scale">
                <span>
                  {money(model.low)}
                  {model.low !== model.high ? ` – ${money(model.high)}` : ""}
                </span>
                <span>本条件最低价</span>
              </div>
              <svg
                className="series-chart"
                viewBox="0 0 640 144"
                preserveAspectRatio="none"
                role="img"
                aria-label="历史价格曲线，点选曲线或使用下方滑杆查看收录记录"
                onPointerMove={(e) => {
                  const box = e.currentTarget.getBoundingClientRect();
                  setSelection(
                    layout.nearest(
                      model.points,
                      ((e.clientX - box.left) / box.width) * 640,
                    ),
                  );
                }}
                onPointerDown={(e) => {
                  const box = e.currentTarget.getBoundingClientRect();
                  setSelection(
                    layout.nearest(
                      model.points,
                      ((e.clientX - box.left) / box.width) * 640,
                    ),
                  );
                }}
              >
                <title>真实收录价格；缺价留空并断线。</title>
                <path d="M20 132 H620" className="series-axis" />
                <path d={model.path} className="series-path" />
                {model.points.length <= 64 &&
                  model.points
                    .filter((p) => p.y !== null)
                    .map((p, i) => <circle key={i} cx={p.x} cy={p.y!} r="3" />)}
                <line
                  className="series-cursor"
                  x1={point.x}
                  x2={point.x}
                  y1="20"
                  y2="132"
                />
                {point.y !== null && (
                  <circle
                    className="series-selected"
                    cx={point.x}
                    cy={point.y}
                    r="5"
                  />
                )}
              </svg>
              <div className="series-scale">
                <span>{dateTime(model.points[0].observed_at, true)}</span>
                <span>{dateTime(model.points.at(-1)!.observed_at, true)}</span>
              </div>
            </>
          ) : (
            <p className="muted text-sm">
              {model.validCount
                ? "目前仅有一次有效报价，后续收录后形成价格曲线。"
                : "暂无有效报价；收录时间和失败状态保留。"}
            </p>
          )}
          <label className="series-slider">
            <span>选择记录</span>
            <input
              type="range"
              min="0"
              max={model.points.length - 1}
              value={index}
              step="1"
              disabled={model.points.length === 1}
              aria-label="选择历史收录记录，可用方向键逐条查看"
              aria-valuetext={`${dateTime(point.observed_at, false, true)}，${point.price_minor === null ? "未取得报价" : money(point.price_minor)}，${pointStatus(point)}`}
              onChange={(e) => setSelection(Number(e.target.value))}
            />
            <small>
              {index + 1} / {model.points.length}
            </small>
          </label>
          <p className="muted text-xs">
            点选曲线或拖动滑杆查看 · 键盘使用方向键
          </p>
          <Disclosure title={`收录明细 · ${model.points.length} 条`}>
            <div
              className="table-scroll"
              tabIndex={0}
              role="region"
              aria-label="可滚动的收录明细"
            >
              <table>
                <caption className="sr-only">
                  收录时间、价格和渠道／状态
                </caption>
                <thead>
                  <tr>
                    <th>收录时间</th>
                    <th>价格</th>
                    <th>渠道／状态</th>
                  </tr>
                </thead>
                <tbody>
                  {model.points.map((p, i) => (
                    <tr
                      key={`${p.observed_at}:${i}`}
                      className={i === index ? "selected" : ""}
                    >
                      <td>
                        <time dateTime={p.observed_at}>
                          {dateTime(p.observed_at, false, true)}
                        </time>
                      </td>
                      <td>
                        {p.price_minor === null
                          ? "未取得报价"
                          : money(p.price_minor)}
                      </td>
                      <td>{pointStatus(p)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Disclosure>
          <p className="muted text-xs">
            {model.points.length} 次收录 · {model.validCount} 次有效报价
            {resource.data?.has_more && " · 仅展示最近1,000条"}
            。同一监控条件的记录，航班可能变化；缺价断线，不计为0元。
          </p>
        </>
      )}
    </div>
  );
}
