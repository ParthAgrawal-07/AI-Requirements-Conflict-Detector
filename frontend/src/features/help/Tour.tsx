import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Button } from "../../components/Button";

const DONE = "rcd.tour";
const START = "rcd:tour";

// Where each thing is: the end of its link in the menu, or a class of the top bar.
const STOPS = [
  { at: '.sidebar a[href$="/requirements"]', title: "Requirements", text: "Everything your documents ask for, one line each. Upload a PDF or Word file on Home, or write one with New requirement." },
  { at: '.sidebar a[href$="/review"]', title: "Review Center", text: "What the analysis found: conflicts, duplicates, gaps. One at a time, you confirm or dismiss it. Nothing changes without a person." },
  { at: '.sidebar a[href$="/changes"]', title: "Change requests", text: "The way to change a requirement. The owners see the new wording next to the old one, and what else it touches." },
  { at: '.sidebar a[href$="/map"]', title: "Map", text: "All requirements and how they hang together. Choose one to see only what is related to it." },
  { at: ".goto-trigger", title: "Go to…", text: "Ctrl+K (⌘K on a Mac) opens any page or requirement by its name, from anywhere." },
  { at: '.sidebar a[href="/help"]', title: "Help", text: "What each screen and word means. You can start this tour again there." },
];

function taken(): boolean {
  try {
    return localStorage.getItem(DONE) !== null;
  } catch {
    return true; // nothing can be remembered: do not offer it on every visit
  }
}

function remember(): void {
  try {
    localStorage.setItem(DONE, "done");
  } catch {
    // offered never, see above
  }
}

export const startTour = () => window.dispatchEvent(new Event(START));

/** One line on Home, until the tour was taken or turned down on this device. It never opens itself. */
export function TourOffer() {
  const [hidden, setHidden] = useState(taken);
  if (hidden) return null;
  const close = () => {
    remember();
    setHidden(true);
  };
  return (
    <p className="tour-offer">
      <span>New here? A one-minute tour shows where things are.</span>
      <Button size="sm" onClick={() => { close(); startTour(); }}>Show me</Button>
      <Button size="sm" variant="ghost" onClick={close}>No thanks</Button>
    </p>
  );
}

/** The tour (NFR-15): a small card next to each menu entry in turn. The page stays usable; Escape or
 *  "End tour" closes it. Entries this person or this screen does not have are left out, except on a
 *  phone, where the menu is folded away and the card only tells about them. */
export function Tour() {
  const [stops, setStops] = useState<typeof STOPS>([]);
  const [index, setIndex] = useState(0);
  const card = useRef<HTMLDivElement>(null);
  const before = useRef<HTMLElement | null>(null);
  const stop = stops[index];

  useEffect(() => {
    const start = () => {
      const menu = document.querySelector(".sidebar");
      before.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      setStops(menu ? STOPS.filter(({ at }) => document.querySelector(at)) : STOPS);
      setIndex(0);
    };
    window.addEventListener(START, start);
    return () => window.removeEventListener(START, start);
  }, []);

  const end = () => {
    remember();
    setStops([]);
    before.current?.focus();
  };

  useEffect(() => {
    if (!stop) return;
    const target = document.querySelector<HTMLElement>(stop.at);
    const place = () => {
      const box = card.current;
      if (!box) return;
      const spot = target?.getBoundingClientRect();
      const right = spot ? spot.right + 14 : 0;
      if (!spot || right + box.offsetWidth > window.innerWidth) {
        // No room beside it: under it in the top bar, at the bottom of the screen otherwise.
        box.style.left = `${Math.max(12, spot ? spot.right - box.offsetWidth : (window.innerWidth - box.offsetWidth) / 2)}px`;
        box.style.top = spot && spot.top < 80 ? `${spot.bottom + 10}px` : `${window.innerHeight - box.offsetHeight - 16}px`;
        return;
      }
      box.style.left = `${right}px`;
      box.style.top = `${Math.max(12, Math.min(spot.top - 12, window.innerHeight - box.offsetHeight - 12))}px`;
    };
    target?.scrollIntoView?.({ block: "nearest" });
    target?.classList.add("tour-target");
    place();
    card.current?.focus();
    window.addEventListener("resize", place);
    return () => {
      target?.classList.remove("tour-target");
      window.removeEventListener("resize", place);
    };
  }, [stop]);

  if (!stop) return null;
  const last = index === stops.length - 1;
  return createPortal(
    <div
      ref={card}
      className="tour-card"
      role="dialog"
      aria-labelledby="tour-title"
      aria-describedby="tour-text"
      tabIndex={-1}
      onKeyDown={(event) => event.key === "Escape" && end()}
    >
      <p className="muted small">{index + 1} of {stops.length}</p>
      <h2 id="tour-title">{stop.title}</h2>
      <p id="tour-text">{stop.text}</p>
      <div className="row-actions">
        {!last && <Button size="sm" variant="ghost" onClick={end}>End tour</Button>}
        {index > 0 && <Button size="sm" onClick={() => setIndex(index - 1)}>Back</Button>}
        <Button size="sm" variant="primary" onClick={() => (last ? end() : setIndex(index + 1))}>{last ? "Done" : "Next"}</Button>
      </div>
    </div>,
    document.body,
  );
}
