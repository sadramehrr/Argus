"use client";

import { useCallback, useEffect, useState } from "react";
import { api, errorText } from "./api";

export const MARKET_REFRESH_MS = 60_000;

export function useResource<T>(path: string | null, poll?: number) {
  const [generation, setGeneration] = useState(0);
  const [value, setValue] = useState<{ path: string; data?: T; error?: string }>();
  const reload = useCallback(() => setGeneration(number => number + 1), []);

  useEffect(() => {
    if (!path) return;
    let controller: AbortController;
    const refresh = async () => {
      controller?.abort();
      controller = new AbortController();
      const signal = controller.signal;
      try {
        const data = await api<T>(path, { signal });
        if (!signal.aborted) setValue({ path, data });
      } catch (error) {
        if (!signal.aborted) {
          setValue(previous => ({
            path, data: previous?.path === path ? previous.data : undefined, error: errorText(error),
          }));
        }
      }
    };
    void refresh();
    const timer = poll ? window.setInterval(() => {
      if (!document.hidden) void refresh();
    }, poll) : undefined;
    return () => {
      controller?.abort();
      window.clearInterval(timer);
    };
  }, [path, generation, poll]);

  const current = value?.path === path ? value : undefined;
  return { data: current?.data, error: current?.error, pending: !!path && !current, reload };
}
