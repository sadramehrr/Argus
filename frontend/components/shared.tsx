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

const labels = { earnings: "Earnings", macro: "Macro", unlocks: "Token unlock", protocol: "Upgrade", news: "Watchlist news", ipo: "IPO" };
const offerSize = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 2 });
const weekday = new Intl.DateTimeFormat("en-GB", { weekday: "long", timeZone: "UTC" });
const agendaDate = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });

function eventDetails(item: CalendarEvent) {
  return [
    item.event_type === "governance_vote" ? "Vote deadline" : labels[item.type],
    item.amount_decimal_text && item.amount_unit ? `${item.amount_decimal_text} ${item.amount_unit}` : null,
    item.offer_amount_usd != null ? `${offerSize.format(item.offer_amount_usd)} offering` : null,
  ].filter(Boolean).join(" · ");
}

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
          <span>{time ? timeLabel(time, timezone) : item.session_label ?? "Date only"}</span></div>
        <div className="row-main"><strong><External url={item.source_url}>{title}</External></strong>
          <span>{eventDetails(item)}</span></div>
        <Badge value={item.status} />
      </li>;
    })}
  </ul>;
}

export function CalendarAgenda({ items, timezone }: { items: CalendarEvent[]; timezone: string }) {
  if (!items.length) return <State>No events in this date range.</State>;
  const days = new Map<string, CalendarEvent[]>();
  for (const item of items) {
    const events = days.get(item.date);
    if (events) events.push(item);
    else days.set(item.date, [item]);
  }
  return <div className="calendar-agenda">
    {Array.from(days, ([day, events]) => {
      const date = new Date(day);
      return <section className="calendar-day" aria-labelledby={`calendar-${day}`} key={day}>
        <h2 id={`calendar-${day}`}>
          <time dateTime={day}><span>{weekday.format(date)}</span>{agendaDate.format(date)}</time>
        </h2>
        <ul className="calendar-day-events">
          {events.map(item => {
            const time = item.at_utc || item.report_at_utc;
            const endDate = item.end_date && item.end_date > day ? item.end_date : null;
            const title = item.title || item.ticker || item.token_canonical_id || labels[item.type];
            return <li className="calendar-event" key={`${item.type}:${item.id}`}>
              <div className="calendar-event-meta">
                <span>{eventDetails(item)}</span>
                {item.status === "tentative" && <Badge value={item.status} />}
              </div>
              <h3><External url={item.source_url}>{title}</External></h3>
              <p>{time ? <time dateTime={time}>{timeLabel(time, timezone)}</time> : item.session_label ?? "Time not announced"}
                {endDate && <> · Through <time dateTime={endDate}>{agendaDate.format(new Date(endDate))}</time></>}
              </p>
            </li>;
          })}
        </ul>
      </section>;
    })}
  </div>;
}
