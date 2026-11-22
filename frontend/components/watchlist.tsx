"use client";

import { useState, type FormEvent } from "react";
import { api, errorText, type Asset, type Page } from "../lib/api";
import { useResource } from "../lib/use-resource";
import { State } from "./shared";
import Widget from "./widget";

type Candidate = Omit<Asset, "id">;
type Search = { items: Candidate[]; coverage: { stock?: string; crypto?: string } };
const pageSize = 8;

export function WatchlistPanel() {
  const list = useResource<Page<Asset>>("/watchlist?limit=500");
  const [selected, setSelected] = useState<number | null>(null);
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [offset, setOffset] = useState(0);
  const [mutation, setMutation] = useState({ busy: false, message: "", error: false });
  const result = useResource<Search>(query ? `/assets/search?${new URLSearchParams({ q: query })}` : null);
  const assets = list.data?.items ?? [];
  const current = assets.find(asset => asset.id === selected) ?? assets[0];
  const added = new Set(assets.map(asset => `${asset.asset_type}:${asset.canonical_id}`));
  const visible = assets.slice(offset, offset + pageSize);

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = input.trim();
    if (value.length < 2) return;
    if (query === value) result.reload();
    else setQuery(value);
  }

  async function add(candidate: Candidate) {
    setMutation({ busy: true, message: "", error: false });
    try {
      const asset = await api<Asset>("/watchlist", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(candidate),
      });
      setSelected(asset.id);
      setInput("");
      setQuery("");
      list.reload();
      setMutation({ busy: false, message: `${asset.symbol} added.`, error: false });
    } catch (error) { setMutation({ busy: false, message: errorText(error), error: true }); }
  }

  async function remove(asset: Asset) {
    setMutation({ busy: true, message: "", error: false });
    try {
      await api(`/watchlist/${asset.id}`, { method: "DELETE" });
      setSelected(null);
      if (offset && visible.length === 1) setOffset(offset - pageSize);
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
      list.reload();
    } catch (error) { setMutation({ busy: false, message: errorText(error), error: true }); }
  }

  function exportFile() {
    const text = assets.map(asset => asset.tradingview_symbol).filter(Boolean).join(",");
    if (!text) return;
    const href = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    const link = document.createElement("a");
    link.href = href;
    link.download = "markethub-watchlist.txt";
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(href), 1000);
  }

  return <div className="watch-layout">
    <div>
      <section className="panel">
        <div className="panel-head"><h2>Assets</h2></div>
        <div className="watch-search">
          <form className="watch-form" onSubmit={search}>
            <label className="sr-only-label" htmlFor="asset-search"><span>Symbol or company</span></label>
            <div className="search-input">
              <input id="asset-search" type="search" value={input} maxLength={80}
                placeholder="Symbol or company" onChange={event => {
                  setInput(event.target.value);
                  if (!event.target.value) setQuery("");
                }} />
              <button className="primary" disabled={input.trim().length < 2}>Search</button>
            </div>
          </form>
          {result.pending && <State>Searching symbols…</State>}
          {result.error && <State error>{result.error} <button className="text-button" onClick={result.reload}>Retry</button></State>}
          {result.data?.items.length === 0 && <State>No matching symbols in the available directory.</State>}
          {!!result.data?.items.length && <ul className="rows watch-results">{result.data.items.map(item => {
            const key = `${item.asset_type}:${item.canonical_id}`;
            const exists = added.has(key);
            return <li className="data-row" key={key}>
              <div className="row-main"><strong>{item.symbol}</strong><span>{item.name} · {item.exchange ?? "Crypto"}</span></div>
              <button className="secondary" disabled={mutation.busy || exists} aria-label={exists ? `${item.symbol} added` : `Add ${item.symbol}`}
                onClick={() => void add(item)}>{exists ? "Added" : "Add"}</button>
            </li>;
          })}</ul>}
        </div>
        {mutation.message && <State error={mutation.error}>{mutation.message}</State>}
        {list.pending && <State>Loading watchlist…</State>}
        {list.error && <State error>{list.error} <button className="text-button" onClick={list.reload}>Retry</button></State>}
        {list.data && !assets.length && <State>Search for a symbol to start your watchlist.</State>}
        <ul className="rows">{visible.map(asset => <li className={`data-row quote-row ${current?.id === asset.id ? "selected-row" : ""}`} key={asset.id}>
          <button className="asset-select" aria-pressed={current?.id === asset.id} onClick={() => setSelected(asset.id)}>
            <strong>{asset.symbol}</strong><span>{asset.name}</span>
          </button>
          {asset.tradingview_symbol && <Widget kind="mini" symbol={asset.tradingview_symbol} />}
        </li>)}</ul>
        {(offset > 0 || assets.length > offset + pageSize) && <div className="panel-foot">
          <button className="secondary" disabled={!offset} onClick={() => setOffset(offset - pageSize)}>Previous</button>
          <button className="secondary" disabled={assets.length <= offset + pageSize} onClick={() => setOffset(offset + pageSize)}>Next</button>
        </div>}
      </section>
      <details className="panel disclosure transfer-panel">
        <summary>TradingView watchlist files</summary>
        <form className="transfer-tools" onSubmit={importFile}>
          <label>Import a TradingView TXT file<input type="file" accept=".txt,text/plain" onChange={event => setFile(event.target.files?.[0] ?? null)} /></label>
          <button className="secondary" disabled={!file || mutation.busy}>Import</button>
          <button className="secondary" type="button" disabled={!assets.some(asset => asset.tradingview_symbol)}
            onClick={exportFile}>Export TXT</button>
        </form>
      </details>
    </div>
    {current && <section className="panel watch-chart" aria-label="Selected asset chart">
      <div className="panel-head"><div><h2>{current.symbol}</h2><p>{current.name}</p></div>
        <button className="text-button" disabled={mutation.busy} onClick={() => void remove(current)}>Remove asset</button>
      </div>
      <Widget kind="chart" symbol={current.tradingview_symbol} />
    </section>}
  </div>;
}
