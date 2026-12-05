"use client";

import { useMemo, useState } from "react";
import { dateLabel, timeLabel, type CalendarEvent, type Notice, type Page } from "../lib/api";
import { MARKET_REFRESH_MS, useResource } from "../lib/use-resource";
import { useLiveCoinPrices } from "../lib/use-live-coin-prices";
import { CoinLogo } from "./coin-logo";
import { LiquidationsPanel } from "./liquidations";
import { NoticeRows } from "./news";
import { EventList, External, State } from "./shared";

type History = { date: string; tvl: number; change_1d: number | null; change_7d: number | null; series: { day: number; tvl: number }[] };
type Networks = { total: History | null; items: { name: string; tvl: number; history: History | null }[]; stale: boolean };
type CurrentNetworks = { checked_at: string; items: { name: string; tvl: number }[]; stale: boolean };
type Release = { network: string; version: string; title: string; published_at: string; url: string };

const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 2 });
const percent = new Intl.NumberFormat("en-US", { style: "percent", signDisplay: "exceptZero", maximumFractionDigits: 2 });
const wholePrice = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 });
const fractionalPrice = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumSignificantDigits: 5 });
const supply = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 2 });
const coinsPerPage = 10;
type CoinRanking = {
  id: number; rank: number; name: string; symbol: string; price: number | null;
  market_cap: number | null; volume_24h: number | null; circulating_supply: number | null;
  changes: Record<"1h" | "24h" | "7d", number | null>;
};
type RankingPage = { items: CoinRanking[]; page: number; total: number; stale: boolean };
type Sentiment = { score: number; classification: string; observed_at: string; change: number | null; stale: boolean };

function FearGreedStrip() {
  const { data, pending, error } = useResource<Sentiment>("/crypto/fear-greed", 300_000);

  return <section className="sentiment-strip" aria-label="Crypto Fear & Greed Index">
    <h2>Fear &amp; Greed</h2>
    {data ? <>
      <div className="sentiment-reading">
        <strong>{data.score}<span>/100</span></strong>
        <span className="sentiment-classification" data-tone={data.classification.toLowerCase()}>{data.classification}</span>
        {data.change != null && <span className="sentiment-change" title="Change since the previous report">{data.change > 0 ? "+" : ""}{data.change} pts</span>}
      </div>
      <span className="sentiment-meter" role="meter" aria-label="Fear to greed" aria-valuemin={0} aria-valuemax={100}
        aria-valuenow={data.score} aria-valuetext={`${data.score} out of 100, ${data.classification}`}>
        <span style={{ left: `${data.score}%` }} />
      </span>
    </> : <span className="sentiment-meta">{pending ? "Loading…" : "Unavailable"}</span>}
    <span className="sentiment-meta">
      {data && <><time dateTime={data.observed_at}>{dateLabel(data.observed_at, "UTC")}</time> · </>}
      <External url="https://alternative.me/crypto/fear-and-greed-index/">Alternative.me</External>
      {(data?.stale || (data && error)) && <> · Older reading</>}
    </span>
  </section>;
}

function Change({ value }: { value?: number | null }) {
  if (value == null) return <span className="missing" aria-label="Unavailable">—</span>;
  return <span className={value > 0 ? "up" : value < 0 ? "down" : undefined}>{percent.format(value / 100)}</span>;
}

function RankingPrice({ snapshot, live }: {
  snapshot: number | null;
  live: ReturnType<ReturnType<typeof useLiveCoinPrices>>;
}) {
  const [previous, setPrevious] = useState({ price: snapshot, direction: null as "up" | "down" | null });
  if (snapshot !== previous.price) {
    const direction = snapshot == null || previous.price == null ? null : snapshot > previous.price ? "up" : "down";
    setPrevious({ price: snapshot, direction });
  }

  const price = live?.price ?? snapshot;
  const direction = live ? live.direction : previous.direction;
  return <span className="ranking-price" title={live ? "Live Coinbase USD price" : "CoinMarketCap USD price"}>
    {live && <span className="ranking-live-dot" aria-label="Live Coinbase price" />}
    <span key={`${live ? "live" : "snapshot"}-${price}`} className={direction ? `ranking-price-value tick-${direction}` : undefined}>
      {price == null ? "—" : (price < 1 ? fractionalPrice : wholePrice).format(price)}
    </span>
    <span className={`ranking-price-arrow ${direction ?? ""}`} aria-label={direction ? `Price moved ${direction}` : undefined}
      aria-hidden={!direction}>{direction === "up" ? "▴" : direction === "down" ? "▾" : ""}</span>
  </span>;
}

function MarketCapRankings() {
  const [page, setPage] = useState(1);
  const resource = useResource<RankingPage>(`/crypto/rankings?page=${page}`, 15_000);
  const data = resource.data;
  const livePrice = useLiveCoinPrices(data?.items.map(coin => coin.id) ?? []);
  const pageCount = data ? Math.max(1, Math.ceil(data.total / coinsPerPage)) : null;

  return <section className="panel coin-rankings" aria-labelledby="coin-rankings-title">
    <FearGreedStrip />
    <header className="panel-head">
      <h2 id="coin-rankings-title">Market cap ranking</h2>
      <span className="ranking-source">CoinMarketCap{data?.stale ? " · Saved quotes" : ""} · Coinbase prices <span className="ranking-live-dot" aria-hidden="true" /> live where available</span>
    </header>
    {resource.pending && <div className="coin-ranking-loading"><State>Loading coin rankings…</State></div>}
    {resource.error && <FeedError resource={resource} />}
    {data && (data.items.length ? <div className="coin-table-wrap" tabIndex={0} role="region" aria-label="Coin rankings table">
      <table className="coin-table">
        <thead><tr>
          <th scope="col">#</th><th scope="col">Coin</th><th scope="col">Price</th>
          <th scope="col">1h</th><th scope="col">24h</th><th scope="col">7d</th>
          <th scope="col" aria-sort="descending">Market cap</th><th scope="col">24h volume</th>
          <th scope="col">Circulating supply</th><th scope="col">7d trend</th>
        </tr></thead>
        <tbody>{data.items.map(coin => <tr key={coin.id}>
          <td className="coin-rank">{coin.rank}</td>
          <th scope="row"><span className="coin-identity"><CoinLogo id={coin.id} /><strong>{coin.name}</strong><span>{coin.symbol}</span></span></th>
          <td><RankingPrice snapshot={coin.price} live={livePrice(coin.id)} /></td>
          <td><Change value={coin.changes["1h"]} /></td>
          <td><Change value={coin.changes["24h"]} /></td>
          <td><Change value={coin.changes["7d"]} /></td>
          <td>{coin.market_cap == null ? "—" : usd.format(coin.market_cap)}</td>
          <td>{coin.volume_24h == null ? "—" : usd.format(coin.volume_24h)}</td>
          <td>{coin.circulating_supply == null ? "—" : `${supply.format(coin.circulating_supply)} ${coin.symbol}`}</td>
          <td><img className="coin-sparkline" width={100} height={30} alt="" decoding="async" referrerPolicy="no-referrer"
            src={`https://s3.coinmarketcap.com/generated/sparklines/web/7d/2781/${coin.id}.svg`}
            onError={event => { event.currentTarget.hidden = true; }} /></td>
        </tr>)}</tbody>
      </table>
    </div> : <State>No ranked coins on this page.</State>)}
    <nav className="ranking-pagination" aria-label="Coin ranking pages">
      <button type="button" className="secondary" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</button>
      <span role="status">Page {page}{pageCount !== null ? ` of ${pageCount.toLocaleString("en-US")}` : ""}</span>
      <button type="button" className="secondary" disabled={pageCount === null || page >= pageCount}
        onClick={() => setPage(page + 1)}>Next</button>
    </nav>
  </section>;
}

export function CryptoPanel({ zone }: { zone: string }) {
  const current = useResource<CurrentNetworks>("/crypto/networks/current", MARKET_REFRESH_MS);
  const networks = useResource<Networks>("/crypto/networks", 300_000);
  const releases = useResource<{ items: Release[]; stale: boolean; partial: boolean }>("/crypto/releases", 600_000);
  const upgrades = useResource<Page<Notice>>("/protocol-events?event_type=upgrade&limit=5", 300_000);
  const unlocks = useResource<Page<CalendarEvent>>("/calendar?types=unlocks&limit=24", 300_000);
  const [selected, setSelected] = useState<string | null>(null);
  const items = current.data?.items ?? networks.data?.items ?? [];
  const network = items.find(item => item.name === selected);
  const historyByName = new Map(networks.data?.items.map(item => [item.name, item.history]));
  const history = network ? historyByName.get(network.name) : networks.data?.total;
  const displayedTvl = network ? (current.data ? network.tvl : null) : networks.data?.total?.tvl;
  const name = network?.name ?? "All networks";
  const networkOptions = [
    { name: "All networks", key: null, tvl: networks.data?.total?.tvl, history: networks.data?.total },
    ...items.map(item => ({ name: item.name, key: item.name, tvl: current.data ? item.tvl : undefined, history: historyByName.get(item.name) })),
  ];
  return <div className="crypto-dashboard">
    <MarketCapRankings />
    <LiquidationsPanel zone={zone} />
    <section className="panel tvl-panel" aria-labelledby="tvl-title">
      <header className="panel-head"><h2 id="tvl-title">TVL</h2></header>
      {current.pending && !networks.data && <State>Loading TVL data…</State>}
      {current.error && <FeedError resource={current} />}
      {networks.error && <FeedError resource={networks} />}
      {(current.data || networks.data) && <>
        {current.data?.stale && <State>Showing the last available current TVL.</State>}
        {networks.data?.stale && <State>Showing the last available TVL history.</State>}
        <div className="tvl-layout">
          <div className="tvl-chart">
            <div className="tvl-chart-top">
              <div>
                <h3>{name}</h3>
                <strong>{displayedTvl == null ? "—" : usd.format(displayedTvl)}</strong>
              </div>
              {history && <dl className="tvl-changes">
                <div><dt>24h</dt><dd><Change value={history.change_1d} /></dd></div>
                <div><dt>7d</dt><dd><Change value={history.change_7d} /></dd></div>
              </dl>}
            </div>
            {history && history.series.length > 1 ? <TvlTrend key={name} history={history} name={name} />
              : <p className="tvl-unavailable">{networks.pending ? "Loading TVL history…" : `TVL history is unavailable for ${name}.`}</p>}
            {network && current.data && <p className="tvl-timestamp">Updated <time dateTime={current.data.checked_at}>
              {dateLabel(current.data.checked_at, zone)}, {timeLabel(current.data.checked_at, zone)}
            </time></p>}
            {!network && history && <p className="tvl-timestamp">Daily snapshot <time dateTime={history.date}>
              {dateLabel(history.date)} UTC
            </time></p>}
          </div>
          <div className="tvl-networks">
            <h3 id="tvl-networks-title">Networks by TVL</h3>
            <div className="tvl-network-columns" aria-hidden="true">
              <span>Network</span><span>TVL</span><span>24h</span><span>7d</span>
            </div>
            <ul aria-labelledby="tvl-networks-title">
              {networkOptions.map(item => <li key={item.key ?? "all"}>
                <button type="button" aria-pressed={(network?.name ?? null) === item.key} onClick={() => setSelected(item.key)}>
                  <span className="tvl-network-name">{item.name}</span>
                  <strong aria-label={item.tvl == null ? "TVL unavailable" : `TVL ${usd.format(item.tvl)}`}>
                    {item.tvl == null ? "—" : usd.format(item.tvl)}
                  </strong>
                  <span className="tvl-network-change"><span className="sr-only-label"><span>24-hour change </span></span><Change value={item.history?.change_1d} /></span>
                  <span className="tvl-network-change"><span className="sr-only-label"><span>7-day change </span></span><Change value={item.history?.change_7d} /></span>
                </button>
              </li>)}
            </ul>
          </div>
        </div>
      </>}
    </section>
    <section className="panel">
      <header className="panel-head"><div><h2>Token unlocks</h2><p>Next 30 days</p></div><a href="#calendar">Calendar</a></header>
      {unlocks.pending && <State>Loading token unlocks…</State>}
      {unlocks.error && <FeedError resource={unlocks} />}
      {unlocks.data && (unlocks.data.items.length ? <EventList items={unlocks.data.items} timezone={zone} />
        : <State>No source-backed token unlocks are recorded for this period.</State>)}
    </section>
    <section className="panel">
      <header className="panel-head"><h2>Network updates</h2></header>
      {upgrades.data?.items.length ? <NoticeRows items={upgrades.data.items} zone={zone} /> : null}
      {upgrades.error && <FeedError resource={upgrades} />}
      {releases.pending && <State>Loading network releases…</State>}
      {releases.error && <FeedError resource={releases} />}
      {releases.data && <>
        {(releases.data.stale || releases.data.partial) && <State>{releases.data.stale ? "Showing saved releases." : "Some release feeds are unavailable."}</State>}
        <ul className="rows">{releases.data.items.map(release => <li className="data-row" key={release.network}>
          <div className="row-main"><strong><External url={release.url}>{release.network} · {release.title}</External></strong>
            <span>{dateLabel(release.published_at, zone)} · {release.version}</span></div>
        </li>)}</ul>
      </>}
    </section>
  </div>;
}

function FeedError({ resource }: { resource: { error?: string; reload: () => void } }) {
  return <State error>{resource.error} <button className="text-button" type="button" onClick={resource.reload}>Retry</button></State>;
}

function TvlTrend({ history, name }: { history: History; name: string }) {
  const [range, setRange] = useState(0);
  const [hoverDay, setHoverDay] = useState<number | null>(null);
  const end = history.series.at(-1)!.day;
  const points = useMemo(() => range ? history.series.filter(point => point.day >= end - range) : history.series,
    [history.series, end, range]);
  const first = points[0].day;
  const span = Math.max(1, end - first);
  const peak = Math.max(1, ...points.map(point => point.tvl));
  const scale = 10 ** Math.floor(Math.log10(peak / 4));
  const step = Math.ceil(peak / 4 / scale) * scale;
  const line = useMemo(() => points.map(point => `${(point.day - first) / span * 1000},${200 - point.tvl / (step * 4) * 200}`).join(" "),
    [points, first, span, step]);
  const date = new Intl.DateTimeFormat("en-GB", { month: "short", year: "numeric", timeZone: "UTC" });
  const point = hoverDay == null ? null : points.find(item => item.day === hoverDay);
  const left = point ? (point.day - first) / span * 100 : 0;
  return <figure className="tvl-trend">
    <div className="segmented" role="group" aria-label="TVL date range">
      {([[0, "All"], [365, "1Y"], [90, "90D"], [30, "30D"]] as const).map(([days, label]) => <button key={days}
        type="button" aria-pressed={range === days} onClick={() => { setHoverDay(null); setRange(days); }}>{label}</button>)}
    </div>
    <div className="tvl-trend-body">
      <div className="tvl-axis" aria-hidden="true">{[4, 3, 2, 1, 0].map(tick => <span key={tick}>{usd.format(step * tick)}</span>)}</div>
      <div className="tvl-plot" onPointerLeave={() => setHoverDay(null)} onPointerMove={event => {
        const bounds = event.currentTarget.getBoundingClientRect();
        if (!bounds.width) return;
        const target = first + (event.clientX - bounds.left) / bounds.width * span;
        const next = points.findIndex(item => item.day >= target);
        const index = next < 0 ? points.length - 1 : next;
        const nearest = index > 0 && Math.abs(target - points[index - 1].day) < Math.abs(target - points[index].day)
          ? points[index - 1] : points[index];
        setHoverDay(nearest.day);
      }}>
      <svg viewBox="0 0 1000 200" preserveAspectRatio="none" role="img" aria-label={`${name} historical TVL`}>
        <path className="tvl-gridlines" d="M0 0H1000 M0 50H1000 M0 100H1000 M0 150H1000 M0 200H1000" />
        <polygon points={`0,200 ${line} ${end === first ? 0 : 1000},200`} />
        <polyline points={line} vectorEffect="non-scaling-stroke" />
      </svg>
      {point && <div className="tvl-cursor" style={{ left: `${left}%` }}>
        <span className="tvl-cursor-dot" style={{ top: `${100 - point.tvl / (step * 4) * 100}%` }} />
        <div className={`tvl-tooltip${left >= 50 ? " tvl-tooltip-left" : ""}`}>
          <span>{new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeZone: "UTC" }).format(point.day * 86_400_000)}</span>
          <strong>{new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 }).format(point.tvl)}</strong>
        </div>
      </div>}
      </div>
    </div>
    <figcaption>{[0, .25, .5, .75, 1].map(part => <span key={part}>{date.format((first + Math.round(part * span)) * 86_400_000)}</span>)}</figcaption>
  </figure>;
}
