"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, dateLabel, errorText, type Asset, type Page } from "../lib/api";
import { useResource } from "../lib/use-resource";
import { State } from "./shared";
import Widget from "./widget";

type Candidate = Omit<Asset, "id">;
type Search = { items: Candidate[] };
const activeChartKey = "horizon-watchlist-active-asset";
const assetKey = (asset: Candidate) => `${asset.asset_type}:${asset.canonical_id}`;

export function WatchlistPanel() {
  const list = useResource<Page<Asset>>("/watchlist?limit=500");
  const [selected, setSelected] = useState<number | null>(null);
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const chart = useRef<HTMLElement>(null);
  const scroller = useRef<HTMLUListElement>(null);
  const transfer = useRef<HTMLDetailsElement>(null);
  const [mutation, setMutation] = useState({ busy: false, message: "", error: false });
  const searchText = input.trim();
  const canSearch = searchOpen && searchText.length >= 2;
  const result = useResource<Search>(canSearch && query === searchText
    ? `/assets/search?${new URLSearchParams({ q: query })}` : null);
  const assets = list.data?.items ?? [];
  const current = assets.find(asset => asset.id === selected) ?? assets[0];
  const added = new Map(assets.map(asset => [assetKey(asset), asset]));
  const suggestions = new Map<string, Candidate>();
  for (const item of result.data?.items ?? []) {
    const key = assetKey(item);
    if (!suggestions.has(key)) suggestions.set(key, item);
  }
  const currentId = current?.id;

  useEffect(() => {
    try {
      const id = Number(localStorage.getItem(activeChartKey));
      if (Number.isSafeInteger(id) && id > 0) setSelected(id);
    } catch { /* The first available asset is shown. */ }
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(searchText), 200);
    return () => window.clearTimeout(timer);
  }, [searchText]);

  useEffect(() => {
    const viewport = scroller.current;
    const selectedRow = viewport?.querySelector('[aria-pressed="true"]');
    if (!viewport || !selectedRow) return;
    const bounds = viewport.getBoundingClientRect();
    const row = selectedRow.getBoundingClientRect();
    if (row.bottom > bounds.bottom) viewport.scrollTop += row.bottom - bounds.bottom;
    if (row.top < bounds.top) viewport.scrollTop += row.top - bounds.top;
  }, [currentId]);

  function selectChart(id: number | null) {
    setSelected(id);
    try {
      if (id == null) localStorage.removeItem(activeChartKey);
      else localStorage.setItem(activeChartKey, String(id));
    } catch { /* The chart selection is still applied. */ }
  }

  function showChart(id: number) {
    selectChart(id);
    if (window.matchMedia("(max-width: 860px)").matches) {
      chart.current?.scrollIntoView({ block: "start" });
    }
  }

  async function add(candidate: Candidate) {
    setMutation({ busy: true, message: "", error: false });
    try {
      const asset = await api<Asset>("/watchlist", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(candidate),
      });
      selectChart(asset.id);
      setInput("");
      setQuery("");
      setSearchOpen(false);
      list.reload();
      setMutation({ busy: false, message: `${asset.tradingview_symbol ?? asset.symbol} saved.`, error: false });
    } catch (error) { setMutation({ busy: false, message: errorText(error), error: true }); }
  }

  async function remove(asset: Asset) {
    setMutation({ busy: true, message: "", error: false });
    try {
      await api(`/watchlist/${asset.id}`, { method: "DELETE" });
      if (current?.id === asset.id) {
        const index = assets.findIndex(item => item.id === asset.id);
        selectChart(assets[index + 1]?.id ?? assets[index - 1]?.id ?? null);
      }
      list.reload();
      setMutation({ busy: false, message: `${asset.symbol} removed.`, error: false });
    } catch (error) { setMutation({ busy: false, message: errorText(error), error: true }); }
  }

  async function importFile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file) return;
    setMutation({ busy: true, message: "", error: false });
    try {
      if (file.size > 32_000) throw new Error("Choose a TradingView TXT watchlist under 32 KB.");
      const symbols = (await file.text()).replace(/^\uFEFF/, "").split(/[,\r\n]+/)
        .map(symbol => symbol.trim()).filter(Boolean);
      if (!symbols.length || symbols.length > 100) throw new Error("Choose a list with 1–100 symbols.");
      const result = await api<{ imported: string[]; unresolved: string[] }>("/watchlist/tradingview-import", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ symbols }),
      });
      setMutation({ busy: false, error: false, message: [
        `Imported ${result.imported.length} symbol(s).`, result.unresolved.length
          ? `Unavailable: ${result.unresolved.join(", ")}.` : "",
      ].filter(Boolean).join(" ") });
      if (transfer.current) transfer.current.open = false;
      list.reload();
    } catch (error) { setMutation({ busy: false, message: errorText(error), error: true }); }
  }

  function exportFile() {
    const text = assets.map(asset => asset.tradingview_symbol).filter(Boolean).join(",");
    if (!text) return;
    const href = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    const link = document.createElement("a");
    link.href = href;
    link.download = "argus-watchlist.txt";
    link.click();
    if (transfer.current) transfer.current.open = false;
    window.setTimeout(() => URL.revokeObjectURL(href), 1000);
  }

  return <div className="watch-layout">
    <section className="watch-list" aria-labelledby="watch-symbols-heading">
        <header className="watch-list-head">
          <h2 id="watch-symbols-heading">Symbols</h2>
          <div className="watch-actions">
            {assets.length > 0 && <button className="text-button" type="button" aria-pressed={editing}
              onClick={() => setEditing(value => !value)}>{editing ? "Done" : "Edit"}</button>}
            <details className="watch-transfer" ref={transfer} onBlur={event => {
              if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;
            }} onKeyDown={event => {
              if (event.key === "Escape" && event.currentTarget.open) {
                event.currentTarget.open = false;
                event.currentTarget.querySelector("summary")?.focus();
              }
            }}>
              <summary className="watch-icon" aria-label="Watchlist options" title="Watchlist options">
                <svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
                  <circle cx="3" cy="8" r="1.2" /><circle cx="8" cy="8" r="1.2" /><circle cx="13" cy="8" r="1.2" />
                </svg>
              </summary>
              <form className="transfer-tools" onSubmit={importFile}>
                <label>TradingView TXT file<input type="file" accept=".txt,text/plain" onChange={event => setFile(event.target.files?.[0] ?? null)} /></label>
                <button className="secondary" disabled={!file || mutation.busy}>Import</button>
                <button className="secondary" type="button" disabled={!assets.some(asset => asset.tradingview_symbol)}
                  onClick={exportFile}>Export TXT</button>
              </form>
            </details>
          </div>
        </header>
        <div className="watch-search" onBlur={event => {
          if (!event.currentTarget.contains(event.relatedTarget)) setSearchOpen(false);
        }} onKeyDown={event => { if (event.key === "Escape") setSearchOpen(false); }}>
          <label className="sr-only-label" htmlFor="asset-search"><span>Search symbols</span></label>
          <div className="search-input">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
              <circle cx="10.5" cy="10.5" r="5.5" /><path d="m15 15 4 4" strokeLinecap="round" />
            </svg>
            <input id="asset-search" type="search" value={input} maxLength={80}
              placeholder="Search symbols" autoComplete="off" onFocus={() => setSearchOpen(true)} onChange={event => {
                setInput(event.target.value);
                setSearchOpen(true);
              }} />
          </div>
          {canSearch && <div className="watch-suggestions">
          {(query !== searchText || result.pending) && <State>Searching symbols…</State>}
          {result.error && <State error>{result.error} <button className="text-button" onClick={result.reload}>Retry</button></State>}
          {result.data?.items.length === 0 && <State>No matching symbols.</State>}
          {suggestions.size > 0 && <ul className="watch-results" aria-label="Matching symbols">{[...suggestions].map(([key, item]) => {
            const saved = added.get(key);
            const canSwitch = !!(searchText.includes(":") && saved && item.asset_type === "crypto" && item.exchange &&
              item.tradingview_symbol && item.tradingview_symbol !== saved.tradingview_symbol);
            return <li key={key}>
              <div className="watch-identity"><strong>{item.symbol}</strong><span>{item.name}</span></div>
              <button className="watch-icon watch-add" type="button" disabled={mutation.busy || (!!saved && !canSwitch)}
                aria-label={canSwitch ? `Use ${item.tradingview_symbol}` : saved ? `${item.symbol} added` : `Add ${item.symbol}`}
                onClick={() => void add(item)}>{saved && !canSwitch ? "✓" : "+"}</button>
            </li>;
          })}</ul>}
          </div>}
        </div>
        {mutation.message && <State error={mutation.error}>{mutation.message}</State>}
        {list.pending && <State>Loading watchlist…</State>}
        {list.error && <State error>{list.error} <button className="text-button" onClick={list.reload}>Retry</button></State>}
        {list.data && !assets.length && <State>Search for a symbol to start your watchlist.</State>}
        <ul className="watch-rows" ref={scroller}>{assets.map(asset => <WatchRow key={asset.id} asset={asset}
          selected={currentId === asset.id} editing={editing} busy={mutation.busy}
          onSelect={() => showChart(asset.id)} onRemove={() => void remove(asset)} />)}</ul>
    </section>
    {current && <section className="watch-chart" aria-label={`${current.symbol} chart`} ref={chart}>
      <Widget key={current.tradingview_symbol} kind="chart" symbol={current.tradingview_symbol?.toUpperCase()} tallerChart />
    </section>}
  </div>;
}

type WatchQuote = { price: number; change_pct: number | null; closes: number[]; date: string; source: string; stale: boolean };
const quotePrice = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const smallQuotePrice = new Intl.NumberFormat("en-US", { maximumSignificantDigits: 4 });
const quoteChange = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 2, minimumFractionDigits: 2, signDisplay: "exceptZero" });

function WatchRow({ asset, selected, editing, busy, onSelect, onRemove }: {
  asset: Asset; selected: boolean; editing: boolean; busy: boolean; onSelect: () => void; onRemove: () => void;
}) {
  const row = useRef<HTMLLIElement>(null);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    if (!row.current) return;
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting));
    observer.observe(row.current);
    return () => observer.disconnect();
  }, []);
  const quote = useResource<WatchQuote | null>(visible && asset.tradingview_symbol
    ? `/charts/quote?${new URLSearchParams({ symbol: asset.tradingview_symbol.toUpperCase() })}` : null, 120_000);
  const data = quote.data;
  const change = data?.change_pct;
  const trend = change == null || change === 0 ? "flat" : change > 0 ? "up" : "down";
  const asOf = data ? `${data.source} · Daily prices through ${dateLabel(data.date)}${data.stale || quote.error ? " · Cached" : ""}` : "Daily quote unavailable";

  return <li className="watch-row" ref={row}>
    <button className="watch-row-select" type="button" aria-pressed={selected} onClick={onSelect}>
      <span className="watch-identity"><strong>{asset.symbol}</strong><span>{asset.name}</span></span>
      <span className="watch-quote" data-trend={trend} title={asOf}>
        <span className="watch-numbers">
          <strong>{data ? (data.price >= 1 ? quotePrice : smallQuotePrice).format(data.price) : "—"}</strong>
          <span>{change == null ? "—" : quoteChange.format(change / 100)}</span>
        </span>
        <WatchSparkline closes={data?.closes} />
      </span>
    </button>
    {editing && <button className="watch-icon watch-remove" type="button" aria-label={`Remove ${asset.symbol}`}
      title={`Remove ${asset.symbol}`} disabled={busy} onClick={onRemove}>×</button>}
  </li>;
}

function WatchSparkline({ closes }: { closes?: number[] }) {
  if (!closes || closes.length < 2) return <span aria-hidden="true" />;
  const low = Math.min(...closes);
  const range = Math.max(...closes) - low;
  const points = closes.map((close, index) => `${2 + 58 * index / (closes.length - 1)},${range ? 21 - 18 * (close - low) / range : 12}`);
  return <svg viewBox="0 0 62 24" aria-hidden="true">
    <polyline points={points.join(" ")} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
  </svg>;
}
