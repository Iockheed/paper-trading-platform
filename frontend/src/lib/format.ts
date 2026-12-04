// Formatting helpers. All times are simulated market times in UTC unless stated otherwise.

const DASH = "—";

export function isNum(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

export function money(value: number | null | undefined, opts: { sign?: boolean; digits?: number } = {}): string {
  if (!isNum(value)) return DASH;
  const digits = opts.digits ?? 2;
  const abs = Math.abs(value).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  if (opts.sign) {
    if (value > 0) return `+$${abs}`;
    if (value < 0) return `−$${abs}`;
    return `$${abs}`;
  }
  return value < 0 ? `−$${abs}` : `$${abs}`;
}

export function pct(value: number | null | undefined, opts: { sign?: boolean; digits?: number } = {}): string {
  if (!isNum(value)) return DASH;
  const digits = opts.digits ?? 2;
  const abs = Math.abs(value).toFixed(digits);
  if (opts.sign) {
    if (value > 0) return `+${abs}%`;
    if (value < 0) return `−${abs}%`;
  }
  return value < 0 ? `−${abs}%` : `${abs}%`;
}

export function num(value: number | null | undefined, digits = 2): string {
  if (!isNum(value)) return DASH;
  return value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits }).replace("-", "−");
}

/** Price with precision adapted to magnitude (FX needs 5 decimals, crypto 2). */
export function price(value: number | null | undefined): string {
  if (!isNum(value)) return DASH;
  const abs = Math.abs(value);
  const digits = abs >= 1000 ? 2 : abs >= 10 ? 2 : abs >= 1 ? 4 : 5;
  return num(value, digits);
}

export function qty(value: number | null | undefined): string {
  if (!isNum(value)) return DASH;
  if (Number.isInteger(value)) return value.toLocaleString("en-US");
  return value.toLocaleString("en-US", { maximumFractionDigits: 8 });
}

export function ratio(value: number | null | undefined, infinite = false): string {
  if (infinite) return "∞";
  return num(value, 2);
}

export function signClass(value: number | null | undefined): string {
  if (!isNum(value) || value === 0) return "text-ink-2";
  return value > 0 ? "text-up" : "text-down";
}

const pad = (n: number) => String(n).padStart(2, "0");

/** Unix seconds -> "2024-03-14 19:00" (UTC). */
export function simTime(ts: number | null | undefined, withSeconds = false): string {
  if (!isNum(ts)) return DASH;
  const d = new Date(ts * 1000);
  const base = `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`;
  return withSeconds ? `${base}:${pad(d.getUTCSeconds())}` : base;
}

export function simDate(ts: number | null | undefined): string {
  if (!isNum(ts)) return DASH;
  const d = new Date(ts * 1000);
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
}

export function isoToTs(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  return Number.isNaN(t) ? null : Math.floor(t / 1000);
}

/** Wall-clock ISO timestamp -> local "HH:MM:SS" (used for log entries). */
export function wallClock(iso: string | null | undefined): string {
  if (!iso) return DASH;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

export function bytes(value: number | null | undefined): string {
  if (!isNum(value)) return DASH;
  if (value < 1024) return `${value} B`;
  if (value < 1024 ** 2) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / 1024 ** 2).toFixed(1)} MB`;
}

export function titleCase(text: string): string {
  return text.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export function strategyLabel(key: string, names: Record<string, string>): string {
  if (key === "manual") return "Manual";
  return names[key] ?? titleCase(key);
}

export function decimalsForStep(step: number): number {
  if (step >= 1) return 0;
  const text = step.toString();
  if (text.includes("e-")) return Number(text.split("e-")[1]);
  return text.split(".")[1]?.length ?? 0;
}
