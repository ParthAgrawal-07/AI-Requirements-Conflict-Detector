// How close together controls and rows stand (Parth, NFR-29). Kept in this browser, like the theme.
// The sizes themselves are tokens: styles/tokens.css, [data-density="compact"].

import { useState } from "react";

export type Density = "comfortable" | "compact";

const KEY = "rcd.density";

function kept(): Density {
  try {
    return window.localStorage.getItem(KEY) === "compact" ? "compact" : "comfortable";
  } catch {
    return "comfortable"; // storage switched off
  }
}

function apply(density: Density): void {
  document.documentElement.dataset.density = density;
}

/** Before the first render, so nothing moves afterwards. */
export function startDensity(): void {
  apply(kept());
}

export function useDensity() {
  const [density, setDensity] = useState(kept);
  const choose = (next: Density) => {
    try {
      window.localStorage.setItem(KEY, next);
    } catch {
      // It holds until the page is loaded again.
    }
    apply(next);
    setDensity(next);
  };
  return [density, choose] as const;
}
