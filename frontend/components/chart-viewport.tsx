"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

export function ChartViewport({ children }: { children: ReactNode }) {
  const viewport = useRef<HTMLDivElement>(null);
  const [fullscreen, setFullscreen] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const active = fullscreen || expanded;

  useEffect(() => {
    function update() {
      setFullscreen(document.fullscreenElement === viewport.current);
    }
    document.addEventListener("fullscreenchange", update);
    return () => document.removeEventListener("fullscreenchange", update);
  }, []);

  useEffect(() => {
    if (!expanded) return;
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    function close(event: KeyboardEvent) {
      if (event.key === "Escape") setExpanded(false);
    }
    document.addEventListener("keydown", close);
    return () => {
      document.body.style.overflow = previous;
      document.removeEventListener("keydown", close);
    };
  }, [expanded]);

  async function toggle() {
    if (expanded) {
      setExpanded(false);
      return;
    }
    if (fullscreen) {
      await document.exitFullscreen();
      return;
    }
    try {
      if (viewport.current?.requestFullscreen) {
        await viewport.current.requestFullscreen();
        return;
      }
    } catch {
      // Some browsers restrict fullscreen inside an embedded app.
    }
    setExpanded(true);
  }

  const label = active ? "Exit full screen" : "Full screen";
  return <div ref={viewport} className="chart-viewport" data-expanded={expanded || undefined}>
    <div className="chart-content">{children}</div>
    <button className="chart-expand" type="button" aria-label={label} title={label} onClick={() => void toggle()}>
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor"
        strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d={active ? "M4 9h5V4m11 5h-5V4M4 15h5v5m11-5h-5v5"
          : "M9 4H4v5m11-5h5v5M4 15v5h5m11-5v5h-5"} />
      </svg>
    </button>
  </div>;
}
