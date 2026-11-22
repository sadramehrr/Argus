"use client";

import { useState } from "react";
import { api, dateLabel, errorText, timeLabel, type Notice, type Page } from "../lib/api";
import { useResource } from "../lib/use-resource";
import { Badge, External, State } from "./shared";

const sections = {
  news: { name: "News", path: "/news" },
  alerts: { name: "Alerts", path: "/alerts" },
  security: { name: "Security", path: "/security-incidents" },
  protocol: { name: "Protocol", path: "/protocol-events" },
};

type Section = keyof typeof sections;

function dateFor(item: Notice) {
  return item.event_at_utc || item.occurred_at_utc || item.discovered_at_utc
    || (item.type === "governance_vote" ? item.ends_at_utc : item.starts_at_utc)
    || item.published_at_utc || item.source_published_at_utc || item.created_at_utc;
}

export function NoticeRows({ items, zone, onAlert, busy }: {
  items: Notice[]; zone: string;
  onAlert?: (id: number, status: "read" | "dismissed" | "new") => void;
  busy?: boolean;
}) {
  return <ul className="rows">{items.map(item => {
    const at = dateFor(item);
    const status = item.incident_status || item.status || item.category;
    const type = item.type === "governance_vote" ? "Governance vote" : item.type === "upgrade" ? "Upgrade" : null;
    const details = [
      at ? `${dateLabel(at, zone)} · ${timeLabel(at, zone)}` : null,
      type,
      item.source_name?.replaceAll("_", " "),
      item.match_confidence === "alias" ? "Alias match" : null,
    ].filter(Boolean).join(" · ");
    const evidence = item.evidence_urls_json?.filter(url => url !== item.source_url) ?? [];
    return <li className="data-row notice-row" key={item.id}>
      <div className="row-main">
        <strong><External url={item.source_url}>{item.title || item.headline}</External></strong>
        {details && <span>{details}</span>}
        {evidence.length > 0 && <details className="evidence"><summary>Evidence</summary>
          <ul>{evidence.map((url, index) => <li key={url}><External url={url}>Source {index + 1}</External></li>)}</ul>
        </details>}
      </div>
      <div className="notice-actions">
        {status && <Badge value={status} />}
        {onAlert && item.status === "new" && <button className="text-button" disabled={busy}
          onClick={() => onAlert(item.id, "read")}>Mark read</button>}
        {onAlert && item.status === "dismissed" && <button className="text-button" disabled={busy}
          onClick={() => onAlert(item.id, "new")}>Restore</button>}
        {onAlert && item.status !== "dismissed" && <button className="text-button" disabled={busy}
          onClick={() => onAlert(item.id, "dismissed")}>Dismiss</button>}
      </div>
    </li>;
  })}</ul>;
}

export function NewsPanel({ zone }: { zone: string }) {
  const [section, setSection] = useState<Section>("news");
  const [alertView, setAlertView] = useState("");
  const [source, setSource] = useState("");
  const [offset, setOffset] = useState(0);
  const [mutation, setMutation] = useState({ busy: false, error: "" });
  const params = new URLSearchParams({ limit: "20", offset: String(offset) });
  if (section === "alerts" && alertView) params.set("status", alertView);
  if (section === "news" && source) params.set("source", source);
  const resource = useResource<Page<Notice> & { available_sources?: string[] }>(`${sections[section].path}?${params}`, 60_000);
  const sources = resource.data?.available_sources ?? (source ? [source] : []);

  async function changeAlert(id: number, status: "read" | "dismissed" | "new") {
    setMutation({ busy: true, error: "" });
    try {
      await api(`/alerts/${id}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status }),
      });
      setMutation({ busy: false, error: "" });
      resource.reload();
    } catch (error) { setMutation({ busy: false, error: errorText(error) }); }
  }

  const coverage = resource.data?.coverage;
  return <section className="panel">
    <div className="panel-head">
      <div className="segmented" role="group" aria-label="News and alerts sections">
        {(Object.keys(sections) as Section[]).map(key => <button key={key} aria-pressed={section === key}
          onClick={() => { setSection(key); setOffset(0); }}>{sections[key].name}</button>)}
      </div>
      {section === "news" && sources.length > 0 && <label className="inline-label">Source<select value={source}
        onChange={event => { setSource(event.target.value); setOffset(0); }}>
        <option value="">All sources</option>
        {sources.map(name => <option key={name} value={name}>{name.replaceAll("_", " ")}</option>)}
      </select></label>}
      {section === "alerts" && <label className="inline-label">Status<select value={alertView}
        onChange={event => { setAlertView(event.target.value); setOffset(0); }}>
        <option value="">Inbox</option><option value="new">New</option><option value="read">Read</option>
        <option value="dismissed">Dismissed</option>
      </select></label>}
    </div>
    {resource.pending && <State>Loading {sections[section].name.toLowerCase()}…</State>}
    {resource.error && <State error>{resource.error} <button className="text-button" onClick={resource.reload}>Retry</button></State>}
    {mutation.error && <State error>{mutation.error}</State>}
    {coverage === "stale" && <State>Showing saved records. The source has not refreshed.</State>}
    {coverage === "partial" && <State>Some configured sources are unavailable.</State>}
    {resource.data?.items.length === 0 && <State>{
      coverage === "not_collected" ? "Collection has not run yet."
      : coverage === "unavailable" ? "No source data is available. Check Data sources in Overview."
      : "Nothing to show."
    }</State>}
    {resource.data && <NoticeRows items={resource.data.items} zone={zone}
      onAlert={section === "alerts" ? (id, status) => void changeAlert(id, status) : undefined}
      busy={mutation.busy} />}
    {(offset > 0 || resource.data?.next_offset != null) && <div className="panel-foot">
      <button className="secondary" disabled={!offset} onClick={() => setOffset(Math.max(0, offset - 20))}>Previous</button>
      <button className="secondary" disabled={resource.data?.next_offset == null}
        onClick={() => setOffset(resource.data?.next_offset ?? offset)}>Next</button>
    </div>}
  </section>;
}
