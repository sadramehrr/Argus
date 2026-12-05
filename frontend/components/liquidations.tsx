"use client";

import { useState } from "react";
import binanceLogo from "../app/exchange-logos/binance.webp";
import bybitLogo from "../app/exchange-logos/bybit.webp";
import hyperliquidLogo from "../app/exchange-logos/hyperliquid.webp";
import okxLogo from "../app/exchange-logos/okx.webp";
import { dateLabel, timeLabel } from "../lib/api";
import { treemap } from "../lib/treemap";
import { useResource } from "../lib/use-resource";
import { CoinLogo } from "./coin-logo";
import { External, State } from "./shared";

const periods = ["1h", "4h", "12h", "24h"] as const;
type Period = typeof periods[number];
type Group = "Exchange" | "Coin";
type Amounts = { name: string; total: number; long: number | null; short: number | null };
type LiquidationWindow = { total: Amounts; items: Amounts[]; coins: Amounts[]; reported_markets: number; complete_markets: number };
type Market = { configured: boolean; windows?: Partial<Record<Period, LiquidationWindow | null>>; markets?: number; as_of?: string; stale?: boolean };
const refreshMs = 60_000;
const compactUsd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 2 });
const exactUsd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const percent = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 1 });
const money = (value: number | null | undefined) => value == null ? "—" : compactUsd.format(value);
const coinIds: Partial<Record<string, number>> = { BTC: 1, ETH: 1027, SOL: 5426, XRP: 52 };
const exchangeLogos: Partial<Record<string, string>> = {
  Binance: binanceLogo.src,
  Bybit: bybitLogo.src,
  Hyperliquid: hyperliquidLogo.src,
  OKX: okxLogo.src,
};

function MarketLogo({ name, group }: { name: string; group: Group }) {
  const id = group === "Coin" ? coinIds[name] : undefined;
  const src = group === "Exchange" ? exchangeLogos[name] : undefined;
  if (!id && !src) return null;
  return <span className="liquidation-logo" aria-hidden="true">
    {id ? <CoinLogo id={id} /> : <img src={src} width={32} height={32} decoding="async" alt="" />}
  </span>;
}

function longShare({ long, short }: Amounts) {
  if (long == null || short == null || long + short === 0) return null;
  return long / (long + short);
}

function splitBar(item: Amounts) {
  const share = longShare(item);
  if (share == null) return null;
  return <span className="liquidation-split" role="img" aria-label={`${percent.format(share)} long, ${percent.format(1 - share)} short`}>
    <span style={{ width: `${share * 100}%` }} />
  </span>;
}

export function LiquidationsPanel({ zone }: { zone: string }) {
  const market = useResource<Market>("/crypto/liquidations", refreshMs);
  const [period, setPeriod] = useState<Period>("24h");
  const [group, setGroup] = useState<Group>("Exchange");
  const [active, setActive] = useState<string>();
  const [hovered, setHovered] = useState<string>();
  const window = market.data?.windows?.[period];
  const delayed = market.data?.stale || !!market.error;
  const marketCount = market.data?.markets;
  const items = (group === "Exchange" ? window?.items : window?.coins) ?? [];
  const positive = items.filter(item => item.total > 0).sort((a, b) => b.total - a.total);
  const featured = positive.slice(0, 20);
  const detail = featured.find(item => item.name === (hovered ?? active)) ?? featured[0];
  const leadingExchange = window?.items.reduce<Amounts | undefined>((top, row) => !top || row.total > top.total ? row : top, undefined);
  const share = window && window.total.total > 0 && leadingExchange && leadingExchange.total <= window.total.total
    ? leadingExchange.total / window.total.total : null;
  return <section className="panel liquidations-panel" aria-labelledby="liquidations-heading">
    <header className="panel-head liquidation-header">
      <div><h2 id="liquidations-heading">Crypto liquidations</h2><p>BTC, ETH, SOL and XRP perpetuals across tracked exchanges.</p></div>
      {market.data?.as_of && <span className="liquidation-status" data-stale={delayed || undefined}>
        {delayed ? "Showing older data" : "Auto-refresh · 1 min"}
      </span>}
    </header>
    {market.pending && <State>Loading liquidations…</State>}
    {market.error && !market.data && <State error>{market.error} <button type="button" className="text-button" onClick={market.reload}>Retry</button></State>}
    {market.data?.configured === false && <State>Add <code>COINALYZE_API_KEY</code> to the local <code>.env</code> and restart the API to enable liquidation data.</State>}
    {market.data?.configured && <div className="liquidation-layout">
      <div className="liquidation-map-area" id="liquidation-map-area">
        <div className="liquidation-toolbar">
          <h3>Liquidation heatmap</h3>
          <div className="segmented" role="group" aria-label="Liquidation grouping">
            {(["Exchange", "Coin"] as const).map(value => <button key={value} type="button" aria-pressed={group === value} onClick={() => { setGroup(value); setActive(undefined); setHovered(undefined); }}>{value}</button>)}
          </div>
        </div>
        {!window && <State error>Liquidation data is unavailable for this range. <button type="button" className="text-button" onClick={market.reload}>Retry</button></State>}
        {window && !featured.length && <State>No positive liquidations reported for this selection.</State>}
        {featured.length > 0 && <>
          <div className="liquidation-map" role="group" aria-label={`${period} liquidation totals by ${group.toLowerCase()}`} onPointerLeave={() => setHovered(undefined)}>
            {treemap(featured, item => item.total).map(({ item, bounds }) => {
              const share = longShare(item);
              return <button key={item.name} type="button" className="liquidation-tile"
                aria-label={`${item.name}: ${exactUsd.format(item.total)} total`}
                aria-pressed={(active ?? featured[0]?.name) === item.name}
                data-side={share == null || share === .5 ? undefined : share > .5 ? "long" : "short"}
                style={{ left: `${bounds.x}%`, top: `${bounds.y}%`, width: `${bounds.width}%`, height: `${bounds.height}%` }}
                onPointerEnter={event => { if (event.pointerType === "mouse") setHovered(item.name); }}
                onFocus={() => setActive(item.name)} onClick={() => setActive(item.name)}>
                <span className="liquidation-tile-copy">
                  <span className="liquidation-tile-heading"><MarketLogo name={item.name} group={group} /><span>{item.name}</span></span>
                  <strong>{money(item.total)}</strong>
                </span>
              </button>;
            })}
          </div>
          <div className="liquidation-map-note">
            <span><i className="liquidation-dot long" /> Long dominant</span>
            <span><i className="liquidation-dot short" /> Short dominant</span>
          </div>
          {detail && <dl className="liquidation-detail" aria-label="Selected liquidation tile">
            <div><dt><MarketLogo name={detail.name} group={group} />{detail.name}</dt><dd>{exactUsd.format(detail.total)}</dd></div>
            <div><dt>Long</dt><dd className="long">{detail.long == null ? "—" : exactUsd.format(detail.long)}</dd></div>
            <div><dt>Short</dt><dd className="short">{detail.short == null ? "—" : exactUsd.format(detail.short)}</dd></div>
          </dl>}
        </>}
      </div>
      <aside className="liquidation-totals" aria-label="Tracked market liquidation totals">
        <h3>Tracked market totals</h3>
        <div className="liquidation-windows" role="group" aria-label="Liquidation time range">
          {periods.map(value => {
            const entry = market.data?.windows?.[value];
            return <button type="button" className="liquidation-window" key={value} aria-pressed={period === value}
              aria-controls="liquidation-map-area"
              onClick={() => { setPeriod(value); setActive(undefined); setHovered(undefined); }}>
              <span className="liquidation-window-heading"><span>{value}</span><strong>{money(entry?.total.total)}</strong></span>
              <span className="liquidation-window-row"><span>Long</span><span className="long">{money(entry?.total.long)}</span></span>
              <span className="liquidation-window-row"><span>Short</span><span className="short">{money(entry?.total.short)}</span></span>
              {entry && splitBar(entry.total)}
              {!entry ? <small>Unavailable</small> : entry.complete_markets !== marketCount && <small>Partial data</small>}
            </button>;
          })}
        </div>
        {window && <div className="liquidation-summary">
          {leadingExchange && share != null && <div>
            <span>Largest exchange share · {period}</span>
            <strong><MarketLogo name={leadingExchange.name} group="Exchange" />{leadingExchange.name}<span>{percent.format(share)}</span></strong>
          </div>}
          {marketCount != null && <p>{window.reported_markets}/{marketCount} contracts reporting · {period}</p>}
        </div>}
      </aside>
    </div>}
    <footer className="liquidation-source">
      <External url="https://coinalyze.net/">Coinalyze</External>
      {market.data?.as_of && <span>Data through <time dateTime={market.data.as_of}>{dateLabel(market.data.as_of, zone)} · {timeLabel(market.data.as_of, zone)}</time></span>}
    </footer>
  </section>;
}
