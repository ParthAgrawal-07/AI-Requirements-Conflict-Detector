import { useEffect, useMemo, useRef, useState } from "react";
import type { GraphEdge, GraphNode, NodePlacement } from "./api";
import { arrangeAll, settle, type Point } from "./layout";

const toList = (places: ReadonlyMap<string, Point>): NodePlacement[] =>
  [...places].map(([requirement_id, point]) => ({ requirement_id, ...point }));

/** Where every requirement of the project stands. What nobody has placed yet gets a place, which is
 *  saved so everyone sees the same map; ``save`` is null for a reader and for a map of the past. */
export function useMapLayout(
  nodes: readonly GraphNode[],
  edges: readonly GraphEdge[],
  save: ((positions: NodePlacement[]) => void) | null,
) {
  const { places, fresh } = useMemo(() => settle(nodes, edges), [nodes, edges]);
  const [before, setBefore] = useState<NodePlacement[] | null>(null);
  const [tidied, setTidied] = useState(0);

  const saved = useRef(""); // once each, also when saving fails
  useEffect(() => {
    if (!save || fresh.size === 0) return;
    const key = JSON.stringify([...fresh]);
    if (saved.current === key) return;
    saved.current = key;
    save(toList(fresh));
  }, [fresh, save]);

  return {
    places,
    /** Counts up each time the whole layout changes, for the view to follow it. */
    tidied,
    tidy: save
      ? () => {
          setBefore(toList(places));
          setTidied((count) => count + 1);
          save(toList(arrangeAll(nodes, edges)));
        }
      : null,
    undo:
      save && before
        ? () => {
            setBefore(null);
            setTidied((count) => count + 1);
            save(before);
          }
        : null,
  };
}
