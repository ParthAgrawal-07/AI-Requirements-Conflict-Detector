// Where the cards of the map go (US-14, NFR-33). No randomness: the same requirements and
// relationships always give the same map, so two people who open it see the same picture.
//
// Requirements that are related stand together: the one with the most relationships in the middle,
// the others in columns beside it, so every line runs from side to side and its words fit in the
// gap. What needs a decision comes first; requirements without a relationship stand below.

import type { EdgeKind, GraphEdge, GraphNode } from "./api";

export const CARD = { w: 236, h: 114 };
/** Room between two columns for the words on a line, and between two rows. */
const GAP = { x: 148, y: 32 };
const GROUP_GAP = { x: 72, y: 60 };
const LOOSE_GAP = 20;
const CLUSTER_GAP = 120;
const MIN_WIDTH = 2 * (2 * CARD.w + GAP.x) + GROUP_GAP.x; // two pairs side by side
/** Where a newcomer may stand beside what it relates to, nearest first. */
const BESIDE = [[1, 0], [-1, 0], [1, 1], [-1, 1], [0, 1], [1, -1], [-1, -1], [0, -1]];

export interface Point {
  x: number;
  y: number;
}
export interface Tie {
  source: string;
  target: string;
  kind: EdgeKind;
}

interface Placed {
  points: Map<string, Point>; // the centre of each card, from the block's own top left corner
  w: number;
  h: number;
}

const URGENCY: Partial<Record<EdgeKind, number>> = { conflict: 0, duplicate: 1, depends_on: 2 };
const urgency = (tie: Tie) => URGENCY[tie.kind] ?? 3;

/** Too many for columns: round the busiest one, nearest relations first. */
function placeAround(ids: string[]): Placed {
  const step = { x: CARD.w + GAP.x, y: CARD.h + GAP.y };
  const reach = Math.ceil(Math.sqrt(ids.length)) + 1;
  const far = (c: Point) => Math.max((Math.abs(c.x) * step.x) / 1.6, Math.abs(c.y) * step.y) + Math.hypot(c.x, c.y);
  const cells: Point[] = [];
  for (let y = -2 * reach; y <= 2 * reach; y += 1) for (let x = -reach; x <= reach; x += 1) cells.push({ x, y });
  cells.sort((a, b) => far(a) - far(b));
  const used = cells.slice(0, ids.length);
  const left = Math.min(...used.map((c) => c.x));
  const top = Math.min(...used.map((c) => c.y));
  return {
    points: new Map(ids.map((id, i) => [id, { x: (used[i].x - left) * step.x + CARD.w / 2, y: (used[i].y - top) * step.y + CARD.h / 2 }])),
    w: (Math.max(...used.map((c) => c.x)) - left) * step.x + CARD.w,
    h: (Math.max(...used.map((c) => c.y)) - top) * step.y + CARD.h,
  };
}

/** One group of related requirements, as a tree that grows to both sides of its busiest member. */
function placeGroup(ids: string[], ties: Map<string, Tie[]>): Placed {
  const order = new Map(ids.map((id, index) => [id, index]));
  const degree = (id: string) => ties.get(id)?.length ?? 0;
  const root = ids.reduce((best, id) => (degree(id) > degree(best) ? id : best));

  const column = new Map([[root, 0]]);
  const children = new Map<string, string[]>();
  const queue = [root];
  for (let id = queue.shift(); id !== undefined; id = queue.shift()) {
    const next: { id: string; tie: Tie }[] = [];
    for (const tie of ties.get(id) ?? []) {
      const other = tie.source === id ? tie.target : tie.source;
      if (!column.has(other) && !next.some((n) => n.id === other)) next.push({ id: other, tie });
    }
    next.sort((a, b) => urgency(a.tie) - urgency(b.tie) || (order.get(a.id) ?? 0) - (order.get(b.id) ?? 0));
    const at = column.get(id) ?? 0;
    let balance = 0;
    for (const child of next) {
      let side = Math.sign(at);
      if (side === 0) {
        // Beside the middle: next to a card it is related to itself, else an arrow runs left to
        // right, else wherever there is more room.
        const friend = next.find((n) => column.has(n.id) && (ties.get(child.id) ?? []).some((t) => t.source === n.id || t.target === n.id));
        if (friend) side = column.get(friend.id) ?? 1;
        else if (child.tie.kind === "depends_on") side = child.tie.source === id ? 1 : -1;
        else side = balance > 0 ? -1 : 1;
        balance += side;
      }
      column.set(child.id, at + side);
      queue.push(child.id);
    }
    children.set(id, next.map((n) => n.id));
  }

  // Heights first, then places: a card stands level with the middle of what hangs on it.
  const row = CARD.h + GAP.y;
  const points = new Map<string, Point>();
  const size = (id: string): number => Math.max(row, (children.get(id) ?? []).reduce((sum, c) => sum + size(c), 0));
  const put = (list: string[], top: number) => {
    let y = top;
    for (const id of list) {
      const h = size(id);
      points.set(id, { x: (column.get(id) ?? 0) * (CARD.w + GAP.x), y: y + h / 2 });
      const below = children.get(id) ?? [];
      put(below, y + (h - below.reduce((sum, c) => sum + size(c), 0)) / 2);
      y += h;
    }
  };
  const sides = [-1, 1].map((side) => (children.get(root) ?? []).filter((id) => column.get(id) === side));
  const heights = sides.map((list) => list.reduce((sum, id) => sum + size(id), 0));
  const h = Math.max(row, ...heights);
  const across = Math.max(...column.values()) - Math.min(...column.values());
  if (ids.length > 12 && h > 2.5 * (across * (CARD.w + GAP.x) + CARD.w)) return placeAround([...column.keys()]);
  points.set(root, { x: 0, y: h / 2 });
  sides.forEach((list, index) => put(list, (h - heights[index]) / 2));

  const xs = [...points.values()].map((p) => p.x);
  const left = Math.min(...xs) - CARD.w / 2;
  for (const point of points.values()) {
    point.x -= left;
    point.y -= GAP.y / 2;
  }
  return { points, w: Math.max(...xs) + CARD.w / 2 - left, h: h - GAP.y };
}

/** A place for every requirement of ``ids``. */
export function arrange(ids: readonly string[], all: readonly Tie[]): Map<string, Point> {
  const known = new Set(ids);
  const ties = new Map<string, Tie[]>();
  for (const tie of all) {
    if (tie.source === tie.target || !known.has(tie.source) || !known.has(tie.target)) continue;
    ties.set(tie.source, [...(ties.get(tie.source) ?? []), tie]);
    ties.set(tie.target, [...(ties.get(tie.target) ?? []), tie]);
  }

  const seen = new Set<string>();
  const groups: { ids: string[]; urgency: number }[] = [];
  for (const start of ids) {
    if (seen.has(start) || !ties.has(start)) continue;
    const members = [start];
    seen.add(start);
    let worst = 3;
    for (let i = 0; i < members.length; i += 1) {
      for (const tie of ties.get(members[i]) ?? []) {
        worst = Math.min(worst, urgency(tie));
        for (const other of [tie.source, tie.target]) {
          if (seen.has(other)) continue;
          seen.add(other);
          members.push(other);
        }
      }
    }
    groups.push({ ids: members, urgency: worst });
  }
  groups.sort((a, b) => a.urgency - b.urgency || b.ids.length - a.ids.length);

  const blocks = groups.map((group) => placeGroup(group.ids, ties));
  const loose = ids.filter((id) => !ties.has(id));
  const cell = { w: CARD.w + LOOSE_GAP, h: CARD.h + LOOSE_GAP };
  const area = blocks.reduce((sum, b) => sum + (b.w + GROUP_GAP.x) * (b.h + GROUP_GAP.y), loose.length * cell.w * cell.h);
  // As wide as the frame at a readable size, so one reads downwards; only a large map is wider.
  const width = Math.max(MIN_WIDTH, Math.sqrt(area * 0.6), ...blocks.map((b) => b.w));

  const result = new Map<string, Point>();
  let x = 0;
  let y = 0;
  let deepest = 0;
  for (const block of blocks) {
    if (x > 0 && x + block.w > width) {
      x = 0;
      y += deepest + GROUP_GAP.y;
      deepest = 0;
    }
    for (const [id, point] of block.points) result.set(id, { x: x + point.x, y: y + point.y });
    x += block.w + GROUP_GAP.x;
    deepest = Math.max(deepest, block.h);
  }
  const top = blocks.length > 0 ? y + deepest + GROUP_GAP.y * 1.5 : 0;
  const columns = Math.max(1, Math.floor((width + LOOSE_GAP) / cell.w));
  loose.forEach((id, index) => {
    result.set(id, {
      x: (index % columns) * cell.w + CARD.w / 2,
      y: top + Math.floor(index / columns) * cell.h + CARD.h / 2,
    });
  });
  return result;
}

/** Cards that lie on top of each other, as a map saved for smaller boxes has them: more than one
 *  in ten is no longer a layout anybody made. */
export function crowded(points: readonly Point[]): boolean {
  const sorted = [...points].sort((a, b) => a.x - b.x);
  const hidden = new Set<Point>();
  sorted.forEach((point, index) => {
    for (let i = index + 1; i < sorted.length && sorted[i].x - point.x < CARD.w * 0.8; i += 1) {
      if (Math.abs(sorted[i].y - point.y) < CARD.h * 0.8) hidden.add(point).add(sorted[i]);
    }
  });
  return hidden.size > points.length / 10;
}

const placeOf = (node: GraphNode): Point | null => (node.x === null || node.y === null ? null : { x: node.x, y: node.y });
const RETIRED = new Set(["Rejected", "Deprecated"]);

/** The map laid out from nothing; what is rejected or deprecated is hidden at first, so it comes last. */
export function arrangeAll(nodes: readonly GraphNode[], edges: readonly GraphEdge[]): Map<string, Point> {
  const live = nodes.filter((node) => !RETIRED.has(node.state));
  const retired = nodes.filter((node) => RETIRED.has(node.state));
  return arrange([...live, ...retired].map((node) => node.id), edges);
}

/** Each group of ``groupOf`` laid out by itself, one under the other. */
export function arrangeBy(
  nodes: readonly GraphNode[],
  edges: readonly GraphEdge[],
  groupOf: (node: GraphNode) => string | null,
): Map<string, Point> {
  const members = new Map<string, string[]>();
  for (const node of nodes) {
    const name = groupOf(node) ?? "";
    members.set(name, [...(members.get(name) ?? []), node.id]);
  }
  const result = new Map<string, Point>();
  let top = 0;
  for (const [, ids] of [...members].sort(([a], [b]) => Number(a === "") - Number(b === "") || a.localeCompare(b))) {
    let bottom = top;
    for (const [id, point] of arrange(ids, edges)) {
      result.set(id, { x: point.x, y: top + point.y });
      bottom = Math.max(bottom, top + point.y + CARD.h / 2);
    }
    top = bottom + CLUSTER_GAP;
  }
  return result;
}

/** Where every requirement stands: where people left it, and a place for what nobody has placed
 *  yet, beside what it relates to. ``fresh`` holds the places that are not saved yet. */
export function settle(
  nodes: readonly GraphNode[],
  edges: readonly GraphEdge[],
): { places: Map<string, Point>; fresh: Map<string, Point> } {
  const places = new Map<string, Point>();
  for (const node of nodes) {
    const place = placeOf(node);
    if (place) places.set(node.id, place);
  }
  if (places.size === nodes.length && !crowded([...places.values()])) return { places, fresh: new Map() };
  if (places.size === 0 || crowded([...places.values()])) {
    const all = arrangeAll(nodes, edges);
    return { places: all, fresh: all };
  }
  const fresh = new Map<string, Point>();
  const step = { x: CARD.w + GAP.x, y: CARD.h + GAP.y };
  const free = (p: Point) =>
    [...places.values()].every((q) => Math.abs(p.x - q.x) >= CARD.w + LOOSE_GAP / 2 || Math.abs(p.y - q.y) >= CARD.h + LOOSE_GAP / 2);
  const left = Math.min(...[...places.values()].map((p) => p.x));
  const below = Math.max(...[...places.values()].map((p) => p.y)) + step.y;
  for (const node of nodes) {
    if (places.has(node.id)) continue;
    const tie = edges.find(
      (e) => e.source !== e.target && ((e.source === node.id && places.has(e.target)) || (e.target === node.id && places.has(e.source))),
    );
    const friend = tie && places.get(tie.source === node.id ? tie.target : tie.source);
    let spot: Point | undefined;
    if (friend) {
      spot = BESIDE.map(([dx, dy]) => ({ x: friend.x + dx * step.x, y: friend.y + dy * step.y })).find(free);
    }
    for (let i = 0; !spot; i += 1) {
      const next = { x: left + (i % 5) * (CARD.w + LOOSE_GAP), y: below + Math.floor(i / 5) * (CARD.h + LOOSE_GAP) };
      if (free(next)) spot = next;
    }
    places.set(node.id, spot);
    fresh.set(node.id, spot);
  }
  return { places, fresh };
}

/** The line between two cards of one column would run behind the cards between them; it goes round
 *  them instead. */
export function goesRound(a: Point, b: Point): boolean {
  return Math.abs(a.x - b.x) < CARD.w / 2 && Math.abs(a.y - b.y) > 1.5 * (CARD.h + GAP.y);
}
