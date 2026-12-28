import { useLayoutEffect, useRef } from "react";
import type { RefObject } from "react";
import { useLocation, useNavigationType } from "react-router-dom";

const STORE = "rcd.scroll";
const KEPT = 50;
const PATIENCE_MS = 5_000;
const LOOK_EVERY_MS = 50;

// Where each entry of the browser's history was scrolled to. Kept for a reload of the tab too.
const positions = new Map<string, number>(read());

function read(): [string, number][] {
  try {
    return JSON.parse(sessionStorage.getItem(STORE) ?? "[]") as [string, number][];
  } catch {
    return []; // storage is off, or holds something else
  }
}

function keep(): void {
  try {
    sessionStorage.setItem(STORE, JSON.stringify([...positions].slice(-KEPT)));
  } catch {
    // Back still works in this tab; only a reload starts at the top.
  }
}

/** Back and Forward return to where the reader was; a page that is opened starts at its top. The
 *  browser does this by itself only when the window scrolls, and here the content area does. A change
 *  of filters or tabs (same page, new query) leaves the position alone. */
export function useScrollPosition(content: RefObject<HTMLElement>): void {
  const { key, pathname, hash } = useLocation();
  const how = useNavigationType();
  const shown = useRef<string | null>(null);
  const restoring = useRef(false);

  useLayoutEffect(() => {
    const samePage = shown.current === pathname;
    shown.current = pathname;
    const element = content.current;
    if (!element || hash) return;
    if (how !== "POP") {
      if (!samePage) element.scrollTop = 0;
      return;
    }
    const wanted = positions.get(key) ?? (samePage ? null : 0);
    if (wanted === null) return;

    // The page may still be loading what makes it long enough. Look again until it is there, the
    // reader does something, or it takes too long.
    const until = Date.now() + PATIENCE_MS;
    const timer = window.setInterval(() => place(), LOOK_EVERY_MS);
    const stop = () => {
      restoring.current = false;
      window.clearInterval(timer);
      for (const event of ["wheel", "touchstart", "pointerdown", "keydown"]) window.removeEventListener(event, stop);
    };
    const place = () => {
      element.scrollTop = wanted;
      if (Math.abs(element.scrollTop - wanted) < 2 || Date.now() > until) stop();
    };
    restoring.current = true;
    for (const event of ["wheel", "touchstart", "pointerdown", "keydown"]) {
      window.addEventListener(event, stop, { passive: true });
    }
    place();
    return stop;
  }, [content, key, pathname, hash, how]);

  // A layout effect: moving to the new page's top reports a scroll before other effects run, and that
  // must not be noted for the page just left.
  useLayoutEffect(() => {
    const element = content.current;
    if (!element) return;
    const note = () => {
      if (restoring.current) return;
      positions.delete(key); // the newest last, so the oldest go first
      positions.set(key, element.scrollTop);
    };
    element.addEventListener("scroll", note, { passive: true });
    window.addEventListener("pagehide", keep);
    return () => {
      element.removeEventListener("scroll", note);
      window.removeEventListener("pagehide", keep);
    };
  }, [content, key]);
}
