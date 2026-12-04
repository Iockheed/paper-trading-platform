// Chart colours are read from the active theme's CSS custom properties so charts follow
// the theme switch (charcoal / midnight / light) without hard-coded values.
import { useEffect, useState } from "react";

export interface ChartPalette {
  surface: string;
  text: string;
  text2: string;
  grid: string;
  axis: string;
  crosshair: string;
  up: string;
  down: string;
  warn: string;
  series: [string, string, string, string];
  theme: string;
}

function read(): ChartPalette {
  const style = getComputedStyle(document.documentElement);
  const v = (name: string) => style.getPropertyValue(name).trim();
  return {
    surface: v("--surface-1"),
    text: v("--text-1"),
    text2: v("--text-2"),
    grid: v("--grid"),
    axis: v("--axis"),
    crosshair: v("--crosshair"),
    up: v("--up"),
    down: v("--down"),
    warn: v("--warn"),
    series: [v("--series-1"), v("--series-2"), v("--series-3"), v("--series-4")],
    theme: document.documentElement.dataset.theme ?? "charcoal",
  };
}

export function useChartPalette(): ChartPalette {
  const [palette, setPalette] = useState<ChartPalette>(read);
  useEffect(() => {
    const observer = new MutationObserver(() => setPalette(read()));
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => observer.disconnect();
  }, []);
  return palette;
}

/** "series-2" -> second categorical slot. Colour follows the entity, never its rank. */
export function seriesColor(palette: ChartPalette, token: string): string {
  const match = /^series-(\d)$/.exec(token);
  if (!match) return palette.series[0];
  const index = Math.min(3, Math.max(0, Number(match[1]) - 1));
  return palette.series[index];
}

export function withAlpha(hex: string, alpha: number): string {
  const clean = hex.replace("#", "");
  if (clean.length !== 6) return hex;
  const r = parseInt(clean.slice(0, 2), 16);
  const g = parseInt(clean.slice(2, 4), 16);
  const b = parseInt(clean.slice(4, 6), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

export function pricePrecision(value: number | undefined): number {
  if (value === undefined || !Number.isFinite(value)) return 2;
  const abs = Math.abs(value);
  if (abs >= 10) return 2;
  if (abs >= 1) return 4;
  return 5;
}

export const FONT_FAMILY = "'IBM Plex Sans', system-ui, 'Segoe UI', sans-serif";
