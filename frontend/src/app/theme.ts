// Light or dark (Parth — NFR-29). "device" follows the computer or phone; a choice is kept in this
// browser. index.html sets the same attribute before the first paint, so nothing flashes.

import { useSyncExternalStore } from "react";

export type ThemeChoice = "device" | "light" | "dark";
export type Theme = "light" | "dark";

const KEY = "rcd.theme"; // also in index.html
const listeners = new Set<() => void>();

function deviceTheme(): MediaQueryList | undefined {
  return window.matchMedia?.("(prefers-color-scheme: dark)");
}

export function themeChoice(): ThemeChoice {
  try {
    const kept = window.localStorage.getItem(KEY);
    return kept === "light" || kept === "dark" ? kept : "device";
  } catch {
    return "device"; // storage switched off
  }
}

function apply(): void {
  const choice = themeChoice();
  const theme = choice === "device" ? (deviceTheme()?.matches ? "dark" : "light") : choice;
  document.documentElement.dataset.theme = theme;
  listeners.forEach((listener) => listener());
}

export function setTheme(choice: ThemeChoice): void {
  try {
    if (choice === "device") window.localStorage.removeItem(KEY);
    else window.localStorage.setItem(KEY, choice);
  } catch {
    // It holds until the page is loaded again.
    document.documentElement.dataset.theme = choice;
    listeners.forEach((listener) => listener());
    return;
  }
  apply();
}

/** Follow the device and the other tabs. Returns how to stop. */
export function startTheme(): () => void {
  apply();
  const device = deviceTheme();
  const onStorage = (event: StorageEvent) => {
    if (event.key === KEY || event.key === null) apply();
  };
  device?.addEventListener("change", apply);
  window.addEventListener("storage", onStorage);
  return () => {
    device?.removeEventListener("change", apply);
    window.removeEventListener("storage", onStorage);
  };
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** What is on the screen now. */
export function useTheme(): Theme {
  return useSyncExternalStore(subscribe, () =>
    document.documentElement.dataset.theme === "dark" ? "dark" : "light",
  );
}

export function useThemeChoice(): ThemeChoice {
  return useSyncExternalStore(subscribe, themeChoice);
}
