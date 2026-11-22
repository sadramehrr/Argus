"use client";

import { useEffect, useRef } from "react";
import { State } from "./shared";
import { useTheme } from "./theme";

const widgets = {
  chart: { file: "advanced-chart", href: "https://www.tradingview.com/chart/", label: "Chart by TradingView" },
  calendar: { file: "events", href: "https://www.tradingview.com/economic-calendar/", label: "Economic calendar by TradingView" },
  overview: { file: "market-overview", href: "https://www.tradingview.com/markets/", label: "Market overview by TradingView" },
  ticker: { file: "ticker-tape", href: "https://www.tradingview.com/markets/", label: "Market quotes by TradingView" },
  mini: { file: "mini-symbol-overview", href: "https://www.tradingview.com/", label: "By TradingView" },
  "stock-heatmap": { file: "stock-heatmap", href: "https://www.tradingview.com/heatmap/stock/", label: "Stock heatmap by TradingView" },
  "crypto-heatmap": { file: "crypto-heatmap", href: "https://www.tradingview.com/heatmap/crypto/", label: "Crypto heatmap by TradingView" },
};

export default function Widget({ kind, symbol, symbols, dataSource }: {
  kind: keyof typeof widgets; symbol?: string | null;
  symbols?: { label: string; symbol: string }[];
  dataSource?: string;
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
      symbol, interval: "D", timezone: "Etc/UTC", theme, style: "1",
      width: "100%", height: window.innerWidth <= 720 ? 380 : 470,
      locale: "en", autosize: false, allow_symbol_change: false, show_popup_button: false,
    } : kind === "calendar" ? {
      locale: "en", colorTheme: theme, width: "100%", height: 500, isTransparent: false,
    } : kind === "ticker" ? {
      symbols: symbols?.map(item => ({ proName: item.symbol, title: item.label })),
      colorTheme: theme, locale: "en", displayMode: "adaptive", isTransparent: true, showSymbolLogo: true,
    } : kind === "mini" ? {
      symbol, width: "100%", height: 122, locale: "en", dateRange: "1D",
      colorTheme: theme, isTransparent: false, autosize: false, largeChartUrl: "",
    } : kind === "stock-heatmap" || kind === "crypto-heatmap" ? {
      ...(kind === "stock-heatmap" ? { dataSource, grouping: "sector", exchanges: [] } : { dataSource: "Crypto", grouping: "no_group" }),
      blockSize: kind === "stock-heatmap" ? "market_cap_basic" : "market_cap_calc", blockColor: "change",
      colorTheme: theme, locale: "en", width: "100%", height: window.innerWidth <= 720 ? 510 : 620,
      hasTopBar: true, isDataSetEnabled: false, isZoomEnabled: true, hasSymbolTooltip: true,
    } : {
      locale: "en", colorTheme: theme, width: "100%", height: 210, showChart: false, showSymbolLogo: true, tabs: [
        { title: "Quotes", symbols: (symbols ?? []).map(item => ({ s: item.symbol, d: item.label })) },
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
  }, [kind, symbol, symbols, theme, dataSource]);

  if (kind === "chart" && !symbol) return <State>Chart unavailable for this symbol.</State>;
  return <div className={`tradingview-widget-container widget widget-${kind}`} ref={root} />;
}
