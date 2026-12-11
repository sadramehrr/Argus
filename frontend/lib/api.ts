export type Page<T> = { items: T[]; next_offset: number | null; coverage?: string };
export type Source = { job: string; freshness: string; last_success_at_utc?: string | null; error?: string | null };
export type CalendarEvent = {
  id: number; type: "earnings" | "macro" | "unlocks" | "protocol" | "news" | "ipo"; date: string; at_utc: string | null;
  event_code?: string; session_label?: string | null; offer_amount_usd?: number;
  event_type?: "upgrade" | "governance_vote";
  report_at_utc?: string | null; end_date?: string | null;
  title?: string; ticker?: string; token_canonical_id?: string; status: string;
  watchlist_item_id?: number | null; source_url?: string; source_name?: string;
  amount_decimal_text?: string | null; amount_unit?: string | null;
};
export type Overview = { week_start: string; timezone: string; events: CalendarEvent[];
  sources: Source[]; watchlist_counts: { stock: number; crypto: number };
  news: Page<Notice>; alerts: Page<Notice> };
export type Notice = {
  id: number; title?: string; headline?: string; source_url?: string; source_name?: string;
  published_at_utc?: string | null; created_at_utc?: string; event_at_utc?: string | null;
  occurred_at_utc?: string | null; discovered_at_utc?: string | null; source_published_at_utc?: string | null;
  starts_at_utc?: string | null; ends_at_utc?: string | null; evidence_urls_json?: string[];
  status?: string; incident_status?: string; match_confidence?: string; category?: string;
  type?: "upgrade" | "governance_vote";
};
export type Asset = { id: number; asset_type: "stock" | "crypto"; symbol: string; canonical_id: string;
  name: string; tradingview_symbol: string | null; exchange: string | null };
export type Selection = { gamma_market_id: string; question: string | null; status: string;
  added_at_utc: string; active: boolean; end_at_utc: string | null };
export type Snapshot = { id: number; outcome_id: number; sampled_at_utc: string; probability_ppm: number };
export type Change = { status: string; change_pp: number | string | null };
export type Outcome = { id: number; label: string; latest: Snapshot | null; freshness: string;
  change_24h: Change; change_7d: Change };
export type Market = { gamma_market_id: string; slug: string; question: string; source_url: string; status: string;
  category: string; end_at_utc: string | null; volume_24h: string | number | null;
  metadata_freshness: string; outcomes: Outcome[] };
export type SearchResult = { gamma_market_id: string; question: string; event_title: string | null;
  end_at_utc: string | null };
export type SearchPage = { items: SearchResult[]; has_more: boolean };

const configuredOrigin = process.env.NEXT_PUBLIC_API_ORIGIN || "http://127.0.0.1:8000";
const origin = configuredOrigin === "same-origin" ? "" : configuredOrigin.replace(/\/$/, "");

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const timeout = AbortSignal.timeout(18_000);
  const signal = init?.signal ? AbortSignal.any([init.signal, timeout]) : timeout;
  let response: Response;
  try {
    response = await fetch(origin + "/api/v1" + path, { ...init, signal, cache: "no-store" });
  } catch (error) {
    if (init?.signal?.aborted) throw error;
    throw new Error(timeout.aborted ? "The request timed out. Try again." : "Unable to reach the local API.");
  }
  if (!response.ok) {
    const result = await response.json().catch(() => null);
    const detail = typeof result?.detail === "string" ? result.detail : null;
    const retry = response.headers.get("Retry-After");
    throw new Error(detail
      ? detail + (response.status === 429 && retry ? ` · Retry in ${retry}s` : "")
      : `Request failed (${response.status}).`);
  }
  return response.status === 204 ? undefined as T : response.json();
}

export function errorText(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong.";
}

export function safeLink(url?: string | null) {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return ["https:", "http:"].includes(parsed.protocol) ? parsed.href : null;
  } catch { return null; }
}

export function dateLabel(value: string, timezone = "Europe/Berlin") {
  const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(value);
  const date = new Date(dateOnly ? value + "T00:00:00Z" : value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("en-GB", {
    day: "numeric", month: "short", timeZone: dateOnly ? "UTC" : timezone,
  }).format(date);
}

export function timeLabel(value: string, timezone: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: timezone }).format(date);
}

export function dayInZone(date: Date, timezone: string) {
  return new Intl.DateTimeFormat("sv-SE", { year: "numeric", month: "2-digit", day: "2-digit", timeZone: timezone }).format(date);
}
