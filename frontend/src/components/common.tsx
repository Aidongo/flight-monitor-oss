import { useEffect, useId, useRef, type ReactNode } from "react";
import { ChevronDown, X, Plane, AlertCircle, LoaderCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import {
  NativeSelect,
  NativeSelectOption,
} from "@/components/ui/native-select";
import { cn } from "@/lib/utils";

export function Pill({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: "neutral" | "success" | "warning" | "danger";
}) {
  return (
    <Badge variant="secondary" className={cn("status-pill", `tone-${tone}`)}>
      {children}
    </Badge>
  );
}
export function SelectField({
  label,
  value,
  onChange,
  options,
  disabled,
  compact = false,
}: {
  label: string;
  value: string;
  onChange(value: string): void;
  options: { value: string; label: string; disabled?: boolean }[];
  disabled?: boolean;
  compact?: boolean;
}) {
  return (
    <label className={cn("select-field", compact && "compact")}>
      <span>{label}</span>
      <NativeSelect
        aria-label={label}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
      >
        {options.map((o) => (
          <NativeSelectOption
            key={o.value}
            value={o.value}
            disabled={o.disabled}
          >
            {o.label}
          </NativeSelectOption>
        ))}
      </NativeSelect>
    </label>
  );
}
export function Tabs({
  value,
  onChange,
  items,
  label,
  variant = "line",
  id: providedId,
}: {
  value: string;
  onChange(value: string): void;
  items: { value: string; label: ReactNode; disabled?: boolean }[];
  label: string;
  variant?: "line" | "segment";
  id?: string;
}) {
  const ref = useRef<HTMLDivElement>(null),
    generatedId = useId(),
    id = providedId || generatedId;
  return (
    <div
      className={cn("ui-tabs", variant)}
      role="tablist"
      aria-label={label}
      ref={ref}
    >
      {items.map((item) => (
        <button
          key={item.value}
          id={`${id}-${item.value}-tab`}
          aria-controls={providedId ? `${id}-${item.value}-panel` : undefined}
          type="button"
          role="tab"
          aria-selected={value === item.value}
          disabled={item.disabled}
          tabIndex={value === item.value ? 0 : -1}
          onClick={() => onChange(item.value)}
          onKeyDown={(e) => {
            if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key))
              return;
            const available = items.filter((i) => !i.disabled),
              index = available.findIndex((i) => i.value === item.value),
              next =
                e.key === "Home"
                  ? 0
                  : e.key === "End"
                    ? available.length - 1
                    : (index +
                        (e.key === "ArrowRight" ? 1 : -1) +
                        available.length) %
                      available.length;
            e.preventDefault();
            onChange(available[next].value);
            ref.current
              ?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)")
              [next]?.focus();
          }}
        >
          {item.label}
        </button>
      ))}
    </div>
  );
}
export function Disclosure({
  title,
  children,
  className,
  open,
  onOpenChange,
}: {
  title: ReactNode;
  children: ReactNode;
  className?: string;
  open?: boolean;
  onOpenChange?(value: boolean): void;
}) {
  return (
    <details
      open={open}
      onToggle={(e) => onOpenChange?.(e.currentTarget.open)}
      className={cn("disclosure", className)}
    >
      <summary>
        {title}
        <ChevronDown size={16} aria-hidden="true" />
      </summary>
      <div className="disclosure-body">{children}</div>
    </details>
  );
}
export function Empty({
  title,
  children,
  retry,
}: {
  title: string;
  children?: ReactNode;
  retry?: () => void;
}) {
  return (
    <div className="empty-state">
      <Plane size={28} aria-hidden="true" />
      <h3>{title}</h3>
      <p>{children}</p>
      {retry && (
        <Button variant="outline" onClick={retry}>
          重试
        </Button>
      )}
    </div>
  );
}
export function Loading({ text = "正在读取…" }: { text?: string }) {
  return (
    <div className="loading-state" role="status">
      <LoaderCircle className="animate-spin" size={18} aria-hidden="true" />
      {text}
    </div>
  );
}
export function Notice({
  children,
  tone = "warning",
  onClose,
}: {
  children: ReactNode;
  tone?: "warning" | "danger" | "info";
  onClose?: () => void;
}) {
  return (
    <div
      className={cn("notice", `notice-${tone}`)}
      role={tone === "danger" ? "alert" : "status"}
    >
      <AlertCircle size={17} aria-hidden="true" />
      <div>{children}</div>
      {onClose && (
        <Button
          variant="ghost"
          size="icon"
          aria-label="关闭提示"
          onClick={onClose}
        >
          <X size={16} />
        </Button>
      )}
    </div>
  );
}

// Native dialog keeps focus, Escape and scroll behavior without weakening CSP.
export function Dialog({
  open,
  onClose,
  title,
  description,
  children,
  busy = false,
  wide = false,
}: {
  open: boolean;
  onClose(): void;
  title: string;
  description?: string;
  children: ReactNode;
  busy?: boolean;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null),
    titleId = useId(),
    descriptionId = useId();
  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    if (open && !node.open) {
      node.showModal();
      node.querySelector<HTMLInputElement>("input:not(:disabled)")?.focus();
    }
    if (!open && node.open) node.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      className={cn("app-dialog", wide && "wide")}
      aria-labelledby={titleId}
      aria-describedby={description ? descriptionId : undefined}
      onCancel={(e) => {
        if (busy) e.preventDefault();
        else onClose();
      }}
      onClose={() => {
        if (open && !busy) onClose();
      }}
    >
      <header>
        <div>
          <h2 id={titleId}>{title}</h2>
          {description && <p id={descriptionId}>{description}</p>}
        </div>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label="关闭弹窗"
          disabled={busy}
          onClick={onClose}
        >
          <X size={19} />
        </Button>
      </header>
      {children}
    </dialog>
  );
}
export function PanelHeading({
  title,
  children,
}: {
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="panel-heading">
      <h3>{title}</h3>
      {children}
    </div>
  );
}
