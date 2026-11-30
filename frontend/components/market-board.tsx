"use client";

import { useEffect, useRef, useState } from "react";
import { dayInZone, type Asset } from "../lib/api";
import { useResource } from "../lib/use-resource";
import Widget, { TradingViewAttribution } from "./widget";

type Quote = { label: string; symbol: string; detail?: string };
type Sector = "stock" | "crypto" | "commodities";
type MarketLists = Record<Sector, Quote[]>;

const sectors: { id: Sector; name: string }[] = [
  { id: "stock", name: "Stocks" }, { id: "crypto", name: "Crypto" }, { id: "commodities", name: "Commodities" },
];
const defaults: MarketLists = {
  stock: [
    { label: "S&P 500", symbol: "FOREXCOM:SPXUSD", detail: "US large-cap benchmark" },
    { label: "Nasdaq 100", symbol: "FOREXCOM:NSXUSD", detail: "US technology benchmark" },
    { label: "Dow Jones", symbol: "FOREXCOM:DJI", detail: "Dow Jones Industrial Average" },
  ],
  crypto: [
    { label: "Crypto market cap", symbol: "CRYPTOCAP:TOTAL", detail: "Top 125 cryptocurrencies" },
    { label: "Bitcoin", symbol: "BITSTAMP:BTCUSD" }, { label: "Ethereum", symbol: "BITSTAMP:ETHUSD" },
  ],
  commodities: [
    { label: "Gold", symbol: "TVC:GOLD", detail: "Gold · USD" },
    { label: "Oil", symbol: "TVC:USOIL", detail: "WTI crude · USD" },
    { label: "Silver", symbol: "TVC:SILVER" },
  ],
};
const moreCommodities: Quote[] = [
  { label: "Brent crude oil", symbol: "TVC:UKOIL" }, { label: "Natural gas", symbol: "NYMEX:NG1!" },
  { label: "Copper", symbol: "COMEX:HG1!" }, { label: "Platinum", symbol: "NYMEX:PL1!" },
  { label: "Corn", symbol: "CBOT:ZC1!" }, { label: "Wheat", symbol: "CBOT:ZW1!" },
];
const storageKey = "horizon-overview-symbols";
const activeKey = "horizon-overview-active-symbol";

export function MarketBoard({ zone }: { zone: string }) {
  const [lists, setLists] = useState(defaults);
  const [loaded, setLoaded] = useState(false);
  const [active, setActive] = useState("BITSTAMP:BTCUSD");
  const [editing, setEditing] = useState<Sector | null>(null);
  const chart = useRef<HTMLElement>(null);
  useEffect(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(storageKey) ?? "null") as MarketLists | null;
      if (saved && sectors.every(({ id }) => Array.isArray(saved[id]) && saved[id].every(quote =>
        typeof quote?.label === "string" && typeof quote?.symbol === "string" &&
        (quote.detail === undefined || typeof quote.detail === "string")))) setLists(saved);
      const last = localStorage.getItem(activeKey);
      if (last) setActive(last);
    } catch {
      // Keep the defaults if saved preferences cannot be read.
    }
    setLoaded(true);
  }, []);

  useEffect(() => {
    if (!loaded) return;
    try {
      localStorage.setItem(storageKey, JSON.stringify(lists));
    } catch {
      // Keep the changes in the dashboard when storage is unavailable.
    }
  }, [lists, loaded]);

  function update(id: Sector, change: (symbols: Quote[]) => Quote[]) {
    setLists(current => ({ ...current, [id]: change(current[id]) }));
  }

  const quotes = [...new Map(sectors.flatMap(({ id }) => lists[id]).map(quote => [quote.symbol, quote])).values()];
  const market = quotes.find(quote => quote.symbol === active) ?? quotes[0];

  function showChart(symbol: string) {
    setActive(symbol);
    try { localStorage.setItem(activeKey, symbol); } catch { /* The current chart can still be opened. */ }
    if (chart.current && chart.current.getBoundingClientRect().top >= window.innerHeight - 100) {
      chart.current.scrollIntoView({ block: "start" });
    }
  }

  return <>
    <div className="market-summary panel">
      <OverviewDate zone={zone} />
      <section className="panel market-sectors" aria-label="Market quotes">
        {sectors.map(({ id, name }) => <section className="quote-board" data-sector={id} key={id}>
          <header className="quote-heading">
            <h2>{name}</h2>
            <button className="text-button" type="button" aria-expanded={editing === id} aria-label={`Edit ${name} symbols`}
              onClick={() => setEditing(editing === id ? null : id)}>{editing === id ? "Done" : "Edit"}</button>
          </header>
          {editing === id ? <QuoteEditor sector={id} name={name} selected={lists[id]} onChange={change => update(id, change)} />
            : lists[id].length > 0 ? <div className="quote-viewport">
              <div className="quote-stack">
                <div inert><Widget key={JSON.stringify(lists[id].map(quote => quote.symbol))} kind="overview" symbols={lists[id]} /></div>
                <ul className="quote-selectors" aria-label={`${name} quotes`}>
                  {lists[id].map(quote => <li key={quote.symbol}>
                    <button type="button" aria-pressed={market?.symbol === quote.symbol}
                      aria-label={`View ${quote.label} chart`} onClick={() => showChart(quote.symbol)} />
                  </li>)}
                </ul>
              </div>
            </div> : <p className="state">No symbols added.</p>}
        </section>)}
        {quotes.length > 0 && <TradingViewAttribution />}
      </section>
    </div>
    {market && <section className="panel market-board" aria-label={`Market chart for ${market.label}`} ref={chart}>
      <Widget key={market.symbol} kind="chart" symbol={market.symbol.toUpperCase()} tallerChart />
    </section>}
  </>;
}

const days = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"];
const fullDate = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
const monthLabel = new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });

function OverviewDate({ zone }: { zone: string }) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 60_000);
    return () => window.clearInterval(timer);
  }, []);

  const today = dayInZone(now, zone);
  const date = new Date(`${today}T00:00:00Z`);
  const year = date.getUTCFullYear();
  const month = date.getUTCMonth();
  const offset = (new Date(Date.UTC(year, month, 1)).getUTCDay() + 6) % 7;
  const dayCount = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();

  return <aside className="overview-date" aria-label="Today">
    <a href="#calendar" className="overview-date-label" aria-label={`Open calendar, ${fullDate.format(date)}`}>
      <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
        <rect x="4" y="6" width="16" height="14" rx="2" /><path d="M4 10h16M8 4v4m8-4v4" />
      </svg>
      <time dateTime={today}>{fullDate.format(date)}</time>
    </a>
    <div className="overview-month" aria-hidden="true">
      <p>{monthLabel.format(date)}</p>
      <div className="overview-month-days">
        {days.map(name => <span className="overview-weekday" key={name}>{name}</span>)}
        {Array.from({ length: offset }, (_, i) => <span key={`blank-${i}`} />)}
        {Array.from({ length: dayCount }, (_, i) => <span key={i} data-today={i + 1 === date.getUTCDate() || undefined}>{i + 1}</span>)}
      </div>
    </div>
  </aside>;
}

function QuoteEditor({ sector, name, selected, onChange }: {
  sector: Sector; name: string; selected: Quote[]; onChange: (change: (symbols: Quote[]) => Quote[]) => void;
}) {
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const value = input.trim();
  const code = value.toUpperCase();
  const isExactSymbol = /^[A-Z0-9_]+:[A-Z0-9][A-Z0-9._!/-]*$/.test(code);
  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(value), 200);
    return () => window.clearTimeout(timer);
  }, [value]);

  const results = useResource<{ items: Asset[] }>(sector !== "commodities" && value === query &&
    query.length >= 2 && !isExactSymbol ? `/assets/search?${new URLSearchParams({ q: query, kind: sector })}` : null);
  const presets = sector === "commodities" ? [...defaults[sector], ...moreCommodities] : defaults[sector];
  const options = presets.filter(quote => `${quote.label.toUpperCase()} ${quote.symbol}`.includes(code));
  for (const item of results.data?.items ?? []) {
    if (item.tradingview_symbol) options.push({ label: item.symbol, symbol: item.tradingview_symbol, detail: item.name });
  }
  if (isExactSymbol) options.push({ label: code.split(":")[1], symbol: code });
  const existing = new Set(selected.map(quote => quote.symbol));
  const unique = new Map<string, Quote>();
  for (const quote of options) {
    if (!existing.has(quote.symbol) && !unique.has(quote.symbol)) unique.set(quote.symbol, quote);
  }
  const suggestions = [...unique.values()].slice(0, 15);

  return <div className="quote-editor">
    <div className="search-input">
      <input type="search" aria-label={`Search ${name} symbols`} placeholder="Name or EXCHANGE:SYMBOL"
        value={input} maxLength={80} autoComplete="off" onChange={event => setInput(event.target.value)} />
    </div>
    {results.pending && <p role="status">Searching…</p>}
    {results.error && <p role="status">{results.error} <button type="button" className="text-button" onClick={results.reload}>Retry</button></p>}
    {suggestions.length > 0 && <ul className="quote-suggestions" aria-label={`Add ${name} symbols`}>
      {suggestions.map(quote => <li key={quote.symbol}><button type="button" title={quote.detail ?? quote.symbol}
        aria-label={`Add ${quote.label} (${quote.symbol})`} onClick={() => {
          onChange(current => current.some(item => item.symbol === quote.symbol) ? current : [...current, quote]);
          setInput("");
        }}>
        <span>{quote.label}<small>{quote.symbol}</small></span><span aria-hidden="true">+</span>
      </button></li>)}
    </ul>}
    {!results.pending && !results.error && suggestions.length === 0 && value.length >= 2 &&
      (sector === "commodities" || value === query) && <p role="status">No matches. Try an exact TradingView symbol.</p>}
    {selected.length > 0 ? <ul className="quote-edit-list" aria-label={`${name} symbols`}>
      {selected.map(quote => <li key={quote.symbol}>
        <span><strong>{quote.label}</strong><small>{quote.symbol}</small></span>
        <button type="button" title={`Remove ${quote.label}`} aria-label={`Remove ${quote.label}`}
          onClick={() => onChange(current => current.filter(item => item.symbol !== quote.symbol))}>×</button>
      </li>)}
    </ul> : <p>No symbols added.</p>}
  </div>;
}
