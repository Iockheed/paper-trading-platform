// Diverging horizontal bars for signed values (e.g. net P&L per strategy).
// Zero-centred, sign shown as text (+/−) as well as colour; every bar is labelled.
import { cx } from "../ui";

export interface PnlBarItem {
  key: string;
  label: string;
  value: number;
  detail?: string;
}

export function PnlBars({ items, format }: { items: PnlBarItem[]; format: (v: number) => string }) {
  const max = Math.max(1e-9, ...items.map((i) => Math.abs(i.value)));
  return (
    <ul className="space-y-1" aria-label="Values by category">
      {items.map((item) => {
        const width = (Math.abs(item.value) / max) * 50;
        const positive = item.value >= 0;
        return (
          <li key={item.key} className="grid grid-cols-[minmax(0,8.5rem)_minmax(0,1fr)_6rem] items-center gap-3 text-xs" title={item.detail}>
            <span className="truncate text-ink-2">{item.label}</span>
            <span className="relative h-3">
              <span aria-hidden className="absolute inset-y-0 left-1/2 w-px bg-line-strong" />
              {item.value !== 0 && (
                <span
                  aria-hidden
                  className={cx("absolute inset-y-[3px]", positive ? "bg-up" : "bg-down")}
                  style={positive ? { left: "calc(50% + 1px)", width: `${width}%` } : { right: "calc(50% + 1px)", width: `${width}%` }}
                />
              )}
            </span>
            <span className={cx("num text-right", item.value > 0 ? "text-up" : item.value < 0 ? "text-down" : "text-ink-2")}>{format(item.value)}</span>
          </li>
        );
      })}
    </ul>
  );
}
