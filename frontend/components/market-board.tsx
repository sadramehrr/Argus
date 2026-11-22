"use client";

import { useState } from "react";
import Widget from "./widget";

export const benchmarks = [
  { label: "Crypto market cap", symbol: "CRYPTOCAP:TOTAL", detail: "Top 125 cryptocurrencies" },
  { label: "Gold", symbol: "TVC:GOLD", detail: "Gold · USD" },
  { label: "Oil", symbol: "TVC:USOIL", detail: "WTI crude · USD" },
  { label: "S&P 500", symbol: "FOREXCOM:SPXUSD", detail: "US large-cap benchmark" },
  { label: "Nasdaq 100", symbol: "FOREXCOM:NSXUSD", detail: "US technology benchmark" },
  { label: "NVIDIA", symbol: "NASDAQ:NVDA", detail: "Nasdaq · NVDA" },
];

const sectors = [
  { name: "Stocks", symbols: [benchmarks[3], benchmarks[4], benchmarks[5]] },
  { name: "Crypto", symbols: [benchmarks[0], { label: "Bitcoin", symbol: "BITSTAMP:BTCUSD" }, { label: "Ethereum", symbol: "BITSTAMP:ETHUSD" }] },
  { name: "Commodities", symbols: [benchmarks[1], benchmarks[2], { label: "Silver", symbol: "TVC:SILVER" }] },
];

export function MarketBoard() {
  const [active, setActive] = useState(0);
  const market = benchmarks[active];
  return <>
    <div className="market-sectors">
      {sectors.map(sector => <section className="panel quote-board" key={sector.name}>
        <div className="panel-head"><h2>{sector.name}</h2></div>
        <Widget kind="overview" symbols={sector.symbols} />
      </section>)}
    </div>
    <section className="panel market-board" aria-label="Market chart">
      <header className="panel-head board-head">
        <div><h2>{market.label}</h2><p>{market.detail}</p></div>
        <div className="benchmark-switch" role="group" aria-label="Choose market chart">
          {benchmarks.map(({ label, symbol }, index) => <button key={symbol} type="button"
            className="secondary" aria-pressed={active === index} onClick={() => setActive(index)}>{label}</button>)}
        </div>
      </header>
      <Widget kind="chart" symbol={market.symbol} />
    </section>
  </>;
}
