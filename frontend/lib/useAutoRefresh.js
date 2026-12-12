"use client";
import { useEffect, useRef } from "react";

// Calls refresh() every `ms` while the tab is visible, and once when you come back to it.
// The page keeps showing the old data while new data loads, so nothing flickers.
export default function useAutoRefresh(refresh, ms) {
  const latest = useRef(refresh);
  useEffect(() => {
    latest.current = refresh;
  }, [refresh]);

  useEffect(() => {
    if (!ms) return;
    const tick = () => document.visibilityState === "visible" && latest.current();
    const timer = setInterval(tick, ms);
    document.addEventListener("visibilitychange", tick);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [ms]);
}
