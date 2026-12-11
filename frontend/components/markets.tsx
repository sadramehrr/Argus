"use client";

import { useEffect, useRef, useState } from "react";
import { api, dateLabel, errorText, timeLabel, type Outcome, type Page, type SearchPage,
  type Selection, type Snapshot } from "../lib/api";
import { MARKET_REFRESH_MS, useResource } from "../lib/use-resource";
import { PolymarketPrices, type PredictionEvent } from "./polymarket-prices";
import { External, State } from "./shared";
import { useTheme } from "./theme";

export function probability(ppm: number) {
  return `${new Intl.NumberFormat("en", { maximumFractionDigits: 1 }).format(ppm / 10_000)}%`;
}

const sections = {
  rates: "Interest rates",
  earnings: "Earnings",
  inflation: "Inflation",
  following: "Following",
} as const;
type Section = keyof typeof sections;
const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 1 });

export function Markets({ zone }: { zone: string }) {
  const [section, setSection] = useState<Section>("rates");
  const [eventId, setEventId] = useState<string>();
  const [previewId, setPreviewId] = useState<string>();
  const [target, setTarget] = useState<string>();
  const [savedHistory, setSavedHistory] = useState(false);
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [followedTitles, setFollowedTitles] = useState<Record<string, string>>({});
  const [mutation, setMutation] = useState({ busy: false, message: "", error: false });
  const searchInput = useRef<HTMLInputElement>(null);
  const marketList = useRef<HTMLUListElement>(null);

  const isCatalog = section !== "following";
  const catalog = useResource<Page<PredictionEvent>>(isCatalog ? `/polymarket/events?category=${section}` : null, 30_000);
  const following = useResource<Page<Selection>>("/polymarket/watchlist?limit=20", 30_000);
  const searchText = input.trim();
  const searching = searchText.length >= 3;
  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(searchText), 250);
    return () => window.clearTimeout(timer);
  }, [searchText]);
  useEffect(() => {
    if (marketList.current) marketList.current.scrollTop = 0;
  }, [query, page, section]);
  const search = useResource<SearchPage>(searching && query === searchText
    ? `/polymarket/search?${new URLSearchParams({ q: query, page: String(page) })}` : null, 30_000);
  const catalogEvents = catalog.data?.items ?? [];
  const chosenEvent = catalogEvents.find(event => event.id === eventId) ?? catalogEvents[0];
  const now = Date.now();
  const saved = (following.data?.items ?? []).filter(item => !item.end_at_utc || !(Date.parse(item.end_at_utc) <= now));
  const savedMarket = saved.find(item => item.gamma_market_id === eventId) ?? saved[0];
  const selectedPreview = previewId ?? (section === "following" ? savedMarket?.gamma_market_id : undefined);
  const preview = useResource<PredictionEvent | null>(selectedPreview ? `/polymarket/preview/${selectedPreview}` : null, 30_000);
  const event = selectedPreview ? preview.data : isCatalog ? chosenEvent : undefined;
  const market = event?.markets.find(item => item.id === target) ?? event?.markets.reduce((best, item) => {
    const chance = (row: typeof item) => row.outcomes.find(outcome => outcome.label.toLowerCase() === "yes")?.price ?? -1;
    return chance(item) > chance(best) ? item : best;
  });
  const followed = new Set(following.data?.items.map(item => item.gamma_market_id));
  const marketId = market?.id ?? selectedPreview;
  const listing = searching ? search : isCatalog ? catalog : following;

  function chooseSection(next: Section) {
    setSection(next);
    setEventId(undefined);
    setPreviewId(undefined);
    setTarget(undefined);
    setSavedHistory(false);
    setInput("");
    setMutation({ busy: false, message: "", error: false });
  }

  function choose(id: string | undefined, searchResult = false) {
    setPreviewId(searchResult ? id : undefined);
    if (!searchResult) setEventId(id);
    setTarget(undefined);
    setSavedHistory(false);
  }

  function changeSearch(value: string) {
    setInput(value);
    setPage(1);
    setPreviewId(undefined);
    setSavedHistory(false);
  }

  async function update(id: string, add: boolean) {
    setMutation({ busy: true, message: "", error: false });
    try {
      if (add) {
        await api("/polymarket/watchlist", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ gamma_market_id: id }) });
        const title = market?.question;
        if (title) setFollowedTitles(current => ({ ...current, [id]: title }));
        if (searching) {
          chooseSection("following");
          choose(id);
        }
      } else {
        await api(`/polymarket/watchlist/${id}`, { method: "DELETE" });
        if (section === "following" && !previewId) choose(undefined);
      }
      following.reload();
      setMutation({ busy: false, message: add ? "Market followed." : "Market unfollowed.", error: false });
    } catch (error) {
      setMutation({ busy: false, message: errorText(error), error: true });
    }
  }

  const listRows = searching
    ? search.data?.items.map(item => ({ id: item.gamma_market_id, title: item.question, date: item.end_at_utc,
      eventTitle: item.event_title !== item.question ? item.event_title : null }))
    : isCatalog ? catalogEvents.map(item => ({ id: item.id, title: item.title, date: item.end, eventTitle: null }))
    : saved.map(item => ({ id: item.gamma_market_id, title: item.question ?? followedTitles[item.gamma_market_id]
      ?? (selectedPreview === item.gamma_market_id ? event?.title : null) ?? `Market ${item.gamma_market_id}`, date: null, eventTitle: null }));
  const selectedRow = searching || !isCatalog ? selectedPreview : previewId ? undefined : chosenEvent?.id;
  const title = event?.title ?? (marketId ? listRows?.find(row => row.id === marketId)?.title ?? followedTitles[marketId] : null);

  return <>
    <div className="prediction-toolbar">
      <div className="segmented" role="group" aria-label="Polymarket categories">
        {(Object.keys(sections) as Section[]).map(key => <button key={key} type="button" disabled={mutation.busy}
          aria-pressed={key === section} onClick={() => chooseSection(key)}>{sections[key]}</button>)}
      </div>
    </div>
    <div className="prediction-layout">
      <section className="prediction-detail" aria-label="Selected market">
        {preview.pending && <State>Loading market…</State>}
        {preview.error && <State error>{preview.error} <button className="text-button" onClick={preview.reload}>Retry</button></State>}
        {(title || marketId) &&
          <header className="prediction-heading">
            <div>
              <div className="prediction-title">
                {title && <h2>{title}</h2>}
                {marketId && <button type="button" className="secondary" disabled={!following.data || mutation.busy || preview.pending}
                  onClick={() => void update(marketId, !followed.has(marketId))}>
                  {followed.has(marketId) ? "Unfollow market" : "Follow market"}
                </button>}
              </div>
              {event && <p>{[event.end ? `Ends ${dateLabel(event.end, zone)}` : "",
                event.volume != null && Number.isFinite(Number(event.volume)) ? `${dollars.format(Number(event.volume))} volume` : ""].filter(Boolean).join(" · ")}</p>}
            </div>
            {event?.url && <External url={event.url}>View on Polymarket ↗</External>}
          </header>
        }
        {event && <PolymarketPrices key={event.id + ":" + (selectedPreview ?? "")} markets={event.markets} zone={zone}
          marketId={target} onPick={id => setTarget(current => current === id ? undefined : id)} />}
        {selectedPreview && preview.data === null && <State>This market is no longer open.</State>}
        {marketId && <>
          {(followed.has(marketId) || section === "following") && <div className="prediction-actions">
              <button type="button" className="text-button" aria-expanded={savedHistory}
                onClick={() => setSavedHistory(value => !value)}>{savedHistory ? "Hide saved history" : "Saved history"}</button>
          </div>}
          {savedHistory && <MarketHistory key={marketId} id={marketId} initial={[]} zone={zone} live={followed.has(marketId)} />}
        </>}
        {mutation.message && <State error={mutation.error}>{mutation.message}</State>}
      </section>
      <aside className="prediction-directory" aria-label="Polymarket markets">
        <div className="prediction-search" role="search">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
            <circle cx="10.5" cy="10.5" r="5.5" /><path d="m15 15 4 4" strokeLinecap="round" />
          </svg>
          <input ref={searchInput} type="search" aria-label="Search Polymarket" placeholder="Search all Polymarket markets"
            value={input} maxLength={100} onChange={event => changeSearch(event.target.value)}
            onKeyDown={event => { if (event.key === "Escape" && input) changeSearch(""); }} />
          {input && <button type="button" aria-label="Clear market search" onClick={() => { changeSearch(""); searchInput.current?.focus(); }}>×</button>}
        </div>
        <h2>{searching ? "Search results" : sections[section]}</h2>
        {(listing.pending || (searching && query !== searchText)) && <State>Loading markets…</State>}
        {listing.error && <State error>{listing.error} <button className="text-button" onClick={listing.reload}>Retry</button></State>}
        {listRows?.length === 0 && <State>{section === "following" && !searching ? "Follow a market to see it here." : "No markets found."}</State>}
        <ul className="prediction-events" ref={marketList}>{listRows?.map(row => <li key={row.id}>
          <button type="button" aria-pressed={selectedRow === row.id} onClick={() => choose(row.id, searching)}>
            <span className="prediction-event-name"><strong>{row.title}</strong>{row.eventTitle && <small>{row.eventTitle}</small>}</span>
            {row.date && <time dateTime={row.date}>{dateLabel(row.date, zone)}</time>}
          </button>
        </li>)}</ul>
        {searching && (page > 1 || search.data?.has_more) && <div className="prediction-actions">
          <button className="secondary" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</button>
          <button className="secondary" disabled={!search.data?.has_more} onClick={() => setPage(page + 1)}>Next</button>
        </div>}
      </aside>
    </div>
  </>;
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
    ? `${base}?range=${range}&outcome_id=${outcome.id}&chart_points=200` : null, live ? MARKET_REFRESH_MS : undefined);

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
