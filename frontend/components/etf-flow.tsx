"use client";

import { useMemo, useState } from "react";
import { useResource } from "../lib/use-resource";
import { State } from "./shared";

const ranges = [[7, "1W"], [30, "1M"], [90, "3M"], [180, "6M"], [365, "1Y"], [0, "All"]] as const;
const intervals = [["day", "Day"], ["week", "Week"], ["month", "Month"], ["quarter", "Quarter"], ["year", "Year"], ["cumulative", "Cumulative"]] as const;
type Interval = (typeof intervals)[number][0];
type Daily = { date: string; total: number | null; funds: Record<string, number> };
type History = { points: Daily[]; tickers: string[]; stale: boolean };
type Point = { date: string; value: number; funds: Record<string, number> };
const assets = {
  btc: { label: "Bitcoin", color: "#e99a38", since: "2024-01-11" },
  eth: { label: "Ethereum", color: "#8293ff", since: "2024-07-23" },
  sol: { label: "Solana", color: "#25baa1", since: "2025-10-28" },
  hype: { label: "Hyperliquid", color: "#4ab0dc", since: "2026-05-12" },
} as const;
type FlowAsset = keyof typeof assets;
const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 2 });
const exact = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 });
const dayLabel = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const tickLabel = new Intl.DateTimeFormat("en-GB", { month: "short", day: "numeric", timeZone: "UTC" });
const yearLabel = new Intl.DateTimeFormat("en-GB", { month: "short", year: "2-digit", timeZone: "UTC" });
const dayMs = 86_400_000;
const dateOf = (day: string) => new Date(`${day}T00:00:00Z`);
const iso = (date: Date) => date.toISOString().slice(0, 10);
const tone = (value: number) => value > 0 ? "up" : value < 0 ? "down" : undefined;

function bucket(day: string, interval: Interval) {
  const date = dateOf(day);
  const year = date.getUTCFullYear();
  const month = date.getUTCMonth();
  if (interval === "week") return iso(new Date(date.getTime() - (date.getUTCDay() + 6) % 7 * dayMs));
  if (interval === "month") return iso(new Date(Date.UTC(year, month, 1)));
  if (interval === "quarter") return iso(new Date(Date.UTC(year, Math.floor(month / 3) * 3, 1)));
  if (interval === "year") return `${year}-01-01`;
  return day;
}

function aggregate(rows: Daily[], interval: Interval, fund: string) {
  const buckets = new Map<string, Point>();
  let cumulative = 0;
  const running: Record<string, number> = Object.create(null);
  for (const row of rows) {
    const value = fund ? row.funds[fund] : row.total;
    if (value == null) continue;
    const date = bucket(row.date, interval);
    const point = buckets.get(date) ?? { date, value: 0, funds: Object.create(null) as Record<string, number> };
    cumulative += value;
    point.value = interval === "cumulative" ? cumulative : point.value + value;
    if (!fund) {
      for (const [ticker, amount] of Object.entries(row.funds)) {
        if (interval === "cumulative") {
          running[ticker] = (running[ticker] ?? 0) + amount;
          point.funds[ticker] = running[ticker];
        } else {
          point.funds[ticker] = (point.funds[ticker] ?? 0) + amount;
        }
      }
    }
    buckets.set(date, point);
  }
  return [...buckets.values()];
}

export function EtfFlow({ category }: { category: string }) {
  const byAsset = category === "all";
  const resource = useResource<History>(`/etf/flow-history?category=${category}${byAsset ? "&by_asset=true" : ""}`, 120_000);
  const [range, setRange] = useState<number | null>(90);
  const [interval, setInterval] = useState<Interval>("day");
  const [fund, setFund] = useState("");
  const [customStart, setCustomStart] = useState("");
  const [customEnd, setCustomEnd] = useState("");
  const history = useMemo(() => resource.data?.points ?? [], [resource.data]);
  const first = history[0]?.date ?? "";
  const latest = history.at(-1)?.date ?? "";
  const presetStart = range && latest ? iso(new Date(dateOf(latest).getTime() - (range - 1) * dayMs)) : first;
  const start = range === null ? customStart || first : presetStart > first ? presetStart : first;
  const end = range === null ? customEnd || latest : latest;
  const reversed = Boolean(start && end && start > end);
  const rows = useMemo(() => history.filter(row => row.date >= start && row.date <= end), [history, start, end]);
  const points = useMemo(() => interval === "cumulative"
    ? aggregate(history, interval, fund).filter(point => point.date >= start && point.date <= end)
    : aggregate(rows, interval, fund), [rows, history, interval, fund, start, end]);
  const reported = rows.flatMap(row => {
    const value = fund ? row.funds[fund] : row.total;
    return value == null ? [] : [value];
  });
  const total = reported.reduce((sum, value) => sum + value, 0);
  const drawnAssets = byAsset ? (resource.data?.tickers ?? []) as FlowAsset[] : [];
  const coverageStart = interval === "cumulative" ? first : start;
  const coveredRows = interval === "cumulative" ? history.filter(row => row.date <= end) : rows;
  const fundStart = fund ? history.find(row => row.funds[fund] != null)?.date : undefined;
  const since = assets[category as FlowAsset]?.since;
  const partial = byAsset
    ? coveredRows.some(row => (Object.keys(assets) as FlowAsset[])
        .some(asset => row.date >= assets[asset].since && row.funds[asset] == null))
    : (since && coverageStart === first && first > since) || coveredRows
        .some(row => fund ? !!fundStart && row.date >= fundStart && row.funds[fund] == null : row.total == null);

  function custom(field: "start" | "end", value: string) {
    if (range !== null) {
      setCustomStart(start);
      setCustomEnd(end);
    }
    if (field === "start") setCustomStart(value);
    else setCustomEnd(value);
    setRange(null);
  }

  return <section className="etf-chart etf-flow-panel" aria-labelledby="etf-flow-title">
    <header>
      <div><h2 id="etf-flow-title">ETF net flow</h2><span>USD · CoinMarketCap{resource.data?.stale ? " · Cached data" : ""}</span></div>
      {reported.length > 0 && <div className="etf-flow-net">
        <span>{partial ? "Reported net flow in range" : "Net flow in range"}</span><strong className={tone(total)} title={exact.format(total)}>{usd.format(total)}</strong>
      </div>}
    </header>
    <div className="etf-flow-controls" data-asset-breakdown={byAsset || undefined}>
      <div role="group" className="segmented" aria-label="ETF flow date range">
        {ranges.map(([days, label]) => <button type="button" key={days} aria-pressed={range === days}
          onClick={() => setRange(days)}>{label}</button>)}
      </div>
      {!byAsset && <label className="etf-flow-select">Fund <select value={fund} onChange={event => setFund(event.target.value)}>
        <option value="">All funds</option>
        {resource.data?.tickers.map(ticker => <option key={ticker}>{ticker}</option>)}
      </select></label>}
      <div role="group" className="segmented" aria-label="ETF flow aggregation">
        {intervals.map(([key, label]) => <button type="button" key={key} aria-pressed={interval === key}
          onClick={() => setInterval(key)}>{label}</button>)}
      </div>
      <div className="etf-flow-dates">
        <label>From <input type="date" min={first || undefined} max={latest || undefined} value={start}
          disabled={!latest} onInput={event => custom("start", event.currentTarget.value)} /></label>
        <label>To <input type="date" min={first || undefined} max={latest || undefined} value={end}
          disabled={!latest} onInput={event => custom("end", event.currentTarget.value)} /></label>
      </div>
    </div>
    {partial && <State>Some reports are missing. Chart and totals reflect reported flows.</State>}
    {drawnAssets.length > 0 && <ul className="etf-flow-legend" aria-label="Assets in flow chart">
      {drawnAssets.map(asset => <li key={asset}><span style={{ background: assets[asset].color }} />{assets[asset].label}</li>)}
    </ul>}
    {resource.pending && <State>Loading ETF flow history…</State>}
    {resource.error && <State error>{resource.error} <button type="button" className="text-button" onClick={resource.reload}>Retry</button></State>}
    {resource.data && (reversed ? <State error>Choose an end date on or after the start date.</State>
      : points.length ? <FlowPlot key={`${category}-${fund}-${start}-${end}-${interval}`} points={points} interval={interval} drawnAssets={drawnAssets} />
      : <State>No reported flows in this date range.</State>)}
  </section>;
}

function FlowPlot({ points, interval, drawnAssets }: { points: Point[]; interval: Interval; drawnAssets: FlowAsset[] }) {
  const [active, setActive] = useState<number | null>(null);
  const line = interval === "cumulative";
  const stamps = points.map(point => dateOf(point.date).getTime());
  const first = stamps[0];
  const last = stamps.at(-1)!;
  const span = Math.max(dayMs, last - first);
  const compared = drawnAssets.length > 0;
  const values = points.flatMap(point => {
    if (!compared) return [point.value];
    const amounts = Object.values(point.funds);
    if (line) return amounts;
    return amounts.reduce(([inflow, outflow], value) => value >= 0 ? [inflow + value, outflow] : [inflow, outflow + value], [0, 0]);
  });
  const high = Math.max(0, ...values);
  const low = Math.min(0, ...values);
  const extent = high - low || 1;
  const y = (value: number) => 8 + 184 * (high + extent * .07 - value) / (extent * 1.14);
  const width = Math.min(34, (960 / points.length) * .72);
  const x = (index: number) => points.length === 1 ? 500 : 20 + (stamps[index] - first) / span * 960;
  const selected = Math.min(active ?? points.length - 1, points.length - 1);
  const point = points[selected];
  const details = Object.entries(point.funds).filter(([, value]) => value !== 0)
    .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])).slice(0, 4);
  const labels = [...new Set([0, Math.floor((points.length - 1) / 3), Math.floor((points.length - 1) * 2 / 3), points.length - 1])];
  const ticks = [...new Set([high, high / 2, 0, low / 2, low])];
  const dateLabel = span > 200 * dayMs ? yearLabel : tickLabel;
  const shownDate = dayLabel.format(dateOf(point.date));

  return <figure className="etf-flow-figure">
    <div className="etf-flow-readout">
      <time dateTime={point.date}>{shownDate}</time>
      <strong className={tone(point.value)} title={exact.format(point.value)}>{usd.format(point.value)}</strong>
      {details.map(([ticker, value]) => <span key={ticker}>{compared ? assets[ticker as FlowAsset].label : ticker} <b className={tone(value)} title={exact.format(value)}>{usd.format(value)}</b></span>)}
    </div>
    <div className="etf-plot">
      <div className="etf-axis" aria-hidden="true">{ticks.map(value =>
        <span key={value} style={{ top: `${y(value) / 2}%` }}>{usd.format(value)}</span>)}</div>
      <svg viewBox="0 0 1000 200" preserveAspectRatio="none" role="img" tabIndex={0}
        aria-label={`ETF flow for ${shownDate}: ${exact.format(point.value)}. Use left and right arrows to explore dates.`}
        onBlur={() => setActive(null)} onPointerLeave={() => setActive(null)}
        onPointerMove={event => {
          const bounds = event.currentTarget.getBoundingClientRect();
          const position = (event.clientX - bounds.left) / bounds.width * 1000;
          const nearest = stamps.reduce((nearest, _, i) => Math.abs(x(i) - position) < Math.abs(x(nearest) - position) ? i : nearest, 0);
          setActive(nearest);
        }}
        onKeyDown={event => {
          if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
          event.preventDefault();
          setActive(Math.max(0, Math.min(points.length - 1, selected + (event.key === "ArrowLeft" ? -1 : 1))));
        }}>
        {ticks.map(value => <line key={value} className={value === 0 ? "etf-flow-zero" : "etf-gridline"}
          x2="1000" y1={y(value)} y2={y(value)} vectorEffect="non-scaling-stroke" />)}
        {compared && (line ? drawnAssets.map(asset => <polyline key={asset} className="etf-line" style={{ stroke: assets[asset].color }}
          vectorEffect="non-scaling-stroke" points={points.flatMap((item, i) => item.funds[asset] == null ? [] : [`${x(i)},${y(item.funds[asset])}`]).join(" ")} />)
          : points.map((item, i) => {
            let inflow = 0;
            let outflow = 0;
            return <g key={item.date}>{drawnAssets.map(asset => {
              const value = item.funds[asset];
              if (!value) return null;
              const bottom = value > 0 ? inflow : outflow;
              const top = bottom + value;
              if (value > 0) inflow = top;
              else outflow = top;
              return <rect key={asset} x={x(i) - width / 2} width={width} y={Math.min(y(top), y(bottom))}
                height={Math.abs(y(top) - y(bottom))} fill={assets[asset].color} />;
            })}</g>;
          }))}
        {!compared && (line ? <polyline className="etf-line" vectorEffect="non-scaling-stroke"
          points={points.map((item, i) => `${x(i)},${y(item.value)}`).join(" ")} /> :
          points.map((item, i) => <rect key={item.date} x={x(i) - width / 2} width={width}
            y={Math.min(y(item.value), y(0))} height={item.value === 0 ? 0 : Math.max(.45, Math.abs(y(item.value) - y(0)))}
            className={item.value < 0 ? "etf-outflow" : "etf-inflow"} />))}
        {active !== null && <line className="etf-crosshair" x1={x(selected)} x2={x(selected)} y2="200" vectorEffect="non-scaling-stroke" />}
      </svg>
    </div>
    <figcaption>{labels.map(i => <time key={i} dateTime={points[i].date}>{dateLabel.format(dateOf(points[i].date))}</time>)}</figcaption>
  </figure>;
}
