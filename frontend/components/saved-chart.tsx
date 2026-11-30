"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  CandlestickSeries, ColorType, createChart, createSeriesMarkers, LineSeries, PriceScaleMode,
  type IChartApi, type IPriceLine, type ISeriesApi, type SeriesMarker, type Time,
} from "lightweight-charts";
import { defaultLayout, layoutPath, localChartLayout, saveChartLayout,
  type ChartLayout, type DrawingTool, type Indicator, type Point } from "../lib/chart-layout";
import { useResource } from "../lib/use-resource";
import { ChartViewport } from "./chart-viewport";
import { State } from "./shared";
import { useTheme } from "./theme";
import Widget from "./widget";

type Bar = { time: string; close: number; open?: number; high?: number; low?: number };
type History = { candles: boolean; source: string; bars: Bar[] };
type ChartMode = "tradingview" | "saved";
const drawingColor = "#8f7ee7";

export function AnalysisChart({ symbol, tallerChart = false }: { symbol?: string | null; tallerChart?: boolean }) {
  const [mode, setMode] = useState<ChartMode>("tradingview");
  if (!symbol) return <Widget kind="chart" symbol={symbol} />;
  return <ChartForSymbol key={symbol} symbol={symbol.toUpperCase()} mode={mode} onChange={setMode} tallerChart={tallerChart} />;
}

function ChartForSymbol({ symbol, mode, onChange, tallerChart }: {
  symbol: string; mode: ChartMode; onChange: (mode: ChartMode) => void; tallerChart: boolean;
}) {
  const history = useResource<History | null>(mode === "saved" ? `/charts/history?${new URLSearchParams({ symbol })}` : null);
  const stored = useResource<ChartLayout | null>(mode === "saved" ? layoutPath(symbol) : null);
  const draft = typeof window === "undefined" ? null : localChartLayout(symbol);
  const fallback = mode === "saved" && (history.data === null || (!history.data && !!history.error));
  const embed = mode === "tradingview" || fallback;

  return <>
    <div className="analysis-mode">
      {fallback && <span role="status">{history.error ?? "Saved analysis is unavailable for this symbol."}</span>}
      {embed && <span>TradingView drawings reset when you leave.</span>}
      <div role="group" aria-label="Chart mode">
        <button type="button" className="text-button" aria-pressed={mode === "tradingview"}
          onClick={() => onChange("tradingview")}>TradingView</button>
        <button type="button" className="text-button" aria-pressed={mode === "saved"}
          onClick={() => onChange("saved")}>Saved analysis</button>
      </div>
      {mode === "saved" && history.error && <button type="button" className="text-button" onClick={history.reload}>Retry price feed</button>}
    </div>
    {embed ? <Widget kind="chart" symbol={symbol} tallerChart={tallerChart} />
      : history.pending || stored.pending ? <State>Loading saved chart…</State>
      : stored.error && !draft ? <State error>{stored.error} <button className="text-button" onClick={stored.reload}>Retry</button></State>
      : history.data && <SavedChart symbol={symbol} history={history.data} reload={history.reload}
        initial={(draft?.pending || stored.error ? draft?.layout : stored.data) ?? defaultLayout} recover={!!draft?.pending} />}
  </>;
}

function average(bars: Bar[], indicator: Indicator) {
  const period = indicator === "sma20" ? 20 : 50;
  let ema = 0;
  return bars.flatMap((bar, index) => {
    if (index < period - 1) return [];
    if (indicator === "sma20" || index === period - 1) {
      ema = bars.slice(index - period + 1, index + 1).reduce((total, row) => total + row.close, 0) / period;
    } else {
      ema += (bar.close - ema) * (2 / (period + 1));
    }
    return [{ time: bar.time, value: ema }];
  });
}

function day(time: Time): string {
  if (typeof time === "string") return time;
  if (typeof time === "number") return new Date(time * 1000).toISOString().slice(0, 10);
  return `${time.year}-${String(time.month).padStart(2, "0")}-${String(time.day).padStart(2, "0")}`;
}

function SavedChart({ symbol, history, initial, recover, reload }: {
  symbol: string; history: History; initial: ChartLayout; recover: boolean; reload: () => void;
}) {
  const { theme } = useTheme();
  const [layout, setLayout] = useState(initial);
  const [status, setStatus] = useState<"ready" | "saved" | "saving" | "retry">(recover ? "retry" : "ready");
  const [tool, setTool] = useState<DrawingTool | null>(null);
  const [first, setFirst] = useState<Point | null>(null);
  const plot = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi>(null);
  const series = useRef<ISeriesApi<"Candlestick" | "Line">>(null);
  const latest = useRef(initial);
  const recoverOnLoad = useRef(recover);
  const saveSequence = useRef(0);
  const chartClick = useRef<(point: Point) => void>(() => undefined);
  const style = history.candles ? layout.style : "line";
  const bars = history.bars;

  const commit = useCallback((next: ChartLayout) => {
    latest.current = next;
    setLayout(next);
    setStatus("saving");
    const generation = ++saveSequence.current;
    void saveChartLayout(symbol, next).then(
      () => { if (saveSequence.current === generation) setStatus("saved"); },
      () => { if (saveSequence.current === generation) setStatus("retry"); },
    );
  }, [symbol]);

  useEffect(() => {
    if (recoverOnLoad.current) {
      recoverOnLoad.current = false;
      commit(latest.current);
    }
  }, [commit]);

  useEffect(() => {
    chartClick.current = point => {
      if (!tool || latest.current.annotations.length >= 100) return;
      if (tool === "trend" && !first) {
        setFirst(point);
        return;
      }
      if (tool === "trend" && first?.day === point.day) return;
      const [start, end] = first && tool === "trend" ? [first, point].sort((a, b) => a.day.localeCompare(b.day)) : [point];
      commit({ ...latest.current, annotations: [...latest.current.annotations, { id: crypto.randomUUID(), tool, start, end }] });
      setFirst(null);
      setTool(null);
    };
  }, [commit, first, tool]);

  useEffect(() => {
    const host = plot.current;
    if (!host) return;
    const palette = getComputedStyle(host);
    const view = createChart(host, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: palette.getPropertyValue("--paper").trim() },
        textColor: palette.getPropertyValue("--muted").trim(), attributionLogo: true },
      grid: { vertLines: { color: palette.getPropertyValue("--line").trim() }, horzLines: { color: palette.getPropertyValue("--line").trim() } },
    });
    chart.current = view;
    const main = style === "candles" ? view.addSeries(CandlestickSeries, {
      upColor: "#2a9b79", downColor: "#d65366", borderVisible: false, wickUpColor: "#2a9b79", wickDownColor: "#d65366",
    }) : view.addSeries(LineSeries, { color: "#6788dc", lineWidth: 2 });
    series.current = main;
    if (main.seriesType() === "Candlestick") {
      (main as ISeriesApi<"Candlestick">).setData(bars.flatMap(bar =>
        bar.open != null && bar.high != null && bar.low != null
          ? [{ time: bar.time, open: bar.open, high: bar.high, low: bar.low, close: bar.close }] : []));
    } else {
      (main as ISeriesApi<"Line">).setData(bars.map(bar => ({ time: bar.time, value: bar.close })));
    }
    const range = latest.current.visible_range;
    if (range && range.start < bars.at(-1)!.time && range.end > bars[0].time) {
      view.timeScale().setVisibleRange({ from: range.start, to: range.end });
    } else {
      view.timeScale().fitContent();
    }
    view.subscribeClick(event => {
      if (event.time == null || !event.point) return;
      const price = main.coordinateToPrice(event.point.y);
      if (price != null && Number.isFinite(price)) chartClick.current({ day: day(event.time), price });
    });
    let timer: ReturnType<typeof setTimeout> | undefined;
    let pendingRange: ChartLayout["visible_range"] = null;
    const flushRange = (unmounting = false) => {
      if (!pendingRange) return;
      const next = { ...latest.current, visible_range: pendingRange };
      pendingRange = null;
      if (unmounting) {
        latest.current = next;
        void saveChartLayout(symbol, next).catch(() => undefined);
      } else {
        commit(next);
      }
    };
    view.timeScale().subscribeVisibleTimeRangeChange(value => {
      if (!value) return;
      const start = day(value.from);
      const end = day(value.to);
      clearTimeout(timer);
      const range = latest.current.visible_range;
      pendingRange = start < end && (range?.start !== start || range.end !== end) ? { start, end } : null;
      if (pendingRange) timer = setTimeout(flushRange, 300);
    });
    const saveBeforeLeaving = () => flushRange(true);
    window.addEventListener("pagehide", saveBeforeLeaving);
    return () => {
      window.removeEventListener("pagehide", saveBeforeLeaving);
      clearTimeout(timer);
      saveBeforeLeaving();
      view.remove();
      chart.current = null;
      series.current = null;
    };
  }, [bars, commit, style, symbol, theme]);

  useEffect(() => {
    const view = chart.current;
    const main = series.current;
    if (!view || !main) return;
    view.priceScale("right").applyOptions({ mode: layout.scale === "log" ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal });
  }, [bars, layout.scale, style, theme]);

  useEffect(() => {
    const view = chart.current;
    const main = series.current;
    if (!view || !main) return;
    const lines: IPriceLine[] = [];
    const overlays: ISeriesApi<"Line">[] = [];
    const marks: SeriesMarker<Time>[] = [];
    const existingDays = new Set(bars.map(bar => bar.time));
    for (const mark of layout.annotations) {
      if (mark.tool === "level") {
        lines.push(main.createPriceLine({ price: mark.start.price, color: drawingColor, lineWidth: 1, axisLabelVisible: true }));
      } else if (mark.tool === "trend" && mark.end && existingDays.has(mark.start.day) && existingDays.has(mark.end.day)) {
        const trend = view.addSeries(LineSeries, { color: drawingColor, lineWidth: 2, lastValueVisible: false, priceLineVisible: false });
        trend.setData([{ time: mark.start.day, value: mark.start.price }, { time: mark.end.day, value: mark.end.price }]);
        overlays.push(trend);
      } else if (mark.tool === "marker" && existingDays.has(mark.start.day)) {
        marks.push({ time: mark.start.day, price: mark.start.price, position: "atPriceMiddle", shape: "circle", color: drawingColor });
      }
    }
    const markerLayer = createSeriesMarkers(main, marks.sort((a, b) => String(a.time).localeCompare(String(b.time))));
    for (const indicator of layout.indicators) {
      const line = view.addSeries(LineSeries, { color: indicator === "sma20" ? "#d49f49" : "#56b8ce", lineWidth: 1,
        lastValueVisible: false, priceLineVisible: false });
      line.setData(average(bars, indicator));
      overlays.push(line);
    }
    return () => {
      if (chart.current !== view) return;
      markerLayer.detach();
      lines.forEach(line => main.removePriceLine(line));
      overlays.forEach(line => view.removeSeries(line));
    };
  }, [bars, layout.annotations, layout.indicators, style, theme]);

  function toggleIndicator(indicator: Indicator) {
    const current = latest.current;
    commit({ ...current, indicators: current.indicators.includes(indicator)
      ? current.indicators.filter(item => item !== indicator) : [...current.indicators, indicator] });
  }

  return <ChartViewport>
    <div className="saved-chart">
      <div className="saved-chart-tools" role="group" aria-label="Chart analysis tools">
        <select aria-label="Chart type" value={style} disabled={!history.candles}
          onChange={event => commit({ ...latest.current, style: event.target.value as ChartLayout["style"] })}>
          <option value="candles">Candles</option><option value="line">Line</option>
        </select>
        <button type="button" aria-pressed={layout.scale === "log"} onClick={() => commit({ ...latest.current, scale: latest.current.scale === "log" ? "linear" : "log" })}>Log</button>
        {(["sma20", "ema50"] as const).map(indicator => <button type="button" key={indicator}
          aria-pressed={layout.indicators.includes(indicator)} onClick={() => toggleIndicator(indicator)}>{indicator === "sma20" ? "SMA 20" : "EMA 50"}</button>)}
        {(["marker", "level", "trend"] as const).map(item => <button type="button" key={item} disabled={layout.annotations.length >= 100 && tool !== item}
          aria-pressed={tool === item} onClick={() => { setTool(tool === item ? null : item); setFirst(null); }}>
          {item === "marker" ? "Mark" : item === "level" ? "Price level" : "Trend line"}
        </button>)}
        <button type="button" disabled={!layout.annotations.length} onClick={() => commit({ ...latest.current,
          annotations: latest.current.annotations.slice(0, -1) })}>Undo drawing</button>
      </div>
      {tool && <p className="saved-chart-hint" role="status">{tool === "trend"
        ? first ? "Click a second date for the trend line." : "Click the first point of the trend line."
        : tool === "marker" ? "Click the chart to mark a point." : "Click a price on the chart."}</p>}
      <div className="saved-chart-plot" ref={plot} data-drawing={tool || undefined} />
      <footer className="saved-chart-footer">
        <span>{history.source} · Daily · {bars.at(-1)?.time}</span>
        <button type="button" className="text-button" onClick={reload}>Refresh</button>
        <span role="status">{status === "saving" ? "Saving…" : status === "retry" ? "Database save pending"
          : status === "saved" ? "Saved" : "Autosave on"}</span>
        {status === "retry" && <button type="button" className="text-button" onClick={() => commit(latest.current)}>Retry save</button>}
      </footer>
    </div>
  </ChartViewport>;
}
