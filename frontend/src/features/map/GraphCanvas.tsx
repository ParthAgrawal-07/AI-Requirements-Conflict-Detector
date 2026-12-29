// The map canvas (Abhijeet — US-14; Cytoscape.js, chosen in the Sprint 0 spike for 500 nodes and
// 2,000 edges, NFR-33). The canvas is updated in place: elements are added, changed and removed by
// id, so a delta never re-lays-out the map and nothing jumps (interface design §9 "Stable layout").
// Sprint 6 (Pranshu, US-50): a Preview overlay — edges a change would remove fade, edges it would
// add glow as ghosts, a pre-flight draft is a ghost node — and hover, for the Changes panel.
// Each requirement is a card that can be read where it stands: Cytoscape draws the lines and
// handles the pointer, and one layer of HTML over it, moved and scaled as a whole, holds the cards.

import { useEffect, useMemo, useRef } from "react";
import cytoscape, {
  type Core,
  type ElementDefinition,
  type StylesheetStyle,
} from "cytoscape";
import { useTheme } from "../../app/theme";
import type { EdgeKind, GraphEdge, GraphNode } from "./api";
import type { PreviewOverlay } from "./history";
import { CARD, goesRound } from "./layout";
import { RequirementCard } from "./RequirementCard";

export interface GraphCanvasProps {
  nodes: GraphNode[];
  edges: GraphEdge[];
  /** What each requirement says, for its card. */
  texts?: ReadonlyMap<string, string>;
  pulsing: ReadonlySet<string>;
  focusId: string | null;
  focusDepth: 1 | 2;
  onSelect: (requirementId: string | null) => void;
  /** Called with the place the member dragged a card to; null = nothing can be saved here. */
  onMoved: ((positions: { requirement_id: string; x: number; y: number }[]) => void) | null;
  /** US-50: what a change request or a draft would do, drawn over the map (never saved). */
  preview?: PreviewOverlay | null;
  /** US-55: the node under the pointer (null when it leaves), so the panel can list its changes. */
  onHover?: (requirementId: string | null) => void;
  /** US-50: cluster nodes into boxes by this label (stakeholder group, type, owner); null = none. */
  groupOf?: ((node: GraphNode) => string | null) | null;
  /** What the map is about; when it changes, the view moves to what is now on it. */
  subject?: string | null;
  /** Lay the whole map out afresh; absent where the layout is not shared. */
  onTidy?: (() => void) | null;
  /** Go back to the layout from before the last tidy. */
  onUndoTidy?: (() => void) | null;
}

const NO_TEXTS: ReadonlyMap<string, string> = new Map();

const GHOST = "ghost-";
const CLUSTER = "cluster:";

const EDGE_LABEL: Partial<Record<EdgeKind, string>> = {
  conflict: "conflicts with",
  duplicate: "may duplicate",
  depends_on: "depends on",
};
const GHOST_LABEL: Partial<Record<EdgeKind, string>> = {
  conflict: "conflict with",
  duplicate: "duplicate",
  depends_on: "depend on",
};
const LINK_LABEL: Record<string, string> = {
  depends_on: "depends on",
  refines: "refines",
  related_to: "related to",
};
// Findings still awaiting or past a decision that keeps them; dismissed or merged ones don't glow.
const OPEN: ReadonlySet<GraphEdge["status"]> = new Set(["flagged", "confirmed", "reclassified"]);

/** Nodes and the edges between two requirements. A single-requirement finding is a note on its
 *  card, not a loop. Classes carry everything the stylesheet needs. */
export function toElements(
  nodes: GraphNode[],
  edges: GraphEdge[],
  preview: PreviewOverlay | null = null,
  groupOf: ((node: GraphNode) => string | null) | null = null,
): ElementDefinition[] {
  const parents = new Map<string, string>();
  if (groupOf) {
    for (const node of nodes) {
      const name = groupOf(node);
      if (name) parents.set(node.id, `${CLUSTER}${name}`);
    }
  }
  const ids = new Set(nodes.map((n) => n.id));
  const inConflict = new Set<string>();
  for (const edge of edges) {
    if (
      edge.kind === "conflict" &&
      edge.source !== edge.target &&
      ids.has(edge.source) &&
      ids.has(edge.target) &&
      OPEN.has(edge.status)
    ) {
      inConflict.add(edge.source).add(edge.target);
    }
  }
  return [
    // Cluster boxes first: a parent must exist before its children are added.
    ...[...new Set(parents.values())].map(
      (id): ElementDefinition => ({
        group: "nodes",
        data: { id, label: id.slice(CLUSTER.length) },
        classes: "cluster",
      }),
    ),
    ...nodes.map(
      (node): ElementDefinition => ({
        group: "nodes",
        data: {
          id: node.id,
          label: node.label ?? "—",
          ...(parents.has(node.id) ? { parent: parents.get(node.id) } : {}),
        },
        classes: [
          `state-${node.state.toLowerCase()}`,
          node.is_protected ? "protected" : "",
          node.origin === "post" ? "posted" : "",
          inConflict.has(node.id) ? "in-conflict" : "",
          preview?.affectedNodeIds.has(node.id) ? "preview-affected" : "",
          preview?.removedNodeIds.has(node.id) ? "preview-removed" : "",
        ]
          .filter(Boolean)
          .join(" "),
        position: node.x !== null && node.y !== null ? { x: node.x, y: node.y } : undefined,
      }),
    ),
    ...edges
      .filter((e) => e.source !== e.target && ids.has(e.source) && ids.has(e.target))
      .map(
        (edge): ElementDefinition => ({
          group: "edges",
          data: {
            id: edge.id,
            source: edge.source,
            target: edge.target,
            label: EDGE_LABEL[edge.kind] ?? LINK_LABEL[edge.link_kind ?? ""] ?? "related to",
          },
          classes:
            `kind-${edge.kind} status-${edge.status}${edge.severity === "high" ? " high" : ""}` +
            `${edge.link_kind ? ` human link-${edge.link_kind}` : ""}` +
            `${preview?.fadingEdgeIds.has(edge.id) ? " preview-fade" : ""}`,
        }),
      ),
    ...ghosts(preview, ids),
  ];
}

/** The overlay's own elements: a ghost node for a draft, ghost edges for what would appear. */
function ghosts(preview: PreviewOverlay | null, ids: Set<string>): ElementDefinition[] {
  if (!preview) return [];
  const result: ElementDefinition[] = [];
  const known = new Set(ids);
  if (preview.ghostNode) {
    known.add(preview.ghostNode.id);
    result.push({
      group: "nodes",
      data: { id: preview.ghostNode.id, label: preview.ghostNode.label },
      classes: "preview-ghost",
    });
  }
  preview.ghostEdges.forEach((edge, index) => {
    if (edge.source === edge.target || !known.has(edge.source) || !known.has(edge.target)) return;
    result.push({
      group: "edges",
      data: { id: `${GHOST}${index}`, source: edge.source, target: edge.target, label: `would ${GHOST_LABEL[edge.kind] ?? "relate to"}` },
      classes: `kind-${edge.kind} preview-ghost`,
    });
  });
  return result;
}

// Cytoscape cannot read CSS variables, so the stylesheet is built from the design tokens when the
// graph mounts (light values are the fallback, e.g. in jsdom). The map then follows the theme.
const TOKEN_FALLBACK = {
  sheet: "#ffffff",
  sunken: "#f4f6f8",
  ink: "#17202b",
  inkSoft: "#4f5c6b",
  inkFaint: "#5f6b78",
  line: "#c3ccd5",
  accent: "#2b59c3",
  accentSoft: "#e9effc",
  approved: "#1d7a4e",
  approvedSoft: "#e6f4ec",
  proposed: "#94610a",
  proposedSoft: "#fbf3e2",
  conflict: "#ae3219",
  conflictSoft: "#fdece7",
  duplicate: "#0d7680",
};
type GraphTokens = typeof TOKEN_FALLBACK;

const TOKEN_VARS: Record<keyof GraphTokens, string> = {
  sheet: "--paper-raised",
  sunken: "--paper-sunken",
  ink: "--ink",
  inkSoft: "--ink-soft",
  inkFaint: "--ink-faint",
  line: "--line-strong",
  accent: "--accent",
  accentSoft: "--accent-soft",
  approved: "--approved",
  approvedSoft: "--approved-soft",
  proposed: "--proposed",
  proposedSoft: "--proposed-soft",
  conflict: "--conflict",
  conflictSoft: "--conflict-soft",
  duplicate: "--duplicate",
};

function readTokens(): GraphTokens {
  const computed = getComputedStyle(document.documentElement);
  const tokens = { ...TOKEN_FALLBACK };
  for (const key of Object.keys(TOKEN_VARS) as (keyof GraphTokens)[]) {
    const value = computed.getPropertyValue(TOKEN_VARS[key]).trim();
    if (value) tokens[key] = value;
  }
  return tokens;
}

// The cards are HTML, so the canvas draws nothing for a requirement but the glow of a change. Words
// on every line, its colour AND its style say what it is (never colour alone, NFR-29).
const graphStyle = (t: GraphTokens): StylesheetStyle[] => [
  {
    selector: "node",
    style: { width: CARD.w, height: CARD.h, shape: "round-rectangle", "background-opacity": 0, "border-width": 0, "overlay-opacity": 0 },
  },
  {
    selector: "edge",
    style: {
      width: 2,
      "curve-style": "bezier",
      "control-point-step-size": 56,
      "line-color": t.inkFaint,
      "target-arrow-color": t.inkFaint,
      "arrow-scale": 1.3,
      label: "data(label)",
      "font-family": "Instrument Sans, system-ui, sans-serif",
      "font-size": 13,
      "font-weight": 600,
      "min-zoomed-font-size": 8,
      color: t.inkSoft,
      "text-background-color": t.sheet,
      "text-background-opacity": 1,
      "text-background-padding": "5px",
      "text-background-shape": "roundrectangle",
      "text-border-width": 1,
      "text-border-opacity": 1,
      "text-border-color": t.line,
    },
  },
  {
    selector: "edge.kind-conflict",
    style: { "line-color": t.conflict, width: 3, color: t.conflict, "text-background-color": t.conflictSoft, "text-border-color": t.conflict },
  },
  { selector: "edge.kind-duplicate", style: { "line-color": t.duplicate, "line-style": "dashed", color: t.duplicate } },
  { selector: "edge.kind-depends_on, edge.link-depends_on, edge.link-refines", style: { "target-arrow-shape": "triangle" } },
  { selector: "edge.kind-link", style: { "line-style": "dotted" } },
  { selector: "edge.high", style: { width: 5 } },
  { selector: "edge.round", style: { "curve-style": "unbundled-bezier", "control-point-distances": CARD.w + 90, "control-point-weights": 0.5 } },
  { selector: ".faded", style: { opacity: 0.15 } },
  { selector: "edge.hover-edge", style: { width: 5 } },
  { selector: ".hover-dim", style: { opacity: 0.2 } },
  { selector: "edge.pulse", style: { "overlay-color": t.accent, "overlay-opacity": 0.25, "overlay-padding": 8 } },
  {
    selector: "node.cluster",
    style: {
      label: "data(label)",
      "font-family": "Instrument Sans, system-ui, sans-serif",
      "font-size": 20,
      "font-weight": 600,
      color: t.inkSoft,
      "background-color": t.sunken,
      "background-opacity": 0.6,
      "border-color": t.line,
      "border-width": 1,
      "text-valign": "top",
      "text-halign": "center",
      "text-margin-y": -6,
      padding: "20px",
    },
  },
  {
    selector: "node.preview-ghost",
    style: {
      label: "data(label)",
      "font-family": "Instrument Sans, system-ui, sans-serif",
      "font-size": 16,
      "font-weight": 600,
      color: t.accent,
      "text-valign": "center",
      "background-color": t.accentSoft,
      "background-opacity": 1,
      "border-color": t.accent,
      "border-style": "dashed",
      "border-width": 2,
    },
  },
  { selector: "edge.preview-fade", style: { opacity: 0.15 } },
  { selector: "edge.preview-ghost", style: { "line-style": "dashed", "line-color": t.accent, color: t.accent } },
];

function bend(instance: Core): void {
  instance.batch(() => {
    instance.edges().forEach((edge) => {
      edge.toggleClass("round", goesRound(edge.source().position(), edge.target().position()));
    });
  });
}

function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

// Below this zoom the words on a card are too small to read, and only the IDs are shown, larger.
const READABLE_ZOOM = 0.8;
const FAR_ZOOM = 0.5;
const CLOSEST_ZOOM = 1;
const MARGIN = 32;
// From here on, lines are hidden and the picture is reused while the map moves (NFR-33).
const LARGE = 400;

/** Open on the whole map if it can be read like that, else on its beginning at a readable size;
 *  with a requirement in focus, on that one. */
function openReadable(instance: Core, focusId: string | null): void {
  instance.fit(undefined, MARGIN);
  if (instance.zoom() > CLOSEST_ZOOM) {
    instance.zoom(CLOSEST_ZOOM);
    instance.center();
  }
  if (instance.zoom() >= READABLE_ZOOM) return;
  instance.zoom(READABLE_ZOOM);
  const focus = focusId ? instance.getElementById(focusId) : instance.collection();
  if (focus.nonempty()) {
    instance.center(focus);
    return;
  }
  const related = instance.nodes().filter((node) => node.connectedEdges().nonempty());
  const box = (related.nonempty() ? related : instance.nodes()).boundingBox({ includeLabels: false, includeOverlays: false });
  const wide = box.w * READABLE_ZOOM > instance.width() - 2 * MARGIN;
  instance.pan({
    x: wide ? MARGIN - box.x1 * READABLE_ZOOM : (instance.width() - box.w * READABLE_ZOOM) / 2 - box.x1 * READABLE_ZOOM,
    y: MARGIN - box.y1 * READABLE_ZOOM,
  });
}

export function GraphCanvas({ nodes, edges, texts = NO_TEXTS, pulsing, focusId, focusDepth, onSelect, onMoved, preview = null, onHover, groupOf = null, subject = null, onTidy = null, onUndoTidy = null }: GraphCanvasProps) {
  const container = useRef<HTMLDivElement>(null);
  const layer = useRef<HTMLDivElement>(null);
  const cy = useRef<Core | null>(null);
  const callbacks = useRef({ onSelect, onMoved, onHover });
  callbacks.current = { onSelect, onMoved, onHover };
  const large = useRef(nodes.length + edges.length > LARGE);

  // The cards say what the canvas knows: their place, and the classes that light or dim them.
  const dress = useRef(() => {
    const instance = cy.current;
    if (!instance || !layer.current) return;
    for (const card of layer.current.children) {
      const node = instance.getElementById((card as HTMLElement).dataset.id ?? "");
      if (node.empty()) continue;
      const wanted = `map-card ${node.classes().join(" ")}${node.selected() ? " selected" : ""}`;
      if (card.className !== wanted) card.className = wanted;
      const { x, y } = node.position();
      (card as HTMLElement).style.transform = `translate(${x - CARD.w / 2}px, ${y - CARD.h / 2}px)`;
    }
  });

  useEffect(() => {
    if (!container.current) return;
    const instance = cytoscape({
      container: container.current,
      style: graphStyle(readTokens()),
      wheelSensitivity: 0.3,
      textureOnViewport: large.current,
      hideEdgesOnViewport: large.current,
      minZoom: 0.08,
      maxZoom: 2,
    });

    const follow = () => {
      if (!layer.current) return;
      const { x, y } = instance.pan();
      layer.current.style.transform = `translate(${x}px, ${y}px) scale(${instance.zoom()})`;
      layer.current.classList.toggle("far", instance.zoom() < FAR_ZOOM);
    };
    instance.on("viewport", follow);
    instance.on("drag select unselect", "node", () => dress.current());

    instance.on("tap", "node", (event) => {
      const node = event.target;
      if (node.hasClass("preview-ghost") || node.hasClass("cluster")) return;
      callbacks.current.onSelect(node.id());
    });

    instance.on("tap", (event) => {
      if (event.target === instance) callbacks.current.onSelect(null);
    });

    instance.on("mouseover", "node", (event) => {
      const node = event.target;
      if (node.hasClass("preview-ghost") || node.hasClass("cluster")) {
        callbacks.current.onHover?.(null);
        return;
      }
      callbacks.current.onHover?.(node.id());
      instance.batch(() => {
        instance.elements().removeClass("hovered hover-edge hover-dim");
        node.addClass("hovered");
        node.closedNeighborhood().addClass("hover-edge");
        // A cluster's box holds the cards, so dimming it would dim them too.
        instance.elements().difference(node.closedNeighborhood()).difference(".cluster").addClass("hover-dim");
      });
      dress.current();
    });

    instance.on("mouseout", "node", () => {
      callbacks.current.onHover?.(null);
      instance.elements().removeClass("hovered hover-edge hover-dim");
      dress.current();
    });

    instance.on("dragfree", "node", (event) => {
      const node = event.target;
      if (node.hasClass("preview-ghost") || node.hasClass("cluster")) return;
      const { x, y } = node.position();
      bend(instance);
      callbacks.current.onMoved?.([{ requirement_id: node.id(), x, y }]);
    });

    cy.current = instance;
    return () => {
      instance.destroy();
      cy.current = null;
    };
  }, []);

  // The canvas knows no CSS variables: it is painted again when the colours change.
  const theme = useTheme();
  const painted = useRef(theme);
  useEffect(() => {
    if (painted.current === theme) return;
    painted.current = theme;
    cy.current?.style(graphStyle(readTokens()));
  }, [theme]);

  // Data: add, change and remove by id — never rebuild. Every node comes with its place.
  useEffect(() => {
    const instance = cy.current;
    if (!instance) return;
    const wanted = toElements(nodes, edges, preview, groupOf);
    const wantedIds = new Set(wanted.map((element) => String(element.data.id)));
    const firstPaint = instance.elements().empty();
    instance.batch(() => {
      instance.elements().forEach((element) => {
        if (!wantedIds.has(element.id())) element.remove();
      });
      for (const element of wanted) {
        const existing = instance.getElementById(String(element.data.id));
        if (existing.nonempty()) {
          if (existing.isNode() && existing.data("parent") !== element.data.parent) {
            existing.move({ parent: (element.data.parent as string | undefined) ?? null });
          }
          existing.data(element.data);
          existing.classes(element.classes ?? "");
          if (element.position && !existing.grabbed()) existing.position(element.position);
        } else {
          instance.add(element);
        }
      }
    });
    const draft = preview?.ghostNode ? instance.getElementById(preview.ghostNode.id) : null;
    if (draft && draft.nonempty()) {
      // A draft sits beside the requirements it would touch.
      const near = draft.neighborhood("node");
      const box = (near.nonempty() ? near : instance.nodes().difference(draft)).boundingBox();
      draft.position({ x: box.x2 + CARD.w, y: (box.y1 + box.y2) / 2 });
    }
    bend(instance);
    if (firstPaint && nodes.length > 0) {
      openReadable(instance, focused.current);
      // Framing measures the lines before they are laid out, and an empty line is never drawn.
      // Setting the places again has them measured afresh.
      instance.nodes().positions((node) => ({ ...node.position() }));
    }
    dress.current();
  }, [nodes, edges, preview, groupOf]);

  // After the nodes of a new subject are drawn (the effect above), bring them into view.
  const focused = useRef(focusId);
  focused.current = focusId;
  const framed = useRef(subject);
  useEffect(() => {
    if (framed.current === subject) return;
    framed.current = subject;
    if (cy.current?.nodes().nonempty()) openReadable(cy.current, focused.current);
  }, [subject, nodes]);

  // Pulses and focus are classes on what is already drawn.
  useEffect(() => {
    const instance = cy.current;
    if (!instance) return;
    instance.batch(() => {
      instance.elements().removeClass("pulse faded");
      instance.elements().filter((element) => pulsing.has(element.id())).addClass("pulse");
      const focus = focusId ? instance.getElementById(focusId) : instance.collection();
      if (focus.empty()) {
        instance.nodes().unselect();
        return;
      }
      let near = focus.closedNeighborhood();
      if (focusDepth === 2) near = near.closedNeighborhood();
      instance.elements().difference(near).difference(".cluster").addClass("faded");
      focus.select();
    });
    dress.current();
  }, [pulsing, focusId, focusDepth, nodes, edges]);

  const zoomBy = (factor: number) => {
    const instance = cy.current;
    if (!instance) return;
    const level = Math.min(instance.maxZoom(), Math.max(instance.minZoom(), instance.zoom() * factor));
    const centre = { x: instance.width() / 2, y: instance.height() / 2 };
    if (prefersReducedMotion()) instance.zoom({ level, renderedPosition: centre });
    else instance.animate({ zoom: { level, renderedPosition: centre } }, { duration: 180 });
  };
  const fitAll = () => {
    const instance = cy.current;
    if (!instance) return;
    if (prefersReducedMotion()) instance.fit(undefined, MARGIN);
    else instance.animate({ fit: { eles: instance.elements(), padding: MARGIN } }, { duration: 240 });
  };

  const said = useMemo(() => {
    const about = (kind: EdgeKind) => new Set(edges.filter((e) => e.kind === kind && e.source === e.target).map((e) => e.source));
    return { unclear: about("ambiguous"), incomplete: about("incomplete") };
  }, [edges]);

  return (
    <div className="graph-frame">
      <div className="graph-canvas">
        <div
          ref={container}
          className="graph-lines"
          role="img"
          aria-label={`Requirements map: ${nodes.length} requirements, ${edges.length} relationships. The table view lists the same data.`}
        />
        <div ref={layer} className="map-cards" aria-hidden="true">
          {nodes.map((node) => (
            <RequirementCard
              key={node.id}
              node={node}
              text={texts.get(node.id)}
              unclear={said.unclear.has(node.id)}
              incomplete={said.incomplete.has(node.id)}
            />
          ))}
        </div>
      </div>
      <div className="graph-controls" role="group" aria-label="Map view">
        {onUndoTidy && (
          <button type="button" className="graph-control graph-control-text" onClick={onUndoTidy}>
            Undo tidy
          </button>
        )}
        {onTidy && (
          <button type="button" className="graph-control graph-control-text" title="Line the cards up again, for everyone in the project" onClick={onTidy}>
            Tidy up
          </button>
        )}
        <button type="button" className="graph-control graph-control-text" onClick={fitAll}>
          Show all
        </button>
        <button type="button" className="graph-control" aria-label="Zoom out" title="Zoom out" onClick={() => zoomBy(0.8)}>
          <span aria-hidden="true">−</span>
        </button>
        <button type="button" className="graph-control" aria-label="Zoom in" title="Zoom in" onClick={() => zoomBy(1.25)}>
          <span aria-hidden="true">+</span>
        </button>
      </div>
    </div>
  );
}
