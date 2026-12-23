import { useEffect, useRef, useState } from "react";

const STORE = "rcd.review-shortcuts";

/** Single-key shortcuts that never fire while somebody types, with Ctrl, Alt or Cmd held, or over
 *  an open dialog. They can be switched off, for people whose input tools send single letters
 *  (WCAG 2.1.4); Escape always works. */
export function useShortcuts(keys: Record<string, () => void>) {
  const [enabled, setEnabled] = useState(() => localStorage.getItem(STORE) !== "off");
  const latest = useRef(keys);
  latest.current = keys;

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return;
      if (document.querySelector('[role="dialog"]')) return;
      const target = event.target instanceof HTMLElement ? event.target : null;
      const typing = target?.closest("input:not([type=checkbox]):not([type=radio]), textarea, select, [contenteditable=true]");
      const key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
      if (key !== "Escape" && (typing || !enabled)) return;
      const run = Object.keys(latest.current).includes(key) ? latest.current[key] : undefined;
      if (!run) return;
      event.preventDefault();
      run();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [enabled]);

  const toggle = (on: boolean) => {
    localStorage.setItem(STORE, on ? "on" : "off");
    setEnabled(on);
  };
  return [enabled, toggle] as const;
}
