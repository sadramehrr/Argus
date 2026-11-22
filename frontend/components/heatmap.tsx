"use client";

import { useState } from "react";
import { dateLabel } from "../lib/api";
import { useResource } from "../lib/use-resource";
import { State } from "./shared";
import Widget from "./widget";

const markets = [
  { label: "Crypto", detail: "Crypto market", provider: "crypto-heatmap" },
  { label: "US stocks", detail: "S&P 500 constituents", provider: "stock-heatmap", source: "SPX500" },
  { label: "China stocks", detail: "Hang Seng China Enterprises", provider: "stock-heatmap", source: "HSCEI" },
  { label: "Taiwan stocks", detail: "Taiwan Stock Exchange", provider: "twse" },
] as const;

export function HeatmapPanel() {
  const [index, setIndex] = useState(0);
  const market = markets[index];
  return <section className="panel heatmap-panel">
    <div className="panel-head">
      <div><h2>{market.detail}</h2><p>{market.provider === "twse"
        ? "Daily percentage change · Most traded stocks"
        : market.label === "China stocks" ? "Daily percentage change · Hong Kong-listed Chinese companies"
        : "Daily percentage change · Tile size by market cap"}</p></div>
      <div className="segmented" role="group" aria-label="Heatmap market">
        {markets.map((item, position) => <button key={item.label} aria-pressed={index === position}
          type="button" onClick={() => setIndex(position)}>{item.label}</button>)}
      </div>
    </div>
    {market.provider === "twse" ? <TaiwanGrid />
      : <Widget kind={market.provider} dataSource={"source" in market ? market.source : undefined} />}
  </section>;
}

type TaiwanData = { date: string; stale: boolean; items: { symbol: string; name: string; change_pct: number }[] };

function TaiwanGrid() {
  const { data, pending, error, reload } = useResource<TaiwanData>("/heatmap/taiwan", 300_000);
  if (pending) return <State>Loading the latest Taiwan session…</State>;
  if (error && !data) return <State error>{error} <button className="text-button" onClick={reload}>Retry</button></State>;
  if (!data) return null;
  return <>
    <State>Session {dateLabel(data.date, "Asia/Taipei")}{data.stale || error ? " · Saved data" : ""}</State>
    <div className="taiwan-grid" role="list" aria-label="Taiwan stocks by daily change">
      {data.items.map(item => {
        const positive = item.change_pct > 0;
        const level = Math.min(Math.abs(item.change_pct) * 9, 70) + 20;
        const color = item.change_pct === 0 ? "#465257"
          : `color-mix(in srgb, ${positive ? "#137b52" : "#ae3144"} ${level}%, #374449)`;
        return <div className="taiwan-cell" role="listitem" key={item.symbol} title={item.name} style={{ background: color }}>
          <strong>{item.symbol}</strong><span>{item.name}</span>
          <span>{positive ? "+" : ""}{item.change_pct.toFixed(2)}%</span>
        </div>;
      })}
    </div>
  </>;
}
