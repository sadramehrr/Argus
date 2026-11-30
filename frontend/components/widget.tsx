"use client";

import { useEffect, useRef } from "react";
import { ChartViewport } from "./chart-viewport";
import { State } from "./shared";
import { useTheme } from "./theme";

export function TradingViewAttribution() {
  return <div className="quote-source">
    <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">TradingView</a>
  </div>;
}

const widgets = {
  chart: { file: "advanced-chart", href: "https://www.tradingview.com/chart/", label: "Chart by TradingView" },
  calendar: { file: "events", href: "https://www.tradingview.com/economic-calendar/", label: "Economic calendar by TradingView" },
  overview: { file: "market-overview", href: "https://www.tradingview.com/markets/", label: "Market overview by TradingView" },
  ticker: { file: "ticker-tape", href: "https://www.tradingview.com/markets/", label: "Market quotes by TradingView" },
  "stock-heatmap": { file: "stock-heatmap", href: "https://www.tradingview.com/heatmap/stock/", label: "TradingView" },
};

export default function Widget({ kind, symbol, symbols, tallerChart = false }: {
  kind: keyof typeof widgets; symbol?: string | null;
  symbols?: { label: string; symbol: string }[];
  tallerChart?: boolean;
}) {
  const root = useRef<HTMLDivElement>(null);
  const { theme } = useTheme();

  useEffect(() => {
    const container = root.current;
    if (!container) return;
    container.replaceChildren();
    const target = document.createElement("div");
    target.className = "tradingview-widget-container__widget";
    container.append(target);
    if (kind !== "overview") {
      const copyright = document.createElement("div");
      copyright.className = "tradingview-widget-copyright";
      const link = document.createElement("a");
      link.href = widgets[kind].href;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = widgets[kind].label;
      copyright.append(link);
      container.append(copyright);
    }

    const script = document.createElement("script");
    script.src = `https://s3.tradingview.com/external-embedding/embed-widget-${widgets[kind].file}.js`;
    script.async = true;
    script.type = "text/javascript";
    script.text = JSON.stringify(kind === "chart" ? {
      symbol, interval: "D", timezone: "Etc/UTC", theme, style: "1",
      width: "100%", height: tallerChart ? (window.innerWidth <= 720 ? 460 : 620) : (window.innerWidth <= 720 ? 380 : 470),
      locale: "en", autosize: false, allow_symbol_change: true, hide_side_toolbar: false, show_popup_button: false,
    } : kind === "calendar" ? {
      locale: "en", colorTheme: theme, width: "100%", height: 500, isTransparent: false,
    } : kind === "ticker" ? {
      symbols: symbols?.map(item => ({ proName: item.symbol, title: item.label })),
      colorTheme: theme, locale: "en", displayMode: "adaptive", isTransparent: true, showSymbolLogo: true,
    } : kind === "stock-heatmap" ? {
      dataSource: "SPX500", blockSize: "market_cap_basic", blockColor: "change", grouping: "sector",
      locale: "en", colorTheme: theme, hasTopBar: false, isZoomEnabled: true, hasSymbolTooltip: true,
      width: "100%", height: "100%",
    } : {
      locale: "en", colorTheme: theme, width: "100%", height: 60 * (symbols?.length ?? 0) + 28, isTransparent: true,
      showChart: false, showSymbolLogo: true, tabs: [
        { title: "Quotes", symbols: (symbols ?? []).map(item => ({ s: item.symbol, d: item.label })) },
      ],
    });
    let loaded = false;
    let finished = false;
    const fallback = () => {
      if (loaded || finished) return;
      finished = true;
      target.replaceChildren();
      target.textContent = "Widget unavailable.";
      target.classList.add("state");
      script.remove();
    };
    script.onerror = fallback;
    script.onload = () => { loaded = true; };
    const timeout = window.setTimeout(fallback, 12_000);
    container.append(script);
    return () => { window.clearTimeout(timeout); container.replaceChildren(); };
  }, [kind, symbol, symbols, tallerChart, theme]);

  if (kind === "chart" && !symbol) return <State>Chart unavailable for this symbol.</State>;
  const widget = <div className={`tradingview-widget-container widget widget-${kind}`} ref={root} />;
  return kind === "chart" ? <ChartViewport>{widget}</ChartViewport> : widget;
}
