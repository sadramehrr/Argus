"use client";

import { useEffect, useState, type FormEvent } from "react";
import { api, dateLabel, errorText, timeLabel, type Asset, type CalendarEvent,
  type Market, type Notice, type Overview, type Page } from "../lib/api";
import { useResource } from "../lib/use-resource";
import { Badge, EventList, External, State } from "./shared";
import { Markets, probability } from "./markets";
import Widget from "./widget";

const tabs = {
  overview: "Overview",
  calendar: "Calendar",
  watchlist: "Watchlist",
  polymarket: "Polymarket",
  news: "News & Alerts",
} as const;

type Tab = keyof typeof tabs;

function getTab(): Tab {
  const hash = window.location.hash.slice(1);
  return Object.hasOwn(tabs, hash) ? hash as Tab : "overview";
}

export default function Dashboard() {
  const [tab, setTab] = useState<Tab>("overview");
  const overview = useResource<Overview>("/overview", 60_000);
  const zone = overview.data?.timezone ?? "Europe/Berlin";

  useEffect(() => {
    const update = () => setTab(getTab());
    update();
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);

  return <div className="site">
    <a className="skip-link" href="#content" onClick={event => {
      event.preventDefault();
      document.getElementById("content")?.focus();
    }}>Skip to content</a>
    <header className="topbar">
      <div className="shell masthead">
        <a className="brand" href="#overview" aria-label="MarketHub Overview"><span className="mark" aria-hidden="true"><i /><i /><i /></span>MarketHub</a>
        <span className="zone">{zone.replaceAll("_", " ")}</span>
      </div>
    </header>
    <nav className="shell tabs" aria-label="Dashboard">
      {(Object.keys(tabs) as Tab[]).map(key =>
        <a key={key} href={`#${key}`} aria-current={tab === key ? "page" : undefined}>{tabs[key]}</a>
      )}
    </nav>
    <main className="shell main" id="content" tabIndex={-1}>
      <div className="page-title"><h1>{tabs[tab]}</h1></div>
      {tab === "overview" && <OverviewPanel resource={overview} zone={zone} />}
      {tab === "calendar" && <CalendarPanel zone={zone} />}
      {tab === "watchlist" && <WatchlistPanel />}
      {tab === "polymarket" && <Markets zone={zone} />}
      {tab === "news" && <NewsPanel zone={zone} />}
    </main>
  </div>;
}

function OverviewPanel({ resource, zone }: { resource: ReturnType<typeof useResource<Overview>>; zone: string }) {
  const markets = useResource<Page<Market>>("/polymarket/markets?limit=3", 60_000);
  const [widget, setWidget] = useState(false);
  const sources = resource.data?.sources ?? [];
  const fresh = sources.filter(row => row.freshness === "fresh").length;
  return <>
    {resource.error && <State error>{resource.error} <button className="text-button" onClick={resource.reload}>Retry</button></State>}
    {resource.pending && <State>Loading overview…</State>}
    {resource.data && <>
      <div className="summary">
        <div><span>Events this week</span><strong>{resource.data.events.length}{resource.data.events.length === 100 ? "+" : ""}</strong></div>
        <div><span>Watched assets</span><strong>{resource.data.watchlist_counts.stock + resource.data.watchlist_counts.crypto}</strong></div>
        <div><span>Current data sources</span><strong>{fresh}<small> / {sources.length}</small></strong></div>
      </div>
      <div className="overview-grid">
        <section className="panel" aria-labelledby="weekly">
          <div className="panel-head"><div><h2 id="weekly">This week</h2><p>Week of {dateLabel(resource.data.week_start)}</p></div><a href="#calendar">Full calendar</a></div>
          <EventList items={resource.data.events.slice(0, 6)} timezone={zone} />
        </section>
        <section className="panel" aria-labelledby="followed">
          <div className="panel-head"><h2 id="followed">Polymarket</h2><a href="#polymarket">Watchlist</a></div>
          {markets.pending && <State>Loading markets…</State>}
          {markets.error && <State error>{markets.error}</State>}
          {markets.data?.items.length === 0 && <State>No collected markets yet.</State>}
          <ul className="rows">{markets.data?.items.map(market => {
            const outcome = market.outcomes.find(item => item.label.toLowerCase() === "yes") || market.outcomes[0];
            return <li key={market.gamma_market_id} className="data-row">
              <div className="row-main"><strong><External url={market.source_url}>{market.question}</External></strong>
                {outcome?.freshness === "stale" && <span>Stale price</span>}</div>
              <strong className="numeric">{outcome?.latest ? probability(outcome.latest.probability_ppm) : "—"}</strong>
            </li>;
          })}</ul>
        </section>
      </div>
      <details className="panel disclosure">
        <summary>Data sources <span>{fresh} current</span></summary>
        <ul className="rows">{sources.map(source => <li className="data-row" key={source.job}>
          <div className="row-main"><strong>{source.job.replaceAll("_", " ")}</strong>
            {source.last_success_at_utc && <span>{dateLabel(source.last_success_at_utc, zone)} · {timeLabel(source.last_success_at_utc, zone)}</span>}
            {source.error && <span>{source.error.replaceAll("_", " ")}</span>}
          </div><Badge value={source.freshness} />
        </li>)}</ul>
      </details>
      <details className="panel disclosure" onToggle={event => setWidget(event.currentTarget.open)}>
        <summary>Market overview <span>TradingView</span></summary>
        {widget && <Widget kind="overview" />}
      </details>
    </>}
  </>;
}

function CalendarPanel({ zone }: { zone: string }) {
  const [filters, setFilters] = useState({ type: "", start: "", end: "", asset: "", only: false });
  const [offset, setOffset] = useState(0);
  const [widget, setWidget] = useState(false);
  const assets = useResource<Page<Asset>>("/watchlist?limit=500");
  const params = new URLSearchParams({ offset: String(offset), limit: "30" });
  if (filters.type) params.set("types", filters.type);
  if (filters.start) params.set("start", filters.start);
  if (filters.end) params.set("end", filters.end);
  if (filters.asset) params.set("watchlist_item_id", filters.asset);
  if (filters.only) params.set("watchlist_only", "true");
  const invalidRange = filters.start && filters.end && filters.start > filters.end;
  const events = useResource<Page<CalendarEvent> & { timezone: string }>(invalidRange ? null : `/calendar?${params}`);
  function update<K extends keyof typeof filters>(key: K, value: typeof filters[K]) {
    setFilters(current => ({ ...current, [key]: value }));
    setOffset(0);
  }
  return <>
    <section className="panel">
      <div className="filters">
        <label>Event type<select value={filters.type} onChange={event => {
          update("type", event.target.value);
          if (event.target.value === "macro") update("asset", "");
        }}>
          <option value="">All types</option><option value="earnings">Earnings</option>
          <option value="macro">Macro</option><option value="unlocks">Token unlocks</option>
        </select></label>
        <label>Asset<select value={filters.asset} disabled={filters.type === "macro"}
          onChange={event => update("asset", event.target.value)}>
          <option value="">All assets</option>{assets.data?.items.map(asset =>
            <option key={asset.id} value={asset.id}>{asset.symbol} · {asset.canonical_id}</option>
          )}
        </select></label>
        <label>From<input type="date" value={filters.start} onChange={event => update("start", event.target.value)} /></label>
        <label>To<input type="date" value={filters.end} onChange={event => update("end", event.target.value)} /></label>
        <label className="checkbox"><input type="checkbox" checked={filters.only} onChange={event => update("only", event.target.checked)} /> Watched assets</label>
      </div>
      {invalidRange && <State error>Start date must be on or before end date.</State>}
      {assets.error && <State error>Asset filter: {assets.error}</State>}
      {events.pending && <State>Loading events…</State>}
      {events.error && <State error>{events.error} <button className="text-button" onClick={events.reload}>Retry</button></State>}
      {events.data && <EventList items={events.data.items} timezone={events.data.timezone ?? zone} />}
      {(offset > 0 || events.data?.next_offset != null) && <div className="panel-foot">
        <button type="button" className="secondary" disabled={!offset} onClick={() => setOffset(Math.max(0, offset - 30))}>Previous</button>
        <button type="button" className="secondary" disabled={events.data?.next_offset == null}
          onClick={() => setOffset(events.data?.next_offset ?? offset)}>Next</button>
      </div>}
    </section>
    <details className="panel disclosure" onToggle={event => setWidget(event.currentTarget.open)}>
      <summary>Economic calendar <span>TradingView</span></summary>
      {widget && <Widget kind="calendar" />}
    </details>
  </>;
}

function WatchlistPanel() {
  const list = useResource<Page<Asset>>("/watchlist?limit=500");
  const [kind, setKind] = useState<"" | Asset["asset_type"]>("");
  const [selected, setSelected] = useState<number | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [mutation, setMutation] = useState({ busy: false, message: "", error: false });
  const visible = list.data?.items.filter(item => !kind || item.asset_type === kind) ?? [];
  const current = visible.find(asset => asset.id === selected);

  async function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const value = (name: string) => String(data.get(name) ?? "").trim();
    setMutation({ busy: true, message: "", error: false });
    try {
      const asset = await api<Asset>("/watchlist", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ asset_type: value("type"), symbol: value("symbol"),
          canonical_id: value("canonical"), name: value("name"), tradingview_symbol: value("chart") || null }),
      });
      form.reset();
      setFormOpen(false);
      setKind("");
      list.reload();
      setMutation({ busy: false, message: `${asset.symbol} added.`, error: false });
    } catch (error) { setMutation({ busy: false, message: errorText(error), error: true }); }
  }

  async function remove(asset: Asset) {
    setMutation({ busy: true, message: "", error: false });
    try {
      await api(`/watchlist/${asset.id}`, { method: "DELETE" });
      setSelected(null);
      list.reload();
      setMutation({ busy: false, message: `${asset.symbol} removed.`, error: false });
    } catch (error) { setMutation({ busy: false, message: errorText(error), error: true }); }
  }

  return <>
    <section className="panel">
      <div className="panel-head"><label className="inline-label">Assets<select value={kind}
        onChange={event => { setKind(event.target.value as typeof kind); setSelected(null); }}>
        <option value="">All assets</option><option value="stock">Stocks</option><option value="crypto">Crypto</option>
      </select></label>
      <button className="secondary" aria-expanded={formOpen} onClick={() => setFormOpen(!formOpen)}>{formOpen ? "Close" : "Add asset"}</button></div>
      {formOpen && <form className="filters asset-form" onSubmit={add}>
        <label>Asset type<select name="type"><option value="stock">Stock</option><option value="crypto">Crypto</option></select></label>
        <label>Symbol<input name="symbol" required maxLength={30} /></label>
        <label>Canonical ID<input name="canonical" placeholder="NASDAQ:AAPL" required maxLength={120} /></label>
        <label>Name<input name="name" required maxLength={160} /></label>
        <label>TradingView symbol<input name="chart" placeholder="Optional" maxLength={120} /></label>
        <button className="primary" disabled={mutation.busy}>Save asset</button>
      </form>}
      {mutation.message && <State error={mutation.error}>{mutation.message}</State>}
      {list.pending && <State>Loading watchlist…</State>}
      {list.error && <State error>{list.error} <button className="text-button" onClick={list.reload}>Retry</button></State>}
      {list.data && !visible.length && <State>No assets in this view.</State>}
      <ul className="rows">{visible.map(asset => <li key={asset.id} className={`data-row ${current?.id === asset.id ? "selected-row" : ""}`}>
        <div className="row-main"><strong>{asset.symbol} <span className="asset-name">{asset.name}</span></strong><span>{asset.canonical_id}</span></div>
        <button className="secondary" aria-pressed={selected === asset.id}
          onClick={() => setSelected(selected === asset.id ? null : asset.id)}>{selected === asset.id ? "Hide chart" : "View chart"}</button>
      </li>)}</ul>
    </section>
    {current && <section className="panel"><div className="panel-head"><h2>{current.symbol}</h2>
      <button className="text-button" disabled={mutation.busy} onClick={() => void remove(current)}>Remove asset</button>
    </div><Widget kind="chart" symbol={current.tradingview_symbol} /></section>}
  </>;
}

const noticeSections = [
  { name: "News", path: "/news" },
  { name: "Alerts", path: "/alerts" },
  { name: "Security incidents", path: "/security-incidents" },
];

function NoticePanel({ name, path, zone }: { name: string; path: string; zone: string }) {
  const resource = useResource<Page<Notice>>(path);
  return <section className="panel">
    <div className="panel-head"><h2>{name}</h2></div>
    {resource.pending && <State>Loading…</State>}
    {resource.error && <State error>{resource.error} <button className="text-button" onClick={resource.reload}>Retry</button></State>}
    {resource.data?.items.length === 0 && <State>{resource.data.coverage === "not_collected" ? "Collection starts in Phase 4." : "Nothing to show."}</State>}
    <ul className="rows">{resource.data?.items.map(item => {
      const at = item.published_at_utc || item.created_at_utc;
      return <li className="data-row" key={item.id}><div className="row-main">
        <strong><External url={item.source_url}>{item.title}</External></strong>
        {at && <span>{dateLabel(at, zone)} · {timeLabel(at, zone)}</span>}</div>
        {item.status && <Badge value={item.status} />}
      </li>;
    })}</ul>
  </section>;
}

function NewsPanel({ zone }: { zone: string }) {
  return <div className="notice-grid">{noticeSections.map(item => <NoticePanel key={item.path} {...item} zone={zone} />)}</div>;
}
