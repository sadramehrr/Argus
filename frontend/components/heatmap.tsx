"use client";

import { useEffect, useRef, useState } from "react";
import { dateLabel } from "../lib/api";
import { treemap } from "../lib/treemap";
import { MARKET_REFRESH_MS, useResource } from "../lib/use-resource";
import { CoinLogo } from "./coin-logo";
import { State } from "./shared";
import Widget from "./widget";

const markets = [
  { label: "Crypto", detail: "Crypto market", description: "Rolling 24-hour change · Tile size by market cap" },
  { label: "US stocks", detail: "S&P 500 constituents", description: "1-day performance · Delayed quotes" },
] as const;

export function HeatmapPanel({ zone }: { zone: string }) {
  const [index, setIndex] = useState(0);
  const market = markets[index];
  return <section className="panel heatmap-panel">
    <div className="panel-head">
      <div><h2>{market.detail}</h2><p>{market.description}</p></div>
      <div className="segmented" role="group" aria-label="Heatmap market">
        {markets.map((item, position) => <button key={item.label} aria-pressed={index === position}
          type="button" onClick={() => setIndex(position)}>{item.label}</button>)}
      </div>
    </div>
    {market.label === "US stocks" ? <StockHeatmap /> : <CryptoTreemap zone={zone} />}
  </section>;
}

type CryptoAsset = {
  id: number; symbol: string; name: string; market_cap: number; change_pct: number;
  price?: number | null; volume_24h?: number | null;
  updated_at?: string | null;
};
type CryptoData = { stale: boolean; updated_at: string | null; items: CryptoAsset[] };
type QuoteTarget = { id: number; x: number; y: number };
const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumSignificantDigits: 6 });
const compactUsd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 2 });
const percent = (value: number) => `${value > 0 ? "+" : ""}${value.toFixed(2)}%`;

function CryptoTreemap({ zone }: { zone: string }) {
  const { data, pending, error, reload } = useResource<CryptoData>("/heatmap/crypto", 20_000);
  const map = useRef<HTMLDivElement>(null);
  const [hovered, setHovered] = useState<QuoteTarget>();
  const [focused, setFocused] = useState<QuoteTarget>();
  if (pending) return <State>Loading CoinMarketCap data…</State>;
  if (error && !data) return <State error>{error} <button className="text-button" onClick={reload}>Retry</button></State>;
  if (!data?.items.length) return null;
  const tiles = treemap(data.items, asset => asset.market_cap);
  const target = hovered ?? focused;
  const quote = data.items.find(item => item.id === target?.id);
  const quoteTime = new Intl.DateTimeFormat("en-GB", {
    timeZone: zone, hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
  return <>
    <div className="crypto-treemap" ref={map} onKeyDown={event => {
      if (event.key === "Escape") { setHovered(undefined); setFocused(undefined); }
    }}>
      <div role="group" aria-label="Cryptocurrencies by market cap and 24-hour change">
        {tiles.map(({ item: asset, bounds: { x, y, width, height } }) => {
          const change = asset.change_pct;
          const label = percent(change);
          const strength = 30 + Math.min(Math.abs(change) * 14, 70);
          const background = change === 0 ? "#414955"
            : `color-mix(in srgb, ${change > 0 ? "#12684c" : "#a52f45"} ${strength}%, #353d49)`;
          const center = { id: asset.id, x: x + width / 2, y: y + height / 2 };
          return <button key={asset.id} type="button" className="crypto-tile"
            aria-label={`${asset.name} (${asset.symbol}), ${label}`}
            aria-describedby={quote?.id === asset.id ? "crypto-quote" : undefined}
            onPointerEnter={event => {
              const bounds = map.current?.getBoundingClientRect();
              if (event.pointerType === "mouse" && bounds) setHovered({
                id: asset.id, x: 100 * (event.clientX - bounds.left) / bounds.width,
                y: 100 * (event.clientY - bounds.top) / bounds.height,
              });
            }}
            onPointerLeave={() => setHovered(undefined)}
            onFocus={() => setFocused(center)} onBlur={() => setFocused(undefined)}
            onClick={() => setFocused(center)}
            style={{ left: `${x}%`, top: `${y}%`, width: `${width}%`, height: `${height}%` }}>
            <span className="crypto-tile-content" style={{ background }}>
              <CoinLogo id={asset.id} />
              <span className="crypto-tile-label"><strong>{asset.symbol}</strong><span>{label}</span></span>
            </span>
          </button>;
        })}
      </div>
      {target && quote && <div className="crypto-quote" id="crypto-quote" role="tooltip" style={{
        left: `clamp(8px, calc(${target.x}% + 10px), calc(100% - min(14rem, 100% - 16px) - 8px))`,
        ...(target.y < 50 ? { top: `calc(${target.y}% + 12px)` } : { bottom: `calc(${100 - target.y}% + 12px)` }),
      }}>
        <div className="crypto-quote-heading">
          <CoinLogo key={quote.id} id={quote.id} />
          <strong>{quote.name} <span>({quote.symbol})</span></strong>
        </div>
        <dl>
          {quote.price != null && <><dt>Price</dt><dd>{usd.format(quote.price)}</dd></>}
          <dt>24h change</dt><dd>{percent(quote.change_pct)}</dd>
          <dt>Market cap</dt><dd>{compactUsd.format(quote.market_cap)}</dd>
          {quote.volume_24h != null && <><dt>24h volume</dt><dd>{compactUsd.format(quote.volume_24h)}</dd></>}
        </dl>
        {quote.updated_at && <time dateTime={quote.updated_at}>As of {quoteTime.format(new Date(quote.updated_at))}</time>}
      </div>}
    </div>
    <div className="heatmap-meta">
      <p>CoinMarketCap · {data.updated_at
        ? <time dateTime={data.updated_at}>Quotes as of {dateLabel(data.updated_at, zone)}, {quoteTime.format(new Date(data.updated_at))}</time>
        : "Quote time unavailable"}{data.stale || error ? " · Showing older quotes" : ""}</p>
      <button type="button" className="text-button" onClick={reload}>Refresh</button>
    </div>
  </>;
}

function StockHeatmap() {
  const [revision, setRevision] = useState(0);
  const map = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (!document.hidden && !map.current?.matches(":hover, :focus-within")) {
        setRevision(value => value + 1);
      }
    }, MARKET_REFRESH_MS);
    return () => window.clearInterval(timer);
  }, []);
  return <>
    <div ref={map} className="stock-heatmap"><Widget key={revision} kind="stock-heatmap" /></div>
    <div className="heatmap-meta">
      <button type="button" className="text-button" onClick={() => setRevision(value => value + 1)}>Refresh</button>
    </div>
  </>;
}
