"use client";

import { useState } from "react";
import { dateLabel } from "../lib/api";
import { useResource } from "../lib/use-resource";
import { EtfFlow } from "./etf-flow";
import { State } from "./shared";

const categories = [["all", "All ETFs"], ["btc", "BTC"], ["eth", "ETH"], ["sol", "SOL"], ["xrp", "XRP"], ["hype", "HYPE"]] as const;
const periods = [["30d", "30D"], ["1y", "1Y"], ["all", "All"]] as const;
type Point = { date: string; value: number };
type Series = { points: Point[]; aggregation: string | null; stale: boolean };
type EtfData = {
  aum: Series | null; ratio: Series | null;
};
const compact = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 2 });
const pct = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const money = (value?: number | null) => value == null ? "—" : compact.format(value);
const percentage = (value?: number | null) => value == null ? "—" : `${pct.format(value)}%`;
const chartDate = (value: string) => new Intl.DateTimeFormat("en-GB", {
  day: "numeric", month: "short", year: "numeric", timeZone: "UTC",
}).format(new Date(value));

export function EtfPanel() {
  const [category, setCategory] = useState<(typeof categories)[number][0]>("all");
  const [period, setPeriod] = useState<(typeof periods)[number][0]>("30d");
  const resource = useResource<EtfData>(`/etf?category=${category}&period=${period}&include_funds=false`, 120_000);
  const data = resource.data;
  return <div className="etf-dashboard">
    <div className="etf-controls">
      <div className="segmented" role="group" aria-label="ETF asset">
        {categories.map(([key, label]) => <button key={key} type="button" aria-pressed={key === category}
          onClick={() => setCategory(key)}>{label}</button>)}
      </div>
    </div>
    <EtfFlow key={category} category={category} />
    {resource.pending && <State>Loading AUM charts…</State>}
    {resource.error && <State error>{resource.error} <button type="button" className="text-button" onClick={resource.reload}>Retry</button></State>}
    {data && <>
      <div className="segmented etf-aum-range" role="group" aria-label="ETF AUM chart range">
        {periods.map(([key, label]) => <button key={key} type="button" aria-pressed={key === period}
          onClick={() => setPeriod(key)}>{label}</button>)}
      </div>
      <div className="etf-charts">
        <EtfChart key={`aum-${category}-${period}`} title="Total AUM" series={data.aum} />
        <EtfChart key={`ratio-${category}-${period}`} title="AUM / market cap" series={data.ratio} ratio />
      </div>
      <div className="etf-source">
        <span>CoinMarketCap{Object.values(data).some(part => part?.stale) ? " · Showing saved data for some sections" : ""}</span>
        <button type="button" className="text-button" onClick={resource.reload}>Refresh</button>
      </div>
    </>}
  </div>;
}

function EtfChart({ title, series, ratio = false }: {
  title: string; series: Series | null; ratio?: boolean;
}) {
  const [active, setActive] = useState<number | null>(null);
  const points = series?.points ?? [];
  const format = ratio ? percentage : money;
  if (!points.length) return <section className="etf-chart"><h2>{title}</h2><p className="etf-empty">Data unavailable for this asset.</p></section>;
  const values = points.map(point => point.value);
  const high = Math.max(...values);
  const low = Math.min(...values);
  const amplitude = high - low || Math.max(Math.abs(high) * .05, 1);
  const y = (value: number) => 10 + 180 * (high + amplitude * .06 - value) / (amplitude * 1.12);
  const x = (index: number) => (index + .5) * 1000 / points.length;
  const ticks = [...new Set([high, (high + low) / 2, low])];
  const shown = points[Math.min(active ?? points.length - 1, points.length - 1)];
  const labels = [...new Set([0, Math.floor((points.length - 1) / 2), points.length - 1])];
  return <section className="etf-chart">
    <header><div><h2>{title}</h2>{series?.aggregation && <span>{series.aggregation}</span>}</div>
      <div className="etf-chart-value"><strong>{format(shown.value)}</strong>
        <time dateTime={shown.date}>{chartDate(shown.date)}</time></div></header>
    <figure>
      <div className="etf-plot">
        <div aria-hidden="true" className="etf-axis">{ticks.map(value =>
          <span key={value} style={{ top: `${y(value) / 2}%` }}>{format(value)}</span>)}</div>
        <svg viewBox="0 0 1000 200" preserveAspectRatio="none" role="img" tabIndex={0}
          aria-label={`${title}, ${chartDate(shown.date)}: ${format(shown.value)}. Use left and right arrows to inspect points.`}
          onBlur={() => setActive(null)} onPointerLeave={() => setActive(null)}
          onPointerMove={event => {
            const bounds = event.currentTarget.getBoundingClientRect();
            const index = Math.floor((event.clientX - bounds.left) / bounds.width * points.length);
            setActive(Math.max(0, Math.min(points.length - 1, index)));
          }} onKeyDown={event => {
            if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
            event.preventDefault();
            const direction = event.key === "ArrowLeft" ? -1 : 1;
            setActive(Math.max(0, Math.min(points.length - 1, (active ?? points.length - 1) + direction)));
          }}>
          {ticks.map(value => <line key={value} className="etf-gridline" x2="1000" y1={y(value)} y2={y(value)} vectorEffect="non-scaling-stroke" />)}
          <polyline className="etf-line" points={points.map((point, i) => `${x(i)},${y(point.value)}`).join(" ")}
            vectorEffect="non-scaling-stroke" />
          {active !== null && active < points.length && <line className="etf-crosshair" x1={x(active)} x2={x(active)} y2="200" vectorEffect="non-scaling-stroke" />}
        </svg>
      </div>
      <figcaption>{labels.map(index => <time key={index} dateTime={points[index].date}>{dateLabel(points[index].date)}</time>)}</figcaption>
    </figure>
  </section>;
}
