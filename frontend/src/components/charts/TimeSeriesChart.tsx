// Line / area chart for account-level series (equity, benchmark, drawdown).
// One y-axis per chart (never dual-axis); a legend with live values doubles as the hover
// readout; every chart has a table view.
import {
  AreaSeries,
  ColorType,
  CrosshairMode,
  LineSeries,
  LineStyle,
  createChart,
  createSeriesMarkers,
  type IChartApi,
  type ISeriesApi,
  type MouseEventParams,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useMemo, useRef, useState } from "react";
import { money, num, pct, simTime } from "../../lib/format";
import { Table, Td, Th } from "../ui";
import { FONT_FAMILY, useChartPalette, withAlpha, type ChartPalette } from "./palette";

export interface SeriesSpec {
  key: string;
  label: string;
  color: (p: ChartPalette) => string;
  data: { time: number; value: number }[];
  kind?: "line" | "area";
}

interface Props {
  series: SeriesSpec[];
  format: "money" | "pct" | "number";
  height?: number;
  invert?: boolean; // drawdown: 0 at the top, deeper losses further down
  reference?: { value: number; label: string } | null;
  marker?: { time: number; label: string } | null;
  view?: "chart" | "table";
}

const fmt = (format: Props["format"], v: number) => (format === "money" ? money(v) : format === "pct" ? pct(v) : num(v));

export function TimeSeriesChart({ series, format, height = 260, invert, reference, marker, view = "chart" }: Props) {
  const palette = useChartPalette();
  const container = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRefs = useRef<Map<string, ISeriesApi<"Line"> | ISeriesApi<"Area">>>(new Map());
  const [hover, setHover] = useState<{ time: number; values: Record<string, number> } | null>(null);
  const structureKey = `${palette.theme}|${series.map((s) => `${s.key}:${s.kind ?? "line"}`).join(",")}|${invert ? 1 : 0}|${view}`;

  useEffect(() => {
    if (view !== "chart") return;
    const el = container.current;
    if (!el) return;
    const chart = createChart(el, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: palette.surface }, textColor: palette.text2, fontFamily: FONT_FAMILY, fontSize: 11, attributionLogo: true },
      grid: { vertLines: { visible: false }, horzLines: { color: palette.grid } },
      rightPriceScale: { borderColor: palette.axis, invertScale: Boolean(invert) },
      // The default 0.5 px minimum bar spacing would stop fitContent() from showing long curves
      // (thousands of points in a few hundred pixels); the whole period must always be visible.
      timeScale: { borderColor: palette.axis, timeVisible: true, secondsVisible: false, minBarSpacing: 0.01 },
      crosshair: {
        mode: CrosshairMode.Magnet,
        vertLine: { color: palette.crosshair, labelBackgroundColor: palette.axis, style: LineStyle.Solid, width: 1 },
        horzLine: { color: palette.crosshair, labelBackgroundColor: palette.axis, style: LineStyle.Solid, width: 1 },
      },
      localization: { locale: "en-US", priceFormatter: (v: number) => fmt(format, v) },
      handleScale: { axisPressedMouseMove: { time: true, price: false } },
    });
    chartRef.current = chart;
    seriesRefs.current = new Map();
    for (const spec of series) {
      const color = spec.color(palette);
      const common = { priceLineVisible: false, lastValueVisible: true, crosshairMarkerRadius: 3, title: "" };
      // Areas use one flat tint (top = bottom) rather than a gradient.
      const fill = withAlpha(color, 0.1);
      const s =
        spec.kind === "area"
          ? chart.addSeries(AreaSeries, { ...common, lineColor: color, lineWidth: 1, topColor: fill, bottomColor: fill })
          : chart.addSeries(LineSeries, { ...common, color, lineWidth: 1 });
      seriesRefs.current.set(spec.key, s);
    }
    const onMove = (param: MouseEventParams<Time>) => {
      if (!param.time || !param.point) {
        setHover(null);
        return;
      }
      const values: Record<string, number> = {};
      for (const [key, s] of seriesRefs.current) {
        const point = param.seriesData.get(s) as { value?: number } | undefined;
        if (point?.value !== undefined) values[key] = point.value;
      }
      setHover({ time: Number(param.time), values });
    };
    chart.subscribeCrosshairMove(onMove);
    return () => {
      chart.unsubscribeCrosshairMove(onMove);
      chart.remove();
      chartRef.current = null;
      seriesRefs.current = new Map();
    };
  }, [structureKey, format]);

  useEffect(() => {
    if (view !== "chart") return;
    const chart = chartRef.current;
    if (!chart) return;
    let first: ISeriesApi<"Line"> | ISeriesApi<"Area"> | undefined;
    for (const spec of series) {
      const s = seriesRefs.current.get(spec.key);
      if (!s) continue;
      first ??= s;
      s.setData(spec.data.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
    }
    if (first && reference) {
      const line = first.createPriceLine({ price: reference.value, color: palette.axis, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false, title: reference.label });
      return () => first?.removePriceLine(line);
    }
    return undefined;
  }, [series, reference, palette, view, structureKey]);

  useEffect(() => {
    if (view !== "chart") return;
    const first = series[0] ? seriesRefs.current.get(series[0].key) : undefined;
    if (!first) return;
    const plugin = createSeriesMarkers(first, marker ? [{ time: marker.time as UTCTimestamp, position: "aboveBar", shape: "arrowDown", color: palette.text2, text: marker.label, size: 1 }] : []);
    return () => plugin.detach();
  }, [marker, palette, view, structureKey, series]);

  useEffect(() => {
    chartRef.current?.timeScale().fitContent();
  }, [structureKey, series.map((s) => s.data.length).join(",")]);

  const latest = useMemo(() => {
    const values: Record<string, number> = {};
    let time: number | null = null;
    for (const s of series) {
      const last = s.data[s.data.length - 1];
      if (last) {
        values[s.key] = last.value;
        time = Math.max(time ?? last.time, last.time);
      }
    }
    return { values, time };
  }, [series]);
  const shown = hover?.values ?? latest.values;
  const shownTime = hover?.time ?? latest.time;

  if (view === "table") return <SeriesTable series={series} format={format} />;

  return (
    <div>
      <div className="mb-1 flex flex-wrap items-center gap-x-4 gap-y-0.5 text-2xs text-ink-2" aria-live="off">
        {series.map((s) => (
          <span key={s.key} className="inline-flex items-center gap-1.5">
            <span aria-hidden className="inline-block h-px w-3" style={{ background: s.color(palette) }} />
            {s.label}
            <span className="num text-ink">{shown[s.key] !== undefined ? fmt(format, shown[s.key]) : "—"}</span>
          </span>
        ))}
        <span className="num ml-auto text-ink-3">{shownTime !== null ? simTime(shownTime) : ""}</span>
      </div>
      <div className="relative" style={{ height }}>
        <div ref={container} className="absolute inset-0" />
      </div>
    </div>
  );
}

function SeriesTable({ series, format }: { series: SeriesSpec[]; format: Props["format"] }) {
  // Table twin of the chart: up to 250 evenly spaced rows, newest first.
  const rows = useMemo(() => {
    const base = series[0]?.data ?? [];
    const step = Math.max(1, Math.ceil(base.length / 250));
    const lookup = series.map((s) => new Map(s.data.map((p) => [p.time, p.value])));
    const out: { time: number; values: (number | undefined)[] }[] = [];
    for (let i = base.length - 1; i >= 0; i -= step) {
      const t = base[i].time;
      out.push({ time: t, values: lookup.map((m) => m.get(t)) });
    }
    return out;
  }, [series]);
  return (
    <div className="max-h-[320px] overflow-auto">
      <Table>
        <thead>
          <tr>
            <Th>Time (UTC)</Th>
            {series.map((s) => (
              <Th key={s.key} align="right">
                {s.label}
              </Th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.time}>
              <Td className="num text-ink-2">{simTime(r.time)}</Td>
              {r.values.map((v, i) => (
                <Td key={i} align="right">
                  {v === undefined ? "—" : fmt(format, v)}
                </Td>
              ))}
            </tr>
          ))}
        </tbody>
      </Table>
    </div>
  );
}
