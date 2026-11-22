"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, dateLabel, errorText, timeLabel, type Change, type Market, type Outcome,
  type Page, type SearchPage, type Selection, type Snapshot } from "../lib/api";
import { useResource } from "../lib/use-resource";
import { Badge, External, State } from "./shared";
import { useTheme } from "./theme";

export function probability(ppm: number) {
  return `${new Intl.NumberFormat("en", { maximumFractionDigits: 1 }).format(ppm / 10_000)}%`;
}

function delta(change: Change) {
  if (change.change_pp == null) return <span className="missing" title="Insufficient history">—</span>;
  const points = Number(change.change_pp);
  return <span className={points > 0 ? "up" : points < 0 ? "down" : ""}>
    {points > 0 ? "+" : ""}{new Intl.NumberFormat("en", { maximumFractionDigits: 2 }).format(points)} pp
  </span>;
}

export function Markets({ zone }: { zone: string }) {
  const [searchOpen, setSearchOpen] = useState(false);
  const [input, setInput] = useState("");
  const [search, setSearch] = useState({ query: "", page: 1 });
  const [shown, setShown] = useState(6);
  const [view, setView] = useState<"active" | "removed">("active");
  const [history, setHistory] = useState<string | null>(null);
  const [mutation, setMutation] = useState({ id: "", busy: false, message: "", error: false });
  const [removedOffset, setRemovedOffset] = useState(0);
  const [searchedTitles, setSearchedTitles] = useState<Record<string, string>>({});

  const active = useResource<Page<Selection>>("/polymarket/watchlist?limit=20", 30_000);
  const removed = useResource<Page<Selection>>(view === "removed"
    ? `/polymarket/watchlist?active=false&limit=20&offset=${removedOffset}` : null);
  const markets = useResource<Page<Market>>(view === "active" ? "/polymarket/markets?limit=20" : null, 30_000);
  const searchPath = searchOpen && search.query
    ? `/polymarket/search?${new URLSearchParams({ q: search.query, page: String(search.page) })}` : null;
  const results = useResource<SearchPage>(searchPath);
  const followedIds = new Set(active.data?.items.map(row => row.gamma_market_id));
  const byId = new Map(markets.data?.items.map(row => [row.gamma_market_id, row]));
  const list = view === "active" ? active : removed;

  function runSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const query = input.trim();
    if (query.length < 3) {
      setSearch({ query: "", page: 1 });
      return;
    }
    setShown(6);
    if (search.query === query && search.page === 1) results.reload();
    else setSearch({ query, page: 1 });
  }

  async function update(id: string, add: boolean, title?: string) {
    setMutation({ id, busy: true, message: "", error: false });
    try {
      if (add) {
        await api("/polymarket/watchlist", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ gamma_market_id: id }),
        });
        if (title) setSearchedTitles(current => ({ ...current, [id]: title }));
      } else {
        await api(`/polymarket/watchlist/${encodeURIComponent(id)}`, { method: "DELETE" });
        if (history === id) setHistory(null);
      }
      active.reload();
      removed.reload();
      markets.reload();
      setMutation({ id, busy: false, message: add ? "Market added." : "Market removed. History retained.", error: false });
    } catch (error) {
      setMutation({ id, busy: false, message: errorText(error), error: true });
    }
  }

  return <>
    <section className="panel">
      <div className="panel-head">
        <div className="segmented" role="group" aria-label="Market watchlist status">
          <button aria-pressed={view === "active"} onClick={() => { setView("active"); setHistory(null); }}>Active</button>
          <button aria-pressed={view === "removed"} onClick={() => { setView("removed"); setHistory(null); }}>Removed</button>
        </div>
        <button className={searchOpen ? "secondary" : "primary"} aria-expanded={searchOpen}
          onClick={() => setSearchOpen(!searchOpen)}>{searchOpen ? "Close search" : "Search markets"}</button>
      </div>
      {searchOpen && <div className="search-area">
        <form className="search-form" onSubmit={runSearch}>
          <label htmlFor="market-search">Search Polymarket</label>
          <div className="search-input"><input id="market-search" type="search" placeholder="e.g. Federal Reserve"
            minLength={3} maxLength={100} required value={input} onChange={event => setInput(event.target.value)} />
            <button className="primary" disabled={input.trim().length < 3}>Search</button></div>
        </form>
        {results.pending && <State>Searching markets…</State>}
        {results.error && <State error>{results.error} <button className="text-button" onClick={results.reload}>Retry</button></State>}
        {results.data?.items.length === 0 && <State>No open markets found on this page.</State>}
        <ul className="rows">{results.data?.items.slice(0, shown).map(result => {
          const selected = followedIds.has(result.gamma_market_id);
          const adding = mutation.busy && mutation.id === result.gamma_market_id;
          return <li key={result.gamma_market_id} className="data-row">
            <div className="row-main"><strong>{result.question}</strong>
              {result.event_title && result.event_title !== result.question && <span>{result.event_title}</span>}</div>
            <button className="secondary" disabled={mutation.busy || selected || !active.data}
              onClick={() => void update(result.gamma_market_id, true, result.question)}>
              {selected ? "Added" : adding ? "Adding…" : "Add market"}
            </button>
          </li>;
        })}</ul>
        {(search.page > 1 || results.data?.has_more || (results.data?.items.length ?? 0) > shown) && <div className="panel-foot">
          <button className="secondary" disabled={search.page === 1 || results.pending}
            onClick={() => { setShown(6); setSearch({ ...search, page: search.page - 1 }); }}>Previous</button>
          {(results.data?.items.length ?? 0) > shown
            ? <button className="secondary" onClick={() => setShown(shown + 6)}>Show more</button>
            : <button className="secondary" disabled={!results.data?.has_more || results.pending}
              onClick={() => { setShown(6); setSearch({ ...search, page: search.page + 1 }); }}>Next</button>}
        </div>}
      </div>}
      {mutation.message && <State error={mutation.error}>{mutation.message}</State>}
      {list.pending && <State>Loading markets…</State>}
      {list.error && <State error>{list.error} <button className="text-button" onClick={list.reload}>Retry</button></State>}
      {markets.error && view === "active" && <State error>{markets.error} <button className="text-button" onClick={markets.reload}>Retry</button></State>}
      {list.data?.items.length === 0 && <State>{view === "active" ? "Search to add your first market." : "No removed markets."}</State>}
    </section>
    <div className="market-list">{list.data?.items.map(selection => {
      const id = selection.gamma_market_id;
      const market = byId.get(id);
      return <section key={id} className="panel market-card">
        <div className="panel-head">
          <div className="row-main">
            <h2>{market ? <External url={market.source_url}>{market.question}</External> : selection.question || searchedTitles[id] || `Market ${id}`}</h2>
            {market && <span>{[
              market.end_at_utc ? `Closes ${dateLabel(market.end_at_utc, zone)}` : null,
              market.metadata_freshness === "stale" ? "Stale metadata" : null,
              market.volume_24h != null ? `${new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 }).format(Number(market.volume_24h))} volume (24h)` : null,
            ].filter(Boolean).join(" · ")}</span>}
          </div>
          <Badge value={selection.active ? selection.status : "removed"} />
        </div>
        {selection.status === "pending_metadata" && <State>{selection.active ? "Waiting for the next metadata refresh." : "No history was collected."}</State>}
        {market && market.outcomes.length > 0 && <div className="outcome-wrap"><table className="outcomes">
          <thead><tr><th scope="col">Outcome</th><th scope="col">Price</th><th scope="col">24h</th><th scope="col">7d</th></tr></thead>
          <tbody>{market.outcomes.map(outcome => <OutcomeRow key={outcome.id} outcome={outcome} zone={zone} />)}</tbody>
        </table></div>}
        <div className="panel-foot market-actions">
          <button className="text-button" disabled={selection.status === "pending_metadata"} aria-expanded={history === id}
            onClick={() => setHistory(history === id ? null : id)}>{history === id ? "Hide history" : "History"}</button>
          <button className="secondary" disabled={mutation.busy || !active.data}
            onClick={() => void update(id, !selection.active)}>{selection.active ? "Remove market" : "Add market"}</button>
        </div>
        {history === id && <MarketHistory id={id} initial={market?.outcomes ?? []} zone={zone} live={selection.active} />}
      </section>;
    })}</div>
    {view === "removed" && (removedOffset > 0 || removed.data?.next_offset != null) && <div className="panel-foot">
      <button className="secondary" disabled={!removedOffset}
        onClick={() => setRemovedOffset(Math.max(0, removedOffset - 20))}>Previous</button>
      <button className="secondary" disabled={removed.data?.next_offset == null}
        onClick={() => setRemovedOffset(removed.data?.next_offset ?? removedOffset)}>Next</button>
    </div>}
  </>;
}

function OutcomeRow({ outcome, zone }: { outcome: Outcome; zone: string }) {
  return <tr><th scope="row">{outcome.label}
    {outcome.latest && <span className="sample-time">{dateLabel(outcome.latest.sampled_at_utc, zone)} · {timeLabel(outcome.latest.sampled_at_utc, zone)}{outcome.freshness === "stale" ? " · Stale" : ""}</span>}
  </th><td>{outcome.latest ? probability(outcome.latest.probability_ppm) : "—"}</td>
  <td>{delta(outcome.change_24h)}</td><td>{delta(outcome.change_7d)}</td></tr>;
}

type HistoryOutcome = Pick<Outcome, "id" | "label">;

function MarketHistory({ id, initial, zone, live }: { id: string; initial: HistoryOutcome[]; zone: string; live: boolean }) {
  const base = `/polymarket/markets/${encodeURIComponent(id)}/history`;
  const metadata = useResource<{ outcomes: HistoryOutcome[] }>(initial.length ? null : `${base}?limit=1`);
  const options = initial.length ? initial : metadata.data?.outcomes ?? [];
  const [chosen, setChosen] = useState<number>();
  const [range, setRange] = useState<"24h" | "7d">("7d");
  const outcome = options.find(item => item.id === chosen) ?? options[0];
  const history = useResource<Page<Snapshot>>(outcome
    ? `${base}?range=${range}&outcome_id=${outcome.id}&chart_points=200` : null, live ? 60_000 : undefined);

  return <div className="history">
    <div className="history-toolbar">
      <h3>Sampled price history</h3>
      <div className="history-controls">
        {options.length > 1 && <label className="sr-only-label"><span>Outcome</span>
          <select value={outcome?.id || ""} onChange={event => setChosen(Number(event.target.value))}>
            {options.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
          </select></label>}
        <label className="sr-only-label"><span>History range</span>
          <select value={range} onChange={event => setRange(event.target.value as typeof range)}>
            <option value="24h">24 hours</option><option value="7d">7 days</option>
          </select></label>
      </div>
    </div>
    {(history.pending || metadata.pending) && <State>Loading history…</State>}
    {metadata.error && <State error>{metadata.error} <button className="text-button" onClick={metadata.reload}>Retry</button></State>}
    {history.error && <State error>{history.error} <button className="text-button" onClick={history.reload}>Retry</button></State>}
    {metadata.data && !options.length && <State>No outcomes have been collected.</State>}
    {history.data && (history.data.items.length < 2
      ? <State>At least two samples are needed for a chart.</State>
      : <Sparkline points={history.data.items} zone={zone} />)}
  </div>;
}

function Sparkline({ points, zone }: { points: Snapshot[]; zone: string }) {
  const { theme } = useTheme();
  const canvas = useRef<HTMLCanvasElement>(null);
  const first = points[0];
  const last = points[points.length - 1];

  useEffect(() => {
    const element = canvas.current;
    if (!element) return;
    const ctx = element.getContext("2d");
    if (!ctx) return;

    const plot = () => {
      const width = element.clientWidth;
      const height = element.clientHeight;
      const scale = window.devicePixelRatio || 1;
      element.width = Math.floor(width * scale);
      element.height = Math.floor(height * scale);
      ctx.scale(scale, scale);
      const inset = 7;
      const start = Date.parse(first.sampled_at_utc);
      const span = Date.parse(last.sampled_at_utc) - start || 1;
      const gap = Math.max(15 * 60_000, points.length >= 200 ? span / 45 : 0);
      const values = points.map(point => point.probability_ppm);
      const min = Math.min(...values);
      const max = Math.max(...values);
      const padding = Math.max(5000, (max - min) * 0.18);
      const bottom = Math.max(0, min - padding);
      const top = Math.min(1_000_000, max + padding);
      ctx.lineWidth = 1;
      const palette = getComputedStyle(element);
      ctx.strokeStyle = palette.getPropertyValue("--line").trim();
      ctx.beginPath();
      for (const fraction of [0.2, 0.5, 0.8]) {
        ctx.moveTo(inset, height * fraction);
        ctx.lineTo(width - inset, height * fraction);
      }
      ctx.stroke();
      ctx.lineWidth = 2;
      ctx.strokeStyle = palette.getPropertyValue("--accent").trim();
      ctx.fillStyle = ctx.strokeStyle;
      ctx.beginPath();
      let prior = start - gap - 1;
      for (const point of points) {
        const at = Date.parse(point.sampled_at_utc);
        const x = inset + (at - start) / span * (width - 2 * inset);
        const y = height - inset - (point.probability_ppm - bottom) / (top - bottom) * (height - 2 * inset);
        if (at - prior > gap) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
        ctx.fillRect(x - 1, y - 1, 2, 2);
        prior = at;
      }
      ctx.stroke();
    };
    plot();
    const observer = new ResizeObserver(plot);
    observer.observe(element);
    return () => observer.disconnect();
  }, [points, first, last, theme]);

  const at = (value: string) => `${dateLabel(value, zone)} · ${timeLabel(value, zone)}`;
  return <figure className="sparkline">
    <canvas ref={canvas} role="img" aria-label={`Sampled price from ${probability(first.probability_ppm)} to ${probability(last.probability_ppm)}`} />
    <figcaption><span>{at(first.sampled_at_utc)} · {probability(first.probability_ppm)}</span>
      <span>{at(last.sampled_at_utc)} · {probability(last.probability_ppm)}</span></figcaption>
  </figure>;
}
