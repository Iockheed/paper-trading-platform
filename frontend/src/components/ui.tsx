// Small UI kit: flat panels, hairline borders, dense tables, one accent colour.
import {
  useEffect,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
} from "react";
import { createPortal } from "react-dom";
import { errorMessages } from "../lib/api";

export function cx(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

export type Tone = "neutral" | "up" | "down" | "warn" | "muted";

const TONE_TEXT: Record<Tone, string> = {
  neutral: "text-ink",
  up: "text-up",
  down: "text-down",
  warn: "text-warn",
  muted: "text-ink-3",
};

// ------------------------------------------------------------------------------ glyphs
export function Spinner({ className }: { className?: string }) {
  return <span aria-hidden className={cx("inline-block size-3 shrink-0 animate-spin rounded-full border border-current border-t-transparent", className)} />;
}

export function CloseIcon() {
  return (
    <svg aria-hidden viewBox="0 0 12 12" className="size-3" fill="none" stroke="currentColor" strokeWidth="1.4">
      <path d="M2.5 2.5l7 7M9.5 2.5l-7 7" />
    </svg>
  );
}

export function Chevron({ open }: { open: boolean }) {
  return (
    <svg aria-hidden viewBox="0 0 12 12" className={cx("size-3 shrink-0 text-ink-3 transition-transform", open && "rotate-90")} fill="none" stroke="currentColor" strokeWidth="1.4">
      <path d="M4.5 2.5L8 6l-3.5 3.5" />
    </svg>
  );
}

// ------------------------------------------------------------------------------ layout
export function Panel({ title, tools, children, className, bodyClass }: {
  title?: ReactNode;
  tools?: ReactNode;
  children: ReactNode;
  className?: string;
  bodyClass?: string;
}) {
  return (
    <section className={cx("flex min-w-0 flex-col border border-line bg-surface forced-border", className)}>
      {(title || tools) && (
        <header className="flex min-h-8 shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-b border-line px-3 py-1">
          {title && <h2 className="min-w-0 truncate text-xs font-medium text-ink">{title}</h2>}
          {tools && <div className="ml-auto flex flex-wrap items-center gap-1.5">{tools}</div>}
        </header>
      )}
      <div className={cx("min-h-0 flex-1", bodyClass ?? "p-3")}>{children}</div>
    </section>
  );
}

export interface MetricItem {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  title?: string;
}

/** A horizontal strip of figures separated by hairlines. */
export function Metrics({ items, className }: { items: MetricItem[]; className?: string }) {
  return (
    <div className={cx("flex overflow-x-auto border border-line bg-surface forced-border", className)}>
      {items.map((item, i) => (
        <div key={item.label} title={item.title} className={cx("min-w-max shrink-0 px-3 py-2", i > 0 && "border-l border-line")}>
          <div className="text-2xs text-ink-3">{item.label}</div>
          <div className="num text-ui font-medium text-ink">{item.value}</div>
          {item.sub && <div className="num text-2xs text-ink-2">{item.sub}</div>}
        </div>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------------------ buttons
type Variant = "primary" | "secondary" | "ghost" | "danger" | "danger-solid" | "buy" | "sell";

const VARIANTS: Record<Variant, string> = {
  primary: "border-transparent bg-accent text-white hover:bg-accent-hover",
  secondary: "border-line bg-surface-2 text-ink hover:border-line-strong",
  ghost: "border-transparent bg-transparent text-ink-2 hover:bg-surface-2 hover:text-ink",
  danger: "border-line bg-surface-2 text-down hover:border-down",
  "danger-solid": "border-transparent bg-down text-white hover:opacity-90",
  buy: "border-transparent bg-up text-white hover:opacity-90",
  sell: "border-transparent bg-down text-white hover:opacity-90",
};

export function Button({ variant = "secondary", size = "md", loading, children, className, disabled, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant;
  size?: "sm" | "md";
  loading?: boolean;
}) {
  return (
    <button
      type="button"
      disabled={disabled || loading}
      className={cx(
        "inline-flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-sm border font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-45",
        size === "sm" ? "h-6 px-2 text-xs" : "h-7 px-3 text-ui",
        VARIANTS[variant],
        className,
      )}
      {...rest}
    >
      {loading && <Spinner />}
      {children}
    </button>
  );
}

/** Small on/off chip for picking items from a set (instruments, days, log levels). */
export function Chip({ on, onClick, children, title, dim }: { on: boolean; onClick: () => void; children: ReactNode; title?: string; dim?: boolean }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      title={title}
      onClick={onClick}
      className={cx(
        "h-6 rounded-sm border px-2 text-xs transition-colors",
        on ? "border-accent bg-surface-3 text-ink" : "border-line text-ink-3 hover:text-ink",
        dim && "opacity-60",
      )}
    >
      {children}
    </button>
  );
}

// ------------------------------------------------------------------------------ text helpers
export function Tinted({ tone = "neutral", children, className, title }: { tone?: Tone; children: ReactNode; className?: string; title?: string }) {
  return (
    <span title={title} className={cx(TONE_TEXT[tone], className)}>
      {children}
    </span>
  );
}

export function Side({ side }: { side: string }) {
  return <span className={cx("font-medium", side === "buy" ? "text-up" : "text-down")}>{side === "buy" ? "Buy" : "Sell"}</span>;
}

export function Dot({ tone }: { tone: Tone }) {
  const color: Record<Tone, string> = { neutral: "bg-ink-2", up: "bg-up", down: "bg-down", warn: "bg-warn", muted: "bg-ink-3" };
  return <span aria-hidden className={cx("inline-block size-1.5 shrink-0 rounded-full", color[tone])} />;
}

/** A signed value: colour plus an explicit +/− sign, so meaning never depends on colour alone. */
export function Signed({ value, children, className }: { value: number | null | undefined; children: ReactNode; className?: string }) {
  const tone = typeof value === "number" && value !== 0 ? (value > 0 ? "text-up" : "text-down") : "text-ink-2";
  return <span className={cx("num", tone, className)}>{children}</span>;
}

// ------------------------------------------------------------------------------ feedback
export function ErrorBox({ error, title = "Something went wrong" }: { error: unknown; title?: string }) {
  if (!error) return null;
  const messages = errorMessages(error);
  return (
    <div role="alert" className="border-l-2 border-down bg-surface-2 px-2.5 py-1.5 text-xs">
      <div className="font-medium text-down">{title}</div>
      {messages.map((m, i) => (
        <div key={i} className="text-ink-2">
          {m}
        </div>
      ))}
    </div>
  );
}

export function Notice({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  const border: Record<Tone, string> = { neutral: "border-line-strong", up: "border-up", down: "border-down", warn: "border-warn", muted: "border-line" };
  return <div className={cx("border-l-2 bg-surface-2 px-2.5 py-1.5 text-xs text-ink-2", border[tone])}>{children}</div>;
}

export function Empty({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-4 py-6 text-center text-xs text-ink-3">
      <div>{children}</div>
      {action}
    </div>
  );
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 px-3 py-4 text-xs text-ink-3" role="status">
      <Spinner /> {label}
    </div>
  );
}

// ------------------------------------------------------------------------------ forms
export function Field({ label, hint, children, htmlFor, className }: { label: ReactNode; hint?: ReactNode; children: ReactNode; htmlFor?: string; className?: string }) {
  return (
    <div className={cx("flex min-w-0 flex-col gap-1", className)}>
      <label htmlFor={htmlFor} className="text-2xs text-ink-2">
        {label}
      </label>
      {children}
      {hint && <p className="text-2xs text-ink-3">{hint}</p>}
    </div>
  );
}

const inputBase =
  "h-7 w-full min-w-0 rounded-sm border border-line bg-bg px-2 text-ui text-ink placeholder:text-ink-3 transition-colors hover:border-line-strong focus:border-accent focus:outline-none disabled:opacity-50";

// Utilities that set the same CSS property conflict, and the winner is decided by stylesheet
// order rather than by class order. Drop base classes the caller overrides (e.g. w-full vs w-40).
const OVERRIDABLE: [RegExp, string][] = [
  [/^w-/, "width"],
  [/^h-/, "height"],
  [/^text-(2xs|xs|ui|sm|base|lg|\[\d)/, "font-size"],
];
const groupOf = (token: string) => OVERRIDABLE.find(([re]) => re.test(token))?.[1];

function fieldClass(base: string, className?: string): string {
  if (!className) return base;
  const overridden = new Set(className.split(/\s+/).map(groupOf).filter(Boolean));
  return cx(base.split(" ").filter((token) => !overridden.has(groupOf(token))).join(" "), className);
}

export function Input({ className, ...rest }: InputHTMLAttributes<HTMLInputElement>) {
  return <input className={fieldClass(cx(inputBase, rest.type === "number" && "num"), className)} {...rest} />;
}

export function Select({ className, children, ...rest }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select className={fieldClass(cx(inputBase, "pr-6"), className)} {...rest}>
      {children}
    </select>
  );
}

export function Checkbox({ checked, onChange, label, disabled, description }: { checked: boolean; onChange: (value: boolean) => void; label: ReactNode; disabled?: boolean; description?: ReactNode }) {
  return (
    <label className={cx("inline-flex min-w-0 select-none items-start gap-2 text-ui text-ink", disabled ? "opacity-50" : "cursor-pointer")}>
      <input type="checkbox" className="mt-[3px] size-3.5 shrink-0" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <span className="min-w-0">
        {label}
        {description && <span className="block text-2xs text-ink-3">{description}</span>}
      </span>
    </label>
  );
}

export function Segmented<T extends string>({ value, options, onChange, ariaLabel }: {
  value: T;
  options: { value: T; label: ReactNode; title?: string }[];
  onChange: (value: T) => void;
  ariaLabel?: string;
}) {
  return (
    <div role="radiogroup" aria-label={ariaLabel} className="inline-flex items-center gap-px">
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          role="radio"
          aria-checked={value === option.value}
          title={option.title}
          onClick={() => onChange(option.value)}
          className={cx(
            "h-6 rounded-sm px-2 text-xs font-medium transition-colors",
            value === option.value ? "bg-surface-3 text-ink" : "text-ink-3 hover:bg-surface-2 hover:text-ink",
          )}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

export function Tabs<T extends string>({ value, tabs, onChange }: { value: T; tabs: { value: T; label: ReactNode }[]; onChange: (value: T) => void }) {
  return (
    <div role="tablist" className="-my-1 flex h-8 items-stretch gap-3 overflow-x-auto">
      {tabs.map((tab) => (
        <button
          key={tab.value}
          role="tab"
          type="button"
          aria-selected={value === tab.value}
          onClick={() => onChange(tab.value)}
          className={cx(
            "shrink-0 whitespace-nowrap border-b-2 text-xs font-medium transition-colors",
            value === tab.value ? "border-accent text-ink" : "border-transparent text-ink-3 hover:text-ink",
          )}
        >
          {tab.label}
        </button>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------------------ tables
export function Table({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cx("overflow-x-auto", className)}>
      <table className="w-full border-collapse text-xs">{children}</table>
    </div>
  );
}

export function Th({ children, align = "left", className }: { children?: ReactNode; align?: "left" | "right" | "center"; className?: string }) {
  return (
    <th
      scope="col"
      className={cx(
        "sticky top-0 z-[1] whitespace-nowrap border-b border-line bg-surface px-3 py-1.5 text-2xs font-normal text-ink-3",
        align === "right" ? "text-right" : align === "center" ? "text-center" : "text-left",
        className,
      )}
    >
      {children}
    </th>
  );
}

export function Td({ children, align = "left", className, title, colSpan }: { children?: ReactNode; align?: "left" | "right" | "center"; className?: string; title?: string; colSpan?: number }) {
  return (
    <td
      title={title}
      colSpan={colSpan}
      className={cx(
        "border-b border-line px-3 py-1.5 align-middle",
        align === "right" ? "num whitespace-nowrap text-right" : align === "center" ? "text-center" : "text-left",
        className,
      )}
    >
      {children}
    </td>
  );
}

export function Pager({ offset, limit, total, onChange, children }: { offset: number; limit: number; total: number; onChange: (offset: number) => void; children?: ReactNode }) {
  const from = total === 0 ? 0 : offset + 1;
  const to = Math.min(total, offset + limit);
  return (
    <div className="flex items-center gap-3 px-3 py-1.5 text-2xs text-ink-3">
      <span className="num">
        {from.toLocaleString("en-US")}–{to.toLocaleString("en-US")} of {total.toLocaleString("en-US")}
      </span>
      {children}
      <div className="ml-auto flex gap-1">
        <Button size="sm" variant="ghost" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>
          Prev
        </Button>
        <Button size="sm" variant="ghost" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>
          Next
        </Button>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------ overlays
function OverlayHeader({ title, onClose }: { title: ReactNode; onClose: () => void }) {
  return (
    <header className="flex h-9 shrink-0 items-center justify-between border-b border-line px-3">
      <h2 className="truncate text-ui font-medium text-ink">{title}</h2>
      <button type="button" onClick={onClose} className="grid size-6 place-items-center rounded-sm text-ink-3 hover:bg-surface-2 hover:text-ink" aria-label="Close">
        <CloseIcon />
      </button>
    </header>
  );
}

/** Closes on Escape. The latest onClose is kept in a ref so re-renders don't re-run the effect. */
function useEscape(open: boolean, onClose: () => void) {
  const latest = useRef(onClose);
  latest.current = onClose;
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && latest.current();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);
}

export function Modal({ open, onClose, title, children, footer, wide }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  useEscape(open, onClose);
  useEffect(() => {
    if (!open) return;
    const previous = document.activeElement as HTMLElement | null;
    if (!ref.current?.contains(document.activeElement)) ref.current?.focus();
    return () => previous?.focus?.();
  }, [open]);
  if (!open) return null;
  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div
        ref={ref}
        role="dialog"
        aria-modal="true"
        tabIndex={-1}
        className={cx("flex max-h-[90vh] w-full flex-col border border-line-strong bg-surface focus:outline-none", wide ? "max-w-4xl" : "max-w-md")}
      >
        <OverlayHeader title={title} onClose={onClose} />
        <div className="min-h-0 overflow-auto p-3">{children}</div>
        {footer && <footer className="flex justify-end gap-1.5 border-t border-line px-3 py-2">{footer}</footer>}
      </div>
    </div>,
    document.body,
  );
}

export function Drawer({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode }) {
  useEscape(open, onClose);
  if (!open) return null;
  return createPortal(
    <div className="fixed inset-0 z-50 flex justify-end bg-black/50" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <aside role="dialog" aria-modal="true" className="flex h-full w-full max-w-lg flex-col border-l border-line-strong bg-surface">
        <OverlayHeader title={title} onClose={onClose} />
        <div className="min-h-0 flex-1 overflow-auto p-3">{children}</div>
      </aside>
    </div>,
    document.body,
  );
}

/** Confirmation dialog; optionally requires typing a word (e.g. RESET) to proceed. */
export function ConfirmDialog({ open, onClose, onConfirm, title, children, confirmLabel = "Confirm", requireText, danger, loading, error }: {
  open: boolean;
  onClose: () => void;
  onConfirm: () => void;
  title: string;
  children: ReactNode;
  confirmLabel?: string;
  requireText?: string;
  danger?: boolean;
  loading?: boolean;
  error?: unknown;
}) {
  const [typed, setTyped] = useState("");
  useEffect(() => {
    if (open) setTyped("");
  }, [open]);
  const ready = !requireText || typed === requireText;
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={title}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant={danger ? "danger-solid" : "primary"} disabled={!ready} loading={loading} onClick={onConfirm}>
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="space-y-3 text-ui text-ink-2">
        {children}
        {requireText && (
          <Field label={<>Type <span className="font-mono text-ink">{requireText}</span> to confirm</>}>
            <Input value={typed} onChange={(e) => setTyped(e.target.value)} autoFocus aria-label={`Type ${requireText} to confirm`} />
          </Field>
        )}
        <ErrorBox error={error} />
      </div>
    </Modal>
  );
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <Button
      size="sm"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setCopied(true);
          window.setTimeout(() => setCopied(false), 1500);
        } catch {
          setCopied(false);
        }
      }}
    >
      {copied ? "Copied" : label}
    </Button>
  );
}

export function KeyValue({ items }: { items: [ReactNode, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[minmax(0,auto)_minmax(0,1fr)] text-xs">
      {items.map(([k, v], i) => (
        <div key={i} className="contents">
          <dt className="border-b border-line py-1 pr-4 text-ink-2">{k}</dt>
          <dd className="num min-w-0 break-words border-b border-line py-1 text-right text-ink">{v}</dd>
        </div>
      ))}
    </dl>
  );
}
