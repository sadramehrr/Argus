"use client";

import { useEffect, useState } from "react";
import { dateLabel, dayInZone, type Asset, type CalendarEvent, type Overview, type Page } from "../lib/api";
import { useResource } from "../lib/use-resource";
import { CalendarAgenda, EventList, State } from "./shared";
import { Markets } from "./markets";
import { NewsPanel, NoticeRows } from "./news";
import { MarketBoard } from "./market-board";
import { HeatmapPanel } from "./heatmap";
import { CryptoPanel } from "./crypto";
import { EtfPanel } from "./etf";
import { ThemeToggle } from "./theme";
import { WatchlistPanel } from "./watchlist";
import Widget from "./widget";

const tabs = {
  overview: "Overview",
  crypto: "Crypto",
  etf: "ETF",
  calendar: "Calendar",
  watchlist: "Watchlist",
  polymarket: "Polymarket",
  heatmap: "Heatmap",
  news: "News",
} as const;

type Tab = keyof typeof tabs;

function getTab(): Tab {
  const hash = window.location.hash.slice(1);
  return Object.hasOwn(tabs, hash) ? hash as Tab : "overview";
}

export default function Dashboard() {
  const [tab, setTab] = useState<Tab>("overview");
  const [headerHidden, setHeaderHidden] = useState(false);
  const overview = useResource<Overview>("/overview", 60_000);
  const zone = overview.data?.timezone ?? "Europe/Berlin";

  useEffect(() => {
    const update = () => setTab(getTab());
    update();
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);

  useEffect(() => {
    let previous = Math.max(0, window.scrollY);
    let hidden = false;

    function updateHeader() {
      const current = Math.max(0, window.scrollY);
      if (current <= 12 || Math.abs(current - previous) >= 8) {
        const next = current > 12 && current > previous;
        previous = current;
        if (hidden !== next) {
          hidden = next;
          setHeaderHidden(next);
        }
      }
    }

    window.addEventListener("scroll", updateHeader, { passive: true });
    return () => window.removeEventListener("scroll", updateHeader);
  }, []);

  return <div className="site">
    <a className="skip-link" href="#content" onClick={event => {
      event.preventDefault();
      document.getElementById("content")?.focus();
    }}>Skip to content</a>
    <header className="topbar" data-hidden={headerHidden || undefined}>
      <div className="shell header-inner">
        <a className="brand" href="#overview" aria-label="Argus Overview">
          <span className="mark" aria-hidden="true" />Argus
        </a>
        <nav className="tabs" aria-label="Dashboard">
          {(Object.keys(tabs) as Tab[]).map(key =>
            <a key={key} href={`#${key}`} aria-current={tab === key ? "page" : undefined}>{tabs[key]}</a>
          )}
        </nav>
        <div className="header-theme"><ThemeToggle /></div>
      </div>
    </header>
    <main className="shell main" id="content" tabIndex={-1}>
      <div className="page-title"><h1>{tab === "overview" ? "Market overview" : tabs[tab]}</h1>
        {tab === "calendar" && <time className="calendar-today" dateTime={dayInZone(new Date(), zone)}>
          {new Intl.DateTimeFormat("en-GB", { dateStyle: "full", timeZone: zone }).format(new Date())}
        </time>}
      </div>
      {tab === "overview" && <OverviewPanel resource={overview} zone={zone} />}
      {tab === "crypto" && <CryptoPanel zone={zone} />}
      {tab === "etf" && <EtfPanel />}
      {tab === "calendar" && <CalendarPanel zone={zone} />}
      {tab === "watchlist" && <WatchlistPanel />}
      {tab === "polymarket" && <Markets zone={zone} />}
      {tab === "heatmap" && <HeatmapPanel zone={zone} />}
      {tab === "news" && <NewsPanel zone={zone} />}
    </main>
  </div>;
}

function OverviewPanel({ resource, zone }: { resource: ReturnType<typeof useResource<Overview>>; zone: string }) {
  return <>
    <MarketBoard zone={zone} />
    {resource.error && <State error>{resource.error} <button className="text-button" onClick={resource.reload}>Retry</button></State>}
    {resource.data && <>
      <section className="panel" aria-labelledby="weekly">
        <div className="panel-head"><div><h2 id="weekly">This week</h2><p>Week of {dateLabel(resource.data.week_start)}</p></div><a href="#calendar">Calendar</a></div>
        <EventList items={resource.data.events.slice(0, 5)} timezone={zone} />
      </section>
      {!!resource.data.alerts.items.length && <section className="panel">
        <div className="panel-head"><h2>New alerts</h2><a href="#news">News &amp; Alerts</a></div>
        <NoticeRows items={resource.data.alerts.items} zone={zone} />
      </section>}
    </>}
  </>;
}

function CalendarPanel({ zone }: { zone: string }) {
  const [filters, setFilters] = useState({ type: "", start: "", end: "", asset: "", only: false });
  const [offset, setOffset] = useState(0);
  const [widget, setWidget] = useState(false);
  const assets = useResource<Page<Asset>>("/watchlist?limit=500");
  const params = new URLSearchParams({ offset: String(offset), limit: "30", important: "true" });
  if (filters.type) params.set("types", filters.type);
  if (filters.start) params.set("start", filters.start);
  if (filters.end) params.set("end", filters.end);
  if (filters.asset) params.set("watchlist_item_id", filters.asset);
  if (filters.only) params.set("watchlist_only", "true");
  const invalidRange = filters.start && filters.end && filters.start > filters.end;
  const events = useResource<Page<CalendarEvent> & { timezone: string; delayed?: string[] }>(invalidRange ? null : `/calendar?${params}`, 60_000);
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
          if (event.target.value === "macro" || event.target.value === "ipo") update("asset", "");
        }}>
          <option value="">All types</option><option value="earnings">Earnings</option>
          <option value="macro">Macro</option><option value="ipo">IPO</option><option value="unlocks">Token unlocks</option>
          <option value="protocol">Protocol events</option>
        </select></label>
        <label>Asset<select value={filters.asset} disabled={filters.type === "macro" || filters.type === "ipo"}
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
      {!!events.data?.delayed?.length && <State>Some scheduled events may be missing or delayed.</State>}
      {events.data && <CalendarAgenda items={events.data.items} timezone={events.data.timezone ?? zone} />}
      {(offset > 0 || events.data?.next_offset != null) && <div className="panel-foot">
        <button type="button" className="secondary" disabled={!offset} onClick={() => setOffset(Math.max(0, offset - 30))}>Previous</button>
        <button type="button" className="secondary" disabled={events.data?.next_offset == null}
          onClick={() => setOffset(events.data?.next_offset ?? offset)}>Next</button>
      </div>}
    </section>
    <details className="panel disclosure" onToggle={event => setWidget(event.currentTarget.open)}>
      <summary>Economic calendar</summary>
      {widget && <Widget kind="calendar" />}
    </details>
  </>;
}
