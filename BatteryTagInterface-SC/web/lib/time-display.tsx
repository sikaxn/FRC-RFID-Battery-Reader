"use client";

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import type { TimeMode } from "@/lib/types";

const TimeDisplayContext = createContext<{
  mode: TimeMode;
  setMode: (mode: TimeMode) => void;
} | null>(null);

export function TimeDisplayProvider({ children }: { children: ReactNode }) {
  const [mode, updateMode] = useState<TimeMode>("utc");

  useEffect(() => {
    try {
      if (window.localStorage.getItem("battery-tracker-time-mode") === "local") updateMode("local");
    } catch { /* Keep UTC if browser storage is unavailable. */ }
  }, []);

  const setMode = useCallback((next: TimeMode) => {
    updateMode(next);
    try { window.localStorage.setItem("battery-tracker-time-mode", next); } catch { /* Display still changes. */ }
  }, []);

  return <TimeDisplayContext.Provider value={{ mode, setMode }}>{children}</TimeDisplayContext.Provider>;
}

export function useTimeDisplay() {
  const value = useContext(TimeDisplayContext);
  if (!value) throw new Error("Time display provider is missing");
  return value;
}
