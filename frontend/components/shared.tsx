import type { ReactNode } from "react";
import { dateLabel, safeLink, timeLabel, type CalendarEvent } from "../lib/api";

export function External({ url, children }: { url?: string | null; children: ReactNode }) {
  const href = safeLink(url);
  return href ? <a href={href} target="_blank" rel="noreferrer">{children}</a> : <>{children}</>;
}

export function State({ children, error = false }: { children: ReactNode; error?: boolean }) {
  return <div className={error ? "state state-error" : "state"} role={error ? "alert" : "status"}>{children}</div>;
}

export function Badge({ value }: { value: string }) {
  const className = value === "fresh" || value === "open" ? "badge positive" :
    ["stale", "tentative", "pending_metadata", "partial", "reported", "unavailable"].includes(value) ? "badge caution" : "badge";
  return <span className={className}>{value.replaceAll("_", " ")}</span>;
}

const labels = { earnings: "Earnings", macro: "Macro", unlocks: "Token unlock", protocol: "Upgrade", news: "Watchlist news" };

export function EventList({ items, timezone }: { items: CalendarEvent[]; timezone: string }) {
  if (!items.length) return <State>No events in this date range.</State>;
  return <ul className="rows">
    {items.map(item => {
      const date = dateLabel(item.date, timezone);
      const until = item.end_date && item.end_date !== item.date ? `–${dateLabel(item.end_date, timezone)}` : "";
      const title = item.title || item.ticker || item.token_canonical_id || labels[item.type];
      const time = item.at_utc || item.report_at_utc;
      return <li className="data-row event-row" key={`${item.type}:${item.id}`}>
        <div className="event-date"><strong>{date}{until}</strong>
          <span>{time ? timeLabel(time, timezone) : "Date only"}</span></div>
        <div className="row-main"><strong><External url={item.source_url}>{title}</External></strong>
          <span>{item.event_type === "governance_vote" ? "Vote deadline" : labels[item.type]}{item.amount_decimal_text && item.amount_unit
            ? ` · ${item.amount_decimal_text} ${item.amount_unit}` : ""}</span></div>
        <Badge value={item.status} />
      </li>;
    })}
  </ul>;
}
