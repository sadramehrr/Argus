"use client";

import { useEffect, useState } from "react";
import { dateLabel, dayInZone, timeLabel, type Asset, type CalendarEvent, type Overview, type Page } from "../lib/api";
import { useResource } from "../lib/use-resource";
import { Badge, EventList, State } from "./shared";
import { Markets } from "./markets";
import { NewsPanel, NoticeRows } from "./news";
import { MarketBoard } from "./market-board";
import { HeatmapPanel } from "./heatmap";
import { ThemeToggle } from "./theme";
import { WatchlistPanel } from "./watchlist";
import Widget from "./widget";

const tabs = {
  overview: "Overview",
  calendar: "Calendar",
  watchlist: "Watchlist",
  polymarket: "Polymarket",
  heatmap: "Heatmap",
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
        <div className="mast-actions"><span className="zone">{zone.replaceAll("_", " ")}</span><ThemeToggle /></div>
      </div>
    </header>
    <nav className="shell tabs" aria-label="Dashboard">
      {(Object.keys(tabs) as Tab[]).map(key =>
        <a key={key} href={`#${key}`} aria-current={tab === key ? "page" : undefined}>{tabs[key]}</a>
      )}
    </nav>
    <main className="shell main" id="content" tabIndex={-1}>
      <div className="page-title"><h1>{tab === "overview" ? "Market overview" : tabs[tab]}</h1>
        {tab === "calendar" && <time className="calendar-today" dateTime={dayInZone(new Date(), zone)}>
          {new Intl.DateTimeFormat("en-GB", { dateStyle: "full", timeZone: zone }).format(new Date())}
        </time>}
      </div>
      {tab === "overview" && <OverviewPanel resource={overview} zone={zone} />}
      {tab === "calendar" && <CalendarPanel zone={zone} />}
      {tab === "watchlist" && <WatchlistPanel />}
      {tab === "polymarket" && <Markets zone={zone} />}
      {tab === "heatmap" && <HeatmapPanel />}
      {tab === "news" && <NewsPanel zone={zone} />}
    </main>
  </div>;
}

function OverviewPanel({ resource, zone }: { resource: ReturnType<typeof useResource<Overview>>; zone: string }) {
  const sources = resource.data?.sources ?? [];
  return <>
    <MarketBoard />
    <section className="overview-markets" aria-labelledby="overview-polymarket">
      <div className="section-heading"><h2 id="overview-polymarket">Polymarket</h2><a href="#polymarket">Open watchlist</a></div>
      <Markets zone={zone} />
    </section>
    {resource.error && <State error>{resource.error} <button className="text-button" onClick={resource.reload}>Retry</button></State>}
    {resource.data && <>
      <div className="overview-grid feed-grid">
        <section className="panel" aria-labelledby="weekly">
          <div className="panel-head"><div><h2 id="weekly">This week</h2><p>Week of {dateLabel(resource.data.week_start)}</p></div><a href="#calendar">Calendar</a></div>
          <EventList items={resource.data.events.slice(0, 5)} timezone={zone} />
        </section>
        <section className="panel">
          <div className="panel-head"><h2>Market headlines</h2><a href="#news">All news</a></div>
          {resource.data.news.items.length
            ? <NoticeRows items={resource.data.news.items.slice(0, 5)} zone={zone} />
            : <State>Headlines appear after the news collector runs.</State>}
        </section>
      </div>
      {!!resource.data.alerts.items.length && <section className="panel">
        <div className="panel-head"><h2>New alerts</h2><a href="#news">News &amp; Alerts</a></div>
        <NoticeRows items={resource.data.alerts.items} zone={zone} />
      </section>}
      <details className="panel disclosure">
        <summary>Source status</summary>
        <ul className="rows">{sources.map(source => <li className="data-row" key={source.job}>
          <div className="row-main"><strong>{source.job.replaceAll("_", " ")}</strong>
            {source.last_success_at_utc && <span>{dateLabel(source.last_success_at_utc, zone)} · {timeLabel(source.last_success_at_utc, zone)}</span>}
            {source.error && <span>{source.error.replaceAll("_", " ")}</span>}
          </div><Badge value={source.freshness} />
        </li>)}</ul>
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
  if (!filters.start && !filters.end) {
    const today = Date.now();
    params.set("start", dayInZone(new Date(today - 7 * 86_400_000), zone));
    params.set("end", dayInZone(new Date(today + 30 * 86_400_000), zone));
  }
  if (filters.asset) params.set("watchlist_item_id", filters.asset);
  if (filters.only) params.set("watchlist_only", "true");
  const invalidRange = filters.start && filters.end && filters.start > filters.end;
  const events = useResource<Page<CalendarEvent> & { timezone: string }>(invalidRange ? null : `/calendar?${params}`, 30_000);
  function update<K extends keyof typeof filters>(key: K, value: typeof filters[K]) {
    setFilters(current => ({ ...current, [key]: value }));
    setOffset(0);
  }
  return <>
    <section className="panel">
      <details className="disclosure calendar-filters">
        <summary>Filters{(filters.type || filters.asset || filters.start || filters.end || filters.only) && <span>Active</span>}</summary>
        <div className="filters">
        <label>Event type<select value={filters.type} onChange={event => {
          update("type", event.target.value);
          if (event.target.value === "macro") update("asset", "");
        }}>
          <option value="">All types</option><option value="earnings">Earnings</option>
          <option value="macro">Macro</option><option value="unlocks">Token unlocks</option>
          <option value="protocol">Protocol events</option>
          <option value="news">Watchlist news</option>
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
      </details>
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
