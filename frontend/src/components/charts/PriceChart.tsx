// Candlestick chart (TradingView Lightweight Charts v5, Apache-2.0) with strategy overlays,
// an oscillator pane, a volume pane, fill markers and position price lines.
// Only bars the simulator has already processed are ever passed in (no future data).
import {
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  LineStyle,
  createChart,
  createSeriesMarkers,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  type MouseEventParams,
  type SeriesMarker,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useMemo, useRef, useState } from "react";
import { price as fmtPrice, simTime } from "../../lib/format";
import type { Candle, FillMarker, IndicatorResponse, Position } from "../../lib/types";
import { FONT_FAMILY, pricePrecision, seriesColor, useChartPalette, withAlpha } from "./palette";

interface Props {
  candles: Candle[];
  indicators?: IndicatorResponse | null;
  fills?: FillMarker[];
  positions?: Position[];
  showSignals?: boolean;
  height?: number | string;
  resetKey: string; // changes when symbol / timeframe changes -> re-fit the view
}

interface LegendRow {
  label: string;
  color: string;
  value: string;
}

const ts = (t: number) => t as UTCTimestamp;

// Price-pane and oscillator values: precision follows magnitude (FX, crypto and MACD all read well).
const PRICE_FORMAT = { type: "custom", formatter: (p: number) => fmtPrice(p), minMove: 0.00001 } as const;

export function PriceChart({ candles, indicators, fills = [], positions = [], showSignals = false, height = 460, resetKey }: Props) {
  const palette = useChartPalette();
  const container = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volumeRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  const overlayRefs = useRef<Map<string, ISeriesApi<"Line"> | ISeriesApi<"Histogram">>>(new Map());
  const markersRef = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const priceLinesRef = useRef<{ series: ISeriesApi<"Candlestick"> | ISeriesApi<"Line"> | ISeriesApi<"Histogram">; line: IPriceLine }[]>([]);
  const fittedKey = useRef<string>("");
  const [hover, setHover] = useState<{ time: number; rows: LegendRow[]; ohlc: Candle | null } | null>(null);

  const lowerPlots = useMemo(() => (indicators?.plots ?? []).filter((p) => p.pane === "lower"), [indicators]);
  const hasLower = lowerPlots.length > 0;
  // The chart is rebuilt when its pane structure or theme changes; data updates reuse it.
  const structureKey = `${palette.theme}|${indicators?.strategy ?? "none"}|${(indicators?.plots ?? []).map((p) => p.column).join(",")}`;

  useEffect(() => {
    const el = container.current;
    if (!el) return;
    const chart = createChart(el, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: palette.surface },
        textColor: palette.text2,
        fontFamily: FONT_FAMILY,
        fontSize: 11,
        attributionLogo: true,
        panes: { separatorColor: palette.grid, separatorHoverColor: palette.axis, enableResize: true },
      },
      grid: { vertLines: { color: palette.grid }, horzLines: { color: palette.grid } },
      rightPriceScale: { borderColor: palette.axis },
      timeScale: { borderColor: palette.axis, timeVisible: true, secondsVisible: false, rightOffset: 4 },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: palette.crosshair, labelBackgroundColor: palette.axis, style: LineStyle.Solid, width: 1 },
        horzLine: { color: palette.crosshair, labelBackgroundColor: palette.axis, style: LineStyle.Solid, width: 1 },
      },
      // Pin the locale so axis dates match the rest of the (English) UI regardless of the browser
      // language. Prices are formatted per series so the volume pane keeps its compact format.
      localization: { locale: "en-US" },
    });
    chartRef.current = chart;

    const candle = chart.addSeries(CandlestickSeries, {
      upColor: palette.up,
      downColor: palette.down,
      borderVisible: false,
      wickUpColor: palette.up,
      wickDownColor: palette.down,
      priceLineColor: palette.axis,
    });
    candleRef.current = candle;
    markersRef.current = createSeriesMarkers(candle, []);

    overlayRefs.current = new Map();
    for (const plot of indicators?.plots ?? []) {
      if (plot.pane !== "price") continue;
      const series = chart.addSeries(LineSeries, {
        color: seriesColor(palette, plot.color),
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerRadius: 4,
        title: "",
        priceFormat: PRICE_FORMAT,
      });
      overlayRefs.current.set(plot.column, series);
    }
    let paneIndex = 1;
    if (hasLower) {
      for (const plot of lowerPlots) {
        const options = { priceLineVisible: false, lastValueVisible: true, title: "", priceFormat: PRICE_FORMAT };
        const series =
          plot.kind === "histogram"
            ? chart.addSeries(HistogramSeries, { ...options, base: 0 }, paneIndex)
            : chart.addSeries(LineSeries, { ...options, color: seriesColor(palette, plot.color), lineWidth: 1, crosshairMarkerRadius: 3 }, paneIndex);
        overlayRefs.current.set(plot.column, series);
      }
      paneIndex += 1;
    }
    const volume = chart.addSeries(
      HistogramSeries,
      { priceFormat: { type: "volume" }, priceLineVisible: false, lastValueVisible: false, color: withAlpha(palette.text2, 0.35) },
      paneIndex,
    );
    volumeRef.current = volume;

    const panes = chart.panes();
    panes[0]?.setStretchFactor(hasLower ? 3.2 : 4.2);
    if (hasLower) panes[1]?.setStretchFactor(1.3);
    panes[panes.length - 1]?.setStretchFactor(0.7);

    const onMove = (param: MouseEventParams<Time>) => {
      if (!param.time || !param.point) {
        setHover(null);
        return;
      }
      const rows: LegendRow[] = [];
      let ohlc: Candle | null = null;
      const bar = param.seriesData.get(candle) as { open: number; high: number; low: number; close: number } | undefined;
      if (bar) ohlc = { time: Number(param.time), open: bar.open, high: bar.high, low: bar.low, close: bar.close, volume: 0 };
      const vol = param.seriesData.get(volume) as { value: number } | undefined;
      if (ohlc && vol) ohlc.volume = vol.value;
      for (const plot of indicators?.plots ?? []) {
        const series = overlayRefs.current.get(plot.column);
        const point = series ? (param.seriesData.get(series) as { value?: number } | undefined) : undefined;
        if (point?.value !== undefined) rows.push({ label: plot.label, color: seriesColor(palette, plot.color), value: fmtPrice(point.value) });
      }
      setHover({ time: Number(param.time), rows, ohlc });
    };
    chart.subscribeCrosshairMove(onMove);
    fittedKey.current = "";

    return () => {
      chart.unsubscribeCrosshairMove(onMove);
      chart.remove();
      chartRef.current = null;
      candleRef.current = null;
      volumeRef.current = null;
      markersRef.current = null;
      priceLinesRef.current = [];
      overlayRefs.current = new Map();
    };
  }, [structureKey]);

  // Data updates.
  useEffect(() => {
    const chart = chartRef.current;
    const candle = candleRef.current;
    const volume = volumeRef.current;
    if (!chart || !candle || !volume) return;
    const last = candles[candles.length - 1];
    const precision = pricePrecision(last?.close);
    candle.applyOptions({ priceFormat: { ...PRICE_FORMAT, minMove: 10 ** -precision } });
    candle.setData(candles.map((c) => ({ time: ts(c.time), open: c.open, high: c.high, low: c.low, close: c.close })));
    volume.setData(
      candles.map((c) => ({ time: ts(c.time), value: c.volume, color: withAlpha(c.close >= c.open ? palette.up : palette.down, 0.35) })),
    );

    for (const plot of indicators?.plots ?? []) {
      const series = overlayRefs.current.get(plot.column);
      if (!series) continue;
      if (plot.kind === "histogram") {
        (series as ISeriesApi<"Histogram">).setData(
          plot.data.map((p) => ({ time: ts(p.time), value: p.value, color: withAlpha(p.value >= 0 ? palette.up : palette.down, 0.55) })),
        );
      } else {
        (series as ISeriesApi<"Line">).setData(plot.data.map((p) => ({ time: ts(p.time), value: p.value })));
      }
    }

    // Reference levels (e.g. RSI 30/70) on the first oscillator series.
    const firstLower = (indicators?.plots ?? []).find((p) => p.pane === "lower");
    const levelSeries = firstLower ? overlayRefs.current.get(firstLower.column) : undefined;
    for (const { series, line } of priceLinesRef.current) series.removePriceLine(line);
    priceLinesRef.current = [];
    if (levelSeries) {
      for (const level of indicators?.levels ?? []) {
        const line = levelSeries.createPriceLine({ price: level.value, color: palette.axis, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false, title: level.label });
        priceLinesRef.current.push({ series: levelSeries, line });
      }
    }
    // Open positions on this symbol: average entry (dotted) and bracket levels (dashed thresholds).
    const addLine = (value: number, color: string, style: LineStyle, title: string) =>
      priceLinesRef.current.push({ series: candle, line: candle.createPriceLine({ price: value, color, lineWidth: 1, lineStyle: style, axisLabelVisible: true, title }) });
    for (const pos of positions) {
      addLine(pos.avg_price, palette.text2, LineStyle.Dotted, `Avg ${pos.strategy_name}`);
      if (pos.stop_loss) addLine(pos.stop_loss, palette.down, LineStyle.Dashed, "SL");
      if (pos.take_profit) addLine(pos.take_profit, palette.up, LineStyle.Dashed, "TP");
    }

    const markers: SeriesMarker<Time>[] = fills.map((f) => ({
      time: ts(f.time),
      position: f.side === "buy" ? "belowBar" : "aboveBar",
      shape: f.side === "buy" ? "arrowUp" : "arrowDown",
      color: f.side === "buy" ? palette.up : palette.down,
      text: f.side === "buy" ? "B" : "S",
      size: 1,
    }));
    if (showSignals) {
      for (const s of indicators?.signals ?? []) {
        markers.push({ time: ts(s.time), position: s.action === "buy" ? "belowBar" : "aboveBar", shape: "circle", color: palette.text2, size: 0.6 });
      }
    }
    markers.sort((a, b) => Number(a.time) - Number(b.time));
    markersRef.current?.setMarkers(markers);

    if (fittedKey.current !== resetKey && candles.length > 0) {
      fittedKey.current = resetKey;
      const n = candles.length;
      chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - 160), to: n + 4 });
    }
  }, [candles, indicators, fills, positions, showSignals, palette, resetKey, structureKey]);

  const last = candles[candles.length - 1];
  const prev = candles[candles.length - 2];
  const shown = hover?.ohlc ?? (last ? { ...last } : null);
  const changeBase = hover?.ohlc ? undefined : prev?.close;
  const change = shown && changeBase ? ((shown.close - changeBase) / changeBase) * 100 : shown ? ((shown.close - shown.open) / shown.open) * 100 : null;
  const legendRows: LegendRow[] =
    hover?.rows ??
    (indicators?.plots ?? []).flatMap((p) => {
      const v = p.data[p.data.length - 1];
      return v ? [{ label: p.label, color: seriesColor(palette, p.color), value: fmtPrice(v.value) }] : [];
    });

  return (
    <div className="relative" style={{ height }}>
      <div ref={container} className="absolute inset-0" />
      {shown && (
        <div className="pointer-events-none absolute left-2 top-1.5 z-[2] flex max-w-[calc(100%-90px)] flex-wrap items-center gap-x-3 gap-y-0.5 bg-surface/80 px-1 text-2xs text-ink-2">
          <span className="num text-ink-3">{simTime(hover?.time ?? shown.time)}</span>
          <span className="num">O <span className="text-ink">{fmtPrice(shown.open)}</span></span>
          <span className="num">H <span className="text-ink">{fmtPrice(shown.high)}</span></span>
          <span className="num">L <span className="text-ink">{fmtPrice(shown.low)}</span></span>
          <span className="num">C <span className="text-ink">{fmtPrice(shown.close)}</span></span>
          {change !== null && (
            <span className={`num ${change >= 0 ? "text-up" : "text-down"}`}>
              {change >= 0 ? "+" : "−"}
              {Math.abs(change).toFixed(2)}%
            </span>
          )}
          {legendRows.map((row) => (
            <span key={row.label} className="num inline-flex items-center gap-1">
              <span aria-hidden className="inline-block h-px w-3" style={{ background: row.color }} />
              {row.label} <span className="text-ink">{row.value}</span>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
