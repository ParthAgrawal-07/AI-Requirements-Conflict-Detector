import { useEffect, useLayoutEffect, useReducer, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";

/** Short tables are drawn whole, so the browser's own search finds everything in them. */
export const WINDOW_AFTER = 100;
const ESTIMATED_ROW = 48;
const HEADER_ROWS = 1;

export interface LongTableBodyProps<Item> {
  items: Item[];
  columns: number;
  itemKey: (item: Item) => string;
  /** The cells of a row. */
  children: (item: Item) => ReactNode;
}

/** A `<tbody>` that draws only the rows near the screen (NFR-02). The rows before and after are one
 *  empty row each, as high as they are, so the page scrolls as if all were there. Each row says its
 *  number, for a screen reader; give the table `aria-rowcount={rowCount(items.length)}`. */
export function LongTableBody<Item>({ items, columns, itemKey, children }: LongTableBodyProps<Item>) {
  const windowed = items.length > WINDOW_AFTER;
  const body = useRef<HTMLTableSectionElement>(null);
  const [above, setAbove] = useState(0); // from the top of the scrolling area to the first row
  const [, look] = useReducer((count: number) => count + 1, 0);

  // The page scrolls inside the shell's content area, and the map inside itself in full screen.
  const scroller = () => {
    const whole = document.fullscreenElement;
    if (whole instanceof HTMLElement && whole.contains(body.current)) return whole;
    return body.current?.closest<HTMLElement>("main") ?? null;
  };
  const rows = useVirtualizer({
    count: windowed ? items.length : 0,
    getScrollElement: scroller,
    getItemKey: (index) => itemKey(items[index]),
    estimateSize: () => ESTIMATED_ROW,
    overscan: 12,
    scrollMargin: above,
  });

  useEffect(() => {
    document.addEventListener("fullscreenchange", look);
    return () => document.removeEventListener("fullscreenchange", look);
  }, []);

  // After every render: what stands above the table may have changed its height. It settles, because
  // the state only changes when the table has really moved.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useLayoutEffect(() => {
    const area = scroller();
    if (!windowed || !area || !body.current) return;
    const top = body.current.getBoundingClientRect().top - area.getBoundingClientRect().top + area.scrollTop;
    if (Math.abs(top - above) > 1) setAbove(top);
  });

  if (!windowed) {
    return <tbody>{items.map((item) => <tr key={itemKey(item)}>{children(item)}</tr>)}</tbody>;
  }
  const drawn = rows.getVirtualItems();
  const before = drawn.length > 0 ? drawn[0].start - above : 0;
  const after = drawn.length > 0 ? rows.getTotalSize() - (drawn[drawn.length - 1].end - above) : rows.getTotalSize();
  const gap = (height: number) =>
    height > 0 && (
      <tr aria-hidden="true">
        <td colSpan={columns} style={{ height, padding: 0, border: 0 }} />
      </tr>
    );
  return (
    <tbody ref={body}>
      {gap(before)}
      {drawn.map((row) => (
        <tr key={row.key} ref={rows.measureElement} data-index={row.index} aria-rowindex={row.index + 1 + HEADER_ROWS}>
          {children(items[row.index])}
        </tr>
      ))}
      {gap(after)}
    </tbody>
  );
}

/** For `aria-rowcount`: only when some rows are not drawn. */
export function rowCount(items: number): number | undefined {
  return items > WINDOW_AFTER ? items + HEADER_ROWS : undefined;
}
