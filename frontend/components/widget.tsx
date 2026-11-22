"use client";

import { useEffect, useRef } from "react";
import { State } from "./shared";

const widgets = {
  chart: { file: "advanced-chart", href: "https://www.tradingview.com/chart/", label: "Chart by TradingView" },
  calendar: { file: "events", href: "https://www.tradingview.com/economic-calendar/", label: "Economic calendar by TradingView" },
  overview: { file: "market-overview", href: "https://www.tradingview.com/markets/", label: "Market overview by TradingView" },
};

export default function Widget({ kind, symbol }: { kind: keyof typeof widgets; symbol?: string | null }) {
  const root = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const container = root.current;
    if (!container) return;
    container.replaceChildren();
    const target = document.createElement("div");
    target.className = "tradingview-widget-container__widget";
    container.append(target);
    const copyright = document.createElement("div");
    copyright.className = "tradingview-widget-copyright";
    const link = document.createElement("a");
    link.href = widgets[kind].href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = widgets[kind].label;
    copyright.append(link);
    container.append(copyright);

    const script = document.createElement("script");
    script.src = `https://s3.tradingview.com/external-embedding/embed-widget-${widgets[kind].file}.js`;
    script.async = true;
    script.type = "text/javascript";
    script.text = JSON.stringify(kind === "chart" ? {
      symbol, interval: "D", timezone: "Etc/UTC", theme: "light", style: "1",
      locale: "en", autosize: true, allow_symbol_change: false,
    } : kind === "calendar" ? {
      locale: "en", colorTheme: "light", width: "100%", height: 500, isTransparent: false,
    } : {
      locale: "en", colorTheme: "light", width: "100%", height: 440, showChart: false, tabs: [
        { title: "Indices", symbols: [{ s: "FOREXCOM:SPXUSD", d: "S&P 500" }, { s: "FOREXCOM:NSXUSD", d: "Nasdaq 100" }] },
      ],
    });
    let loaded = false;
    let finished = false;
    const fallback = () => {
      if (loaded || finished) return;
      finished = true;
      target.replaceChildren();
      target.textContent = "TradingView widget unavailable.";
      target.classList.add("state");
      script.remove();
    };
    script.onerror = fallback;
    script.onload = () => { loaded = true; };
    const timeout = window.setTimeout(fallback, 12_000);
    container.append(script);
    return () => { window.clearTimeout(timeout); container.replaceChildren(); };
  }, [kind, symbol]);

  if (kind === "chart" && !symbol) return <State>Chart unavailable for this symbol.</State>;
  return <div className={`tradingview-widget-container widget widget-${kind}`} ref={root} />;
}
