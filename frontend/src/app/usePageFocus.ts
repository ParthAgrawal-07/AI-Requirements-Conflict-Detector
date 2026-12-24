import { useEffect, useRef } from "react";
import type { RefObject } from "react";
import { useLocation } from "react-router-dom";

/** After a move to another page, focus goes to its content (WCAG 2.4.3). Without this the keyboard
 *  stays on the menu link, and a screen reader says nothing about the page that opened. A page
 *  that already put focus on one of its own fields keeps it. Filters and tabs change only the
 *  query, so they never move focus. */
export function usePageFocus(content: RefObject<HTMLElement>) {
  const { pathname } = useLocation();
  const shown = useRef(pathname);
  useEffect(() => {
    if (shown.current === pathname) return;
    shown.current = pathname;
    const element = content.current;
    if (element && !element.contains(document.activeElement)) element.focus({ preventScroll: true });
  }, [content, pathname]);
}
