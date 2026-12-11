"use client";

import { ColorType, createChart, LineSeries, LineStyle, type IChartApi, type ISeriesApi, type UTCTimestamp } from "lightweight-charts";
import { useEffect, useMemo, useRef, useState } from "react";
import { dateLabel, timeLabel } from "../lib/api";
import { useResource } from "../lib/use-resource";
import { ChartViewport } from "./chart-viewport";
import { State } from "./shared";
import { useTheme } from "./theme";

type Chance = { id: string; label: string; price: number | null };
type PredictionMarket = { id: string; question: string; label: string | null; outcomes: Chance[] };
export type PredictionEvent = { id: string; title: string; url: string | null; end: string | null; volume: number | null; markets: PredictionMarket[] };
type Price = { t: number; p: number };
type PriceSeries = Record<string, Price[]>;
const spans = { "1h": "1H", "1d": "1D", "1w": "1W", "1m": "1M", all: "All" } as const;
const palettes = {
  dark: ["#8592ff", "#22dbab", "#ff984a", "#dd7dff", "#39bfff", "#f6cc45", "#ff6890", "#a4de57"],
  light: ["#4355d8", "#008060", "#b74e08", "#9a36be", "#0075b1", "#916700", "#cb3463", "#4a790e"],
};
const pct = new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 1 });
const secondsPerHour = 3600;

function alignMonthlyPoints(points: Price[]) {
  const hourly = new Map<number, Price>();
  for (const point of points) {
    const t = Math.floor(point.t / secondsPerHour) * secondsPerHour;
    hourly.set(t, { t, p: point.p });
  }
  return [...hourly.values()];
}

function midpoint(bid: unknown, ask: unknown) {
  if (typeof bid !== "string" || typeof ask !== "string" || !bid || !ask) return null;
  const lowest = Number(ask);
  const highest = Number(bid);
  return highest >= 0 && lowest <= 1 && highest <= lowest ? (highest + lowest) / 2 : null;
}

function useMarketStream(assets: string) {
  const [connected, setConnected] = useState(false);
  const [prices, setPrices] = useState<PriceSeries>({});
  useEffect(() => {
    if (!assets) return;
    const ids = new Set(assets.split(","));
    let socket: WebSocket;
    let ping: number;
    let reconnect: number;
    let stopped = false;
    let delay = 1500;
    function connect() {
      socket = new WebSocket("wss://ws-subscriptions-clob.polymarket.com/ws/market");
      socket.onopen = () => {
        socket.send(JSON.stringify({ assets_ids: [...ids], type: "market", custom_feature_enabled: true }));
        ping = window.setInterval(() => {
          if (socket.readyState === WebSocket.OPEN) socket.send("PING");
        }, 10_000);
      };
      socket.onmessage = ({ data }) => {
        if (stopped || typeof data !== "string") return;
        if (data === "PONG") return;
        let parsed;
        try { parsed = JSON.parse(data); } catch { return; }
        const changes = new Map<string, Price>();
        for (const message of Array.isArray(parsed) ? parsed : [parsed]) {
          if (!message || typeof message !== "object") continue;
          const t = Math.floor(Number(message.timestamp) / 1000);
          if (!Number.isFinite(t) || t <= 0) continue;
          const entries = message.event_type === "price_change" && Array.isArray(message.price_changes)
            ? message.price_changes : message.event_type === "best_bid_ask" ? [message] : [];
          for (const change of entries) {
            if (!change || !ids.has(change.asset_id)) continue;
            const p = midpoint(change.best_bid, change.best_ask);
            if (p != null) changes.set(change.asset_id, { t, p });
          }
          if (message.event_type === "book" && ids.has(message.asset_id)) {
            const bestBid = Math.max(...(message.bids ?? []).map((row: { price: string }) => Number(row.price)));
            const bestAsk = Math.min(...(message.asks ?? []).map((row: { price: string }) => Number(row.price)));
            const p = midpoint(String(bestBid), String(bestAsk));
            if (p != null) changes.set(message.asset_id, { t, p });
          }
        }
        if (!changes.size) return;
        delay = 1500;
        setConnected(true);
        setPrices(previous => {
          const next = { ...previous };
          for (const [id, point] of changes) {
            const prior = previous[id] ?? [];
            const last = prior.at(-1);
            if (last && (last.t > point.t || (last.t === point.t && last.p === point.p))) continue;
            next[id] = [...(last?.t === point.t ? prior.slice(0, -1) : prior.slice(-239)), point];
          }
          return next;
        });
      };
      socket.onerror = () => socket.close();
      socket.onclose = () => {
        window.clearInterval(ping);
        if (stopped) return;
        setConnected(false);
        reconnect = window.setTimeout(connect, delay);
        delay = Math.min(delay * 2, 20_000);
      };
    }
    connect();
    return () => {
      stopped = true;
      window.clearInterval(ping);
      window.clearTimeout(reconnect);
      socket.close();
    };
  }, [assets]);
  return { connected, prices };
}

export function PolymarketPrices({ markets, zone, marketId, onPick }: {
  markets: PredictionMarket[]; zone: string; marketId?: string; onPick: (id: string) => void;
}) {
  const [interval, setInterval] = useState<keyof typeof spans>("1w");
  const { theme } = useTheme();
  const container = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const series = useRef(new Map<string, ISeriesApi<"Line">>());
  const fitted = useRef<string | null>(null);
  const grouped = markets.length > 1;
  const hues = palettes[theme];
  const options = useMemo(() => markets.flatMap(market => {
    const outcomes = grouped ? market.outcomes.filter(outcome => outcome.label.toLowerCase() === "yes").slice(0, 1) : market.outcomes;
    return outcomes.map(outcome => ({ ...outcome, marketId: market.id, label: grouped ? market.label || market.question : outcome.label }));
  }).slice(0, 15).map((outcome, index) => ({ ...outcome, hue: hues[index % hues.length] })), [grouped, hues, markets]);
  const ids = options.map(option => option.id).join(",");
  const params = new URLSearchParams({ interval });
  if (ids) for (const id of ids.split(",")) params.append("assets", id);
  const history = useResource<{ series: PriceSeries; partial?: boolean }>(ids ? `/polymarket/chart?${params}` : null, 45_000);
  const live = useMarketStream(ids);
  const { points, last } = useMemo(() => {
    const points: PriceSeries = {};
    const last: Record<string, Price | undefined> = {};
    for (const option of options) {
      const archived = history.data?.series[option.id] ?? [];
      const latest = archived.at(-1)?.t ?? 0;
      const current = live.prices[option.id]?.filter(point => point.t > latest) ?? [];
      points[option.id] = [...archived, ...current];
      last[option.id] = points[option.id].at(-1);
    }
    return { points, last };
  }, [history.data, live.prices, options]);
  const hasTrend = Object.values(points).some(values => values.length > 1);

  useEffect(() => {
    if (!container.current) return;
    const css = getComputedStyle(container.current);
    const muted = css.getPropertyValue("--muted").trim();
    const line = css.getPropertyValue("--line").trim();
    const graph = createChart(container.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: muted, attributionLogo: false },
      grid: { vertLines: { visible: false }, horzLines: { color: line, style: LineStyle.Dotted } },
      rightPriceScale: { borderVisible: false, scaleMargins: { top: .12, bottom: .12 } },
      timeScale: { borderColor: line, timeVisible: true, secondsVisible: false },
      localization: { timeFormatter: (t: number) => `${dateLabel(new Date(t * 1000).toISOString(), zone)} · ${timeLabel(new Date(t * 1000).toISOString(), zone)}` },
    });
    chart.current = graph;
    for (const option of options) {
      series.current.set(option.id, graph.addSeries(LineSeries, {
        color: option.hue, lineWidth: 2, lastValueVisible: false, priceLineVisible: false,
        priceFormat: { type: "custom", formatter: pct.format, minMove: .001 },
      }));
    }
    fitted.current = null;
    return () => { graph.remove(); series.current.clear(); chart.current = null; };
  }, [options, theme, zone]);

  useEffect(() => {
    const selected = grouped ? options.find(option => option.marketId === marketId) : undefined;
    options.forEach((option, index) => {
      const focused = selected?.id === option.id;
      const line = series.current.get(option.id);
      line?.applyOptions({
        color: selected && !focused ? `${option.hue}80` : option.hue,
        lineWidth: focused ? 4 : selected ? 1 : 2,
        lastValueVisible: focused,
        crosshairMarkerVisible: !selected || focused,
      });
      if (!selected) line?.setSeriesOrder(index);
    });
    if (selected) series.current.get(selected.id)?.setSeriesOrder(options.length - 1);
  }, [grouped, marketId, options, theme, zone]);

  useEffect(() => {
    let hasData = false;
    for (const [id, line] of series.current) {
      const data = interval === "1m" ? alignMonthlyPoints(points[id] ?? []) : points[id] ?? [];
      hasData ||= data.length > 0;
      line.setData(data.map(point => ({ time: point.t as UTCTimestamp, value: point.p })));
    }
    if (hasData && fitted.current !== interval && (history.data || history.error)) {
      chart.current?.timeScale().fitContent();
      fitted.current = interval;
    }
  }, [points, interval, history.data, history.error, theme]);

  return <>
    <div className="prediction-chart-controls">
      <span className="prediction-feed" data-live={live.connected || undefined}>{live.connected ? "Live odds" : "Polymarket odds"}
        {hasTrend && history.data?.partial && " · Partial history"}</span>
      <div className="segmented" role="group" aria-label="Chart range">
        {(Object.keys(spans) as (keyof typeof spans)[]).map(span => <button type="button" key={span}
          aria-pressed={span === interval} onClick={() => setInterval(span)}>{spans[span]}</button>)}
      </div>
    </div>
    <ChartViewport><div className="prediction-chart">
      <div ref={container} className="prediction-chart-plot" role="img" aria-label="Polymarket probability over time" />
      {history.pending && <div className="prediction-chart-state"><State>Loading price history…</State></div>}
      {!history.pending && !hasTrend && <div className="prediction-chart-state">
        <State error={!!history.error}>{history.error ?? (history.data?.partial ? "Some price history is unavailable." : "Not enough published prices in this range.")}
          {history.error && <button className="text-button" onClick={history.reload}>Retry</button>}
        </State>
      </div>}
    </div></ChartViewport>
    <ul className="prediction-outcomes" aria-label="Market outcomes">
      {options.map(option => {
        const price = last[option.id]?.p ?? option.price;
        const caption = <><span className="prediction-outcome-dot" style={{ background: option.hue }} /><span>{option.label}</span>
          <strong>{price == null ? "—" : pct.format(price)}</strong></>;
        return <li key={option.id}>{grouped
          ? <button type="button" aria-pressed={marketId === option.marketId} onClick={() => onPick(option.marketId)}>{caption}</button>
          : <div>{caption}</div>}</li>;
      })}
    </ul>
  </>;
}
