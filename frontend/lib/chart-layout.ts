import { api } from "./api";

export type Point = { day: string; price: number };
export type DrawingTool = "marker" | "level" | "trend";
export type Drawing = { id: string; tool: DrawingTool; start: Point; end?: Point | null };
export type Indicator = "sma20" | "ema50";
export type ChartLayout = {
  style: "candles" | "line";
  scale: "linear" | "log";
  indicators: Indicator[];
  annotations: Drawing[];
  visible_range: { start: string; end: string } | null;
};

export const defaultLayout: ChartLayout = {
  style: "candles", scale: "linear", indicators: [], annotations: [], visible_range: null,
};

type Snapshot = { id: string; layout: ChartLayout; pending: boolean };
const requests = new Map<string, Promise<void>>();
const storageKey = (symbol: string) => `horizon-chart-layout:${symbol}`;
export const layoutPath = (symbol: string) => `/charts/layout?${new URLSearchParams({ symbol })}`;

export function localChartLayout(symbol: string): Snapshot | null {
  try {
    return JSON.parse(localStorage.getItem(storageKey(symbol)) ?? "null") as Snapshot | null;
  } catch {
    return null;
  }
}

export function saveChartLayout(symbol: string, layout: ChartLayout) {
  const snapshot: Snapshot = { id: crypto.randomUUID(), layout, pending: true };
  try {
    localStorage.setItem(storageKey(symbol), JSON.stringify(snapshot));
  } catch {
    // The database can still save the layout when browser storage is unavailable.
  }

  const earlier = requests.get(symbol) ?? Promise.resolve();
  const request = earlier.catch(() => undefined).then(async () => {
    await api(layoutPath(symbol), {
      method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(layout), keepalive: true,
    });
    try {
      if (localChartLayout(symbol)?.id === snapshot.id) {
        localStorage.setItem(storageKey(symbol), JSON.stringify({ ...snapshot, pending: false }));
      }
    } catch {
      // A successful database write remains authoritative.
    }
  });
  requests.set(symbol, request);
  const release = () => { if (requests.get(symbol) === request) requests.delete(symbol); };
  void request.then(release, release);
  return request;
}
