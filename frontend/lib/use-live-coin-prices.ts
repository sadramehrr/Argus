"use client";

import { useEffect, useState } from "react";

// Match CoinMarketCap IDs to verified USD markets, since ticker symbols can be reused.
const products: Partial<Record<number, string>> = {
  1: "BTC-USD", 52: "XRP-USD", 74: "DOGE-USD", 512: "XLM-USD",
  825: "USDT-USD", 1027: "ETH-USD", 1437: "ZEC-USD", 1831: "BCH-USD",
  1839: "BNB-USD", 1975: "LINK-USD", 2010: "ADA-USD", 4943: "DAI-USD",
  5426: "SOL-USD", 32196: "HYPE-USD",
};

type Quote = { price: number; at: number; direction: "up" | "down" | null };
type Feed = { key: string; quotes: Partial<Record<string, Quote>> };
const expiry = 60_000;

export function useLiveCoinPrices(ids: number[]) {
  const key = ids.flatMap(id => products[id] ?? []).sort().join(",");
  const [feed, setFeed] = useState<Feed>();

  useEffect(() => {
    if (!key) return;
    const subscribed = new Set(key.split(","));
    const quotes = new Map<string, Quote>();
    let socket: WebSocket | undefined;
    let retryTimer: number | undefined;
    let retry = 1000;
    let lastMessage = 0;
    let disposed = false;
    let dirty = false;

    function connect() {
      const connection = new WebSocket("wss://ws-feed.exchange.coinbase.com");
      socket = connection;
      lastMessage = Date.now();
      connection.onopen = () => {
        connection.send(JSON.stringify({ type: "subscribe", product_ids: [...subscribed], channels: ["ticker", "heartbeat"] }));
      };
      connection.onmessage = ({ data }) => {
        if (disposed || typeof data !== "string") return;
        lastMessage = Date.now();
        try {
          const { type, product_id: product, price: rawPrice, time } = JSON.parse(data);
          if (type === "heartbeat") retry = 1000;
          if (type !== "ticker" || !subscribed.has(product)) return;
          const price = Number(rawPrice);
          const at = Date.parse(time);
          if (!Number.isFinite(price) || price <= 0 || !Number.isFinite(at) || lastMessage - at > expiry) return;
          const previous = quotes.get(product);
          if (previous && at < previous.at) return;
          const direction = !previous || previous.price === price ? previous?.direction ?? null : price > previous.price ? "up" : "down";
          quotes.set(product, { price, at, direction });
          dirty = true;
        } catch {
          // Ignore malformed messages from the provider.
        }
      };
      connection.onerror = () => connection.close();
      connection.onclose = () => {
        if (disposed) return;
        quotes.clear();
        dirty = true;
        retryTimer = window.setTimeout(connect, retry);
        retry = Math.min(retry * 2, 30_000);
      };
    }

    connect();
    const timer = window.setInterval(() => {
      const now = Date.now();
      if (socket && socket.readyState <= WebSocket.OPEN && now - lastMessage > 25_000) socket.close();
      for (const [product, quote] of quotes) {
        if (now - quote.at <= expiry) continue;
        quotes.delete(product);
        dirty = true;
      }
      if (dirty) {
        setFeed({ key, quotes: Object.fromEntries(quotes) });
        dirty = false;
      }
    }, 250);

    return () => {
      disposed = true;
      window.clearInterval(timer);
      window.clearTimeout(retryTimer);
      socket?.close();
    };
  }, [key]);

  return (id: number) => {
    const product = products[id];
    return product && feed?.key === key ? feed.quotes[product] : undefined;
  };
}
