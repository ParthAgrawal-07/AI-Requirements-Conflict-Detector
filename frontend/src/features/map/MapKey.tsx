import type { EdgeKind, GraphEdge } from "./api";

export interface MapKeyProps {
  /** The relationships and findings of the requirements on the map, before this key hides any. */
  edges: readonly GraphEdge[];
  hidden: ReadonlySet<EdgeKind>;
  onToggle: (kinds: EdgeKind[]) => void;
  unrelated: number;
  showUnrelated: boolean;
  onUnrelated: () => void;
}

const LINES: { kinds: EdgeKind[]; label: string; sample: string }[] = [
  { kinds: ["conflict"], label: "Conflicts", sample: "key-conflict" },
  { kinds: ["duplicate"], label: "Possible duplicates", sample: "key-duplicate" },
  { kinds: ["depends_on"], label: "Dependencies", sample: "key-depends" },
  { kinds: ["link"], label: "Links people added", sample: "key-link" },
];

/** What the lines mean and how many there are; each part of the key also turns its lines on and
 *  off (US-14). What the project has none of is left out. */
export function MapKey({ edges, hidden, onToggle, unrelated, showUnrelated, onUnrelated }: MapKeyProps) {
  const lines = LINES.map((line) => ({
    ...line,
    count: edges.filter((edge) => line.kinds.includes(edge.kind) && edge.source !== edge.target).length,
  })).filter((line) => line.count > 0);
  if (lines.length === 0) return null;
  return (
    <div className="map-key" role="group" aria-label="What the lines mean. Press one to hide or show it.">
      {lines.map(({ kinds, label, sample, count }) => (
        <button
          key={label}
          type="button"
          className="map-key-item"
          aria-pressed={!kinds.every((kind) => hidden.has(kind))}
          onClick={() => onToggle(kinds)}
        >
          <span className={`key-line ${sample}`} aria-hidden="true" />
          {label} <span className="map-key-count">{count}</span>
        </button>
      ))}
      {unrelated > 0 && (
        <button type="button" className="map-key-item" aria-pressed={showUnrelated} onClick={onUnrelated}>
          <span className="key-card" aria-hidden="true" />
          Without a line <span className="map-key-count">{unrelated}</span>
        </button>
      )}
    </div>
  );
}
