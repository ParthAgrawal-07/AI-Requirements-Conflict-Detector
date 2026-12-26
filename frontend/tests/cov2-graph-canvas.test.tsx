// Coverage for the map canvas (US-14, US-50, US-55): elements are added, changed and removed by id,
// a card lies over each requirement, and taps, hovers and drags reach the page. jsdom has no canvas,
// so Cytoscape runs headless here with the component's real handlers and stylesheet.
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, render } from "@testing-library/react";
import type { Core, CytoscapeOptions, NodeSingular } from "cytoscape";
import type { GraphEdge, GraphNode } from "../src/features/map/api";
import { GraphCanvas, toElements, type GraphCanvasProps } from "../src/features/map/GraphCanvas";
import { DRAFT_NODE_ID, type PreviewOverlay } from "../src/features/map/history";

const created = vi.hoisted(() => ({ cy: null as Core | null }));
vi.mock("cytoscape", async (original) => {
  const real = (await original<{ default: (options: CytoscapeOptions) => Core }>()).default;
  return {
    default: (options: CytoscapeOptions) => {
      created.cy = real({ ...options, container: undefined, headless: true, styleEnabled: true });
      return created.cy;
    },
  };
});

afterEach(() => {
  created.cy = null;
});

const node = (id: string, overrides: Partial<GraphNode> = {}): GraphNode => ({
  id,
  label: id.toUpperCase(),
  state: "Approved",
  group: null,
  owner_id: null,
  req_type: "functional",
  origin: "document",
  is_protected: false,
  open_issues: 0,
  x: 10,
  y: 20,
  ...overrides,
});
const edge = (id: string, source: string, target: string, overrides: Partial<GraphEdge> = {}): GraphEdge => ({
  id,
  source,
  target,
  kind: "conflict",
  status: "flagged",
  severity: "high",
  confidence: 0.9,
  ...overrides,
});
const overlay = (overrides: Partial<PreviewOverlay> = {}): PreviewOverlay => ({
  fadingEdgeIds: new Set(),
  ghostEdges: [],
  affectedNodeIds: new Set(),
  removedNodeIds: new Set(),
  ...overrides,
});

function props(overrides: Partial<GraphCanvasProps> = {}): GraphCanvasProps {
  return {
    nodes: [],
    edges: [],
    pulsing: new Set(),
    focusId: null,
    focusDepth: 1,
    onSelect: vi.fn(),
    onMoved: vi.fn(),
    ...overrides,
  };
}

const cy = (): Core => {
  if (!created.cy) throw new Error("no canvas");
  return created.cy;
};

describe("toElements", () => {
  it("writes every class the stylesheet needs", () => {
    const nodes = [
      node("a", { label: null, req_type: null, is_protected: true, origin: "post", group: "Ops" }),
      node("b", { state: "Under_Review" }),
      node("c"),
    ];
    const edges = [
      edge("e1", "a", "b", { severity: "low", link_kind: "refines", kind: "link" }),
      edge("e2", "b", "c"),
      edge("e3", "a", "zz"),
      edge("e4", "c", "c", { kind: "duplicate" }),
      edge("e5", "c", "c", { kind: "ambiguous" }),
      edge("e6", "c", "c", { kind: "incomplete" }),
    ];
    const elements = toElements(
      nodes,
      edges,
      overlay({ affectedNodeIds: new Set(["a"]), removedNodeIds: new Set(["b"]), fadingEdgeIds: new Set(["e2"]) }),
      (n) => n.group,
    );
    const byId = new Map(elements.map((e) => [String(e.data.id), e]));
    expect(byId.get("cluster:Ops")?.classes).toBe("cluster");
    expect(byId.get("a")?.data).toMatchObject({ label: "—", parent: "cluster:Ops" });
    expect(byId.get("a")?.classes).toBe("state-approved protected posted preview-affected");
    expect(byId.get("b")?.classes).toBe("state-under_review in-conflict preview-removed");
    expect(byId.get("b")?.data.parent).toBeUndefined();
    expect(byId.get("e1")?.data.label).toBe("refines");
    expect(byId.get("e2")?.data.label).toBe("conflicts with");
    expect(byId.get("e1")?.classes).toBe("kind-link status-flagged human link-refines");
    expect(byId.get("e2")?.classes).toBe("kind-conflict status-flagged high preview-fade");
    expect(byId.has("e3")).toBe(false);
    expect(byId.has("e4")).toBe(false);
  });

  it("creates a draft and includes only valid preview edges", () => {
    const elements = toElements(
      [node("a", { x: 0, y: 0 }), node("b", { x: 100, y: 50 }), node("c", { x: null, y: null })],
      [],
      overlay({
        affectedNodeIds: new Set(["a", "b", "c"]),
        ghostNode: { id: DRAFT_NODE_ID, label: "Draft" },
        ghostEdges: [
          { source: DRAFT_NODE_ID, target: "b", kind: "conflict", labels: ["Draft", "REQ-1"], reason: "x" },
          { source: "a", target: "a", kind: "conflict", labels: [], reason: "self" },
          { source: "zz", target: "a", kind: "conflict", labels: [], reason: "unknown source" },
          { source: "a", target: "zz", kind: "conflict", labels: [], reason: "unknown target" },
        ],
      }),
    );
    const ghost = elements.find((element) => element.data.id === DRAFT_NODE_ID);
    expect(ghost).toMatchObject({ data: { label: "Draft" }, classes: "preview-ghost" });
    const ghostEdges = elements.filter((element) => element.group === "edges");
    expect(ghostEdges).toHaveLength(1);
    expect(ghostEdges[0]).toMatchObject({
      data: { source: DRAFT_NODE_ID, target: "b", label: "would conflict with" },
      classes: "kind-conflict preview-ghost",
    });
  });
});

describe("GraphCanvas", () => {
  const cards = (root: HTMLElement) => [...root.querySelectorAll<HTMLElement>(".map-card")];
  const card = (root: HTMLElement, id: string) => cards(root).find((c) => c.dataset.id === id) as HTMLElement;

  it("lays a readable card over each requirement and describes itself", () => {
    const { container, getByRole } = render(
      <GraphCanvas
        {...props({
          nodes: [
            node("a", { x: 200, y: 100, is_protected: true, open_issues: 2 }),
            node("b", { x: 600, y: 100, state: "Under_Review", label: null, open_issues: 1, req_type: "constraint" }),
          ],
          edges: [edge("e1", "a", "b"), edge("e2", "a", "a", { kind: "ambiguous" }), edge("e3", "b", "b", { kind: "incomplete" })],
          texts: new Map([["a", "Sessions end after 5 minutes."]]),
        })}
      />,
    );
    expect(getByRole("img")).toHaveAccessibleName(
      "Requirements map: 2 requirements, 3 relationships. The table view lists the same data.",
    );
    expect(card(container, "a")).toHaveTextContent("AApprovedSessions end after 5 minutes.ProtectedUnclear wording2 issues");
    expect(card(container, "b")).toHaveTextContent("UnnumberedUnder ReviewMissing details1 issueConstraint");
    expect(card(container, "a")).toHaveClass("in-conflict", "state-approved");
    expect(card(container, "a").style.transform).toBe("translate(82px, 40px)");
  });

  it("moves its cards with the view, and shows only the IDs from afar", () => {
    const { container, getByRole } = render(<GraphCanvas {...props({ nodes: [node("a")] })} />);
    const layer = container.querySelector<HTMLElement>(".map-cards");
    act(() => {
      cy().viewport({ zoom: 0.4, pan: { x: 7, y: 9 } });
    });
    expect(layer).toHaveClass("far");
    expect(layer?.style.transform).toBe("translate(7px, 9px) scale(0.4)");
    act(() => {
      cy().zoom(1);
    });
    expect(layer).not.toHaveClass("far");
    act(() => {
      cy().getElementById("a").position({ x: 118, y: 60 });
      cy().getElementById("a").emit("drag");
    });
    expect(card(container, "a").style.transform).toBe("translate(0px, 0px)");
    for (const name of ["Zoom in", "Zoom out", "Show all"]) {
      expect(() => act(() => getByRole("button", { name }).click())).not.toThrow();
    }
  });

  it("leads a line round the cards between two others of its column", () => {
    const column = [node("a", { x: 0, y: 0 }), node("b", { x: 0, y: 136 }), node("c", { x: 0, y: 272 })];
    render(<GraphCanvas {...props({ nodes: column, edges: [edge("ab", "a", "b"), edge("ac", "a", "c")] })} />);
    expect(cy().getElementById("ab").hasClass("round")).toBe(false);
    expect(cy().getElementById("ac").hasClass("round")).toBe(true);
  });

  it("offers to tidy up and to undo it only where the layout can change", () => {
    const onTidy = vi.fn();
    const onUndoTidy = vi.fn();
    const { getByRole, queryByRole, rerender } = render(<GraphCanvas {...props({ nodes: [node("a")] })} />);
    expect(queryByRole("button", { name: "Tidy up" })).toBeNull();
    rerender(<GraphCanvas {...props({ nodes: [node("a")], onTidy, onUndoTidy })} />);
    act(() => getByRole("button", { name: "Tidy up" }).click());
    act(() => getByRole("button", { name: "Undo tidy" }).click());
    expect(onTidy).toHaveBeenCalledOnce();
    expect(onUndoTidy).toHaveBeenCalledOnce();
  });

  it("adds, updates and removes by id", () => {
    const onMoved = vi.fn();
    const a = node("a", { x: 0, y: 0 });
    const b = node("b", { x: 100, y: 0 });
    const c = node("c", { x: 900, y: 0 });
    const { rerender } = render(<GraphCanvas {...props({ nodes: [a, b], onMoved })} />);
    rerender(<GraphCanvas {...props({ nodes: [a, b, c], onMoved })} />);
    expect(cy().getElementById("c").position("x")).toBe(900);

    rerender(
      <GraphCanvas
        {...props({ nodes: [{ ...a, state: "Deprecated", x: 5, y: 6 }, b, c], edges: [edge("e1", "a", "b")], onMoved })}
      />,
    );
    expect(cy().getElementById("a").hasClass("state-deprecated")).toBe(true);
    expect(cy().getElementById("a").position()).toEqual({ x: 5, y: 6 });

    // A node the member is dragging keeps where the pointer has it.
    const collection: { grabbed: () => boolean } = Object.getPrototypeOf(cy().getElementById("b"));
    const grabbed = vi
      .spyOn(collection, "grabbed")
      .mockImplementation(function (this: NodeSingular) {
        return this.id() === "b";
      });
    rerender(<GraphCanvas {...props({ nodes: [a, { ...b, x: 999, y: 999 }], onMoved })} />);
    grabbed.mockRestore();
    expect(cy().getElementById("b").position()).toEqual({ x: 100, y: 0 });
    expect(cy().getElementById("c").nonempty()).toBe(false);
    expect(cy().getElementById("e1").nonempty()).toBe(false);
  });

  it("moves the view to a new subject", () => {
    const { rerender } = render(<GraphCanvas {...props({ nodes: [node("a")], subject: "one" })} />);
    act(() => {
      cy().viewport({ zoom: 0.3, pan: { x: 5000, y: 5000 } });
    });
    rerender(<GraphCanvas {...props({ nodes: [node("a")], subject: "one" })} />);
    expect(cy().zoom()).toBe(0.3);
    rerender(<GraphCanvas {...props({ nodes: [node("a")], subject: "two" })} />);
    expect(cy().zoom()).toBeGreaterThanOrEqual(0.8);
  });

  it("moves nodes between clusters and draws ghosts that are never laid out", () => {
    const onMoved = vi.fn();
    const a = node("a", { group: "Ops" });
    const b = node("b", { group: "Sales" });
    const c = node("c", { group: "Ops" });
    const groupOf = (n: GraphNode) => n.group;
    const { rerender } = render(<GraphCanvas {...props({ nodes: [a, b, c], groupOf, onMoved })} />);
    expect(cy().getElementById("a").data("parent")).toBe("cluster:Ops");

    rerender(<GraphCanvas {...props({ nodes: [{ ...a, group: "Sales" }, b, c], groupOf, onMoved })} />);
    expect(cy().getElementById("a").parent().first().id()).toBe("cluster:Sales");
    expect(cy().getElementById("c").parent().first().id()).toBe("cluster:Ops");

    rerender(
      <GraphCanvas
        {...props({
          nodes: [{ ...a, group: "Sales" }, b, c],
          groupOf,
          onMoved,
          preview: overlay({
            ghostNode: { id: DRAFT_NODE_ID, label: "Draft" },
            affectedNodeIds: new Set(["a"]),
            ghostEdges: [
              { source: DRAFT_NODE_ID, target: "a", kind: "conflict", labels: [], reason: "preview" },
            ],
          }),
        })}
      />,
    );
    const draft = cy().getElementById(DRAFT_NODE_ID);
    expect(draft.hasClass("preview-ghost")).toBe(true);
    expect(draft.position("x")).toBeGreaterThan(cy().getElementById("a").position("x"));
    expect(onMoved).not.toHaveBeenCalled();
  });

  it("reports taps, hovers and drags on requirements only", () => {
    const onSelect = vi.fn();
    const onMoved = vi.fn();
    const onHover = vi.fn();
    render(
      <GraphCanvas
        {...props({
          nodes: [node("a", { group: "Ops" })],
          groupOf: (n) => n.group,
          preview: overlay({ ghostNode: { id: DRAFT_NODE_ID, label: "Draft" } }),
          onSelect,
          onMoved,
          onHover,
        })}
      />,
    );
    const a = cy().getElementById("a");
    act(() => {
      a.emit("tap");
      cy().getElementById(DRAFT_NODE_ID).emit("tap");
      cy().getElementById("cluster:Ops").emit("tap");
      cy().emit("tap");
    });
    expect(onSelect.mock.calls).toEqual([["a"], [null]]);

    act(() => {
      a.emit("mouseover");
      cy().getElementById(DRAFT_NODE_ID).emit("mouseover");
      cy().getElementById("cluster:Ops").emit("mouseover");
      a.emit("mouseout");
    });
    expect(onHover.mock.calls).toEqual([["a"], [null], [null], [null]]);

    act(() => {
      a.position({ x: 42, y: 24 });
      a.emit("dragfree");
      cy().getElementById(DRAFT_NODE_ID).emit("dragfree");
      cy().getElementById("cluster:Ops").emit("dragfree");
    });
    expect(onMoved).toHaveBeenCalledOnce();
    expect(onMoved).toHaveBeenCalledWith([{ requirement_id: "a", x: 42, y: 24 }]);
  });

  it("works without hover or move handlers", () => {
    render(<GraphCanvas {...props({ nodes: [node("a")], onMoved: null })} />);
    const a = cy().getElementById("a");
    expect(() =>
      act(() => {
        a.emit("mouseover");
        a.emit("mouseout");
        a.emit("dragfree");
      }),
    ).not.toThrow();
  });

  it("pulses changed elements and fades everything outside the focus", () => {
    const nodes = [node("a"), node("b"), node("c"), node("d")];
    const edges = [edge("ab", "a", "b"), edge("bc", "b", "c"), edge("cd", "c", "d")];
    const { rerender } = render(
      <GraphCanvas {...props({ nodes, edges, pulsing: new Set(["a"]), focusId: "a", focusDepth: 1 })} />,
    );
    expect(cy().getElementById("a").hasClass("pulse")).toBe(true);
    expect(cy().getElementById("a").selected()).toBe(true);
    expect(cy().getElementById("b").hasClass("faded")).toBe(false);
    expect(cy().getElementById("c").hasClass("faded")).toBe(true);

    rerender(<GraphCanvas {...props({ nodes, edges, focusId: "a", focusDepth: 2 })} />);
    expect(cy().getElementById("a").hasClass("pulse")).toBe(false);
    expect(cy().getElementById("c").hasClass("faded")).toBe(false);
    expect(cy().getElementById("d").hasClass("faded")).toBe(true);

    rerender(<GraphCanvas {...props({ nodes, edges, focusId: "gone" })} />);
    expect(cy().elements(".faded")).toHaveLength(0);
  });

  it("opens on the requirement in focus when the whole map is too large to read", () => {
    const far = Array.from({ length: 40 }, (_, i) => node(`n${i}`, { x: i * 400, y: 0 }));
    render(<GraphCanvas {...props({ nodes: far, focusId: "n30" })} />);
    const { x1, x2 } = cy().extent();
    expect(cy().zoom()).toBe(0.8);
    expect((x1 + x2) / 2).toBeCloseTo(12_000);
  });

  it("destroys the canvas on unmount", () => {
    const { unmount } = render(<GraphCanvas {...props({ nodes: [node("a")] })} />);
    const instance = cy();
    unmount();
    expect(instance.destroyed()).toBe(true);
  });
});
