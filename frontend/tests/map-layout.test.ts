// Where the map puts its cards (US-14): the same project always gives the same picture, no card
// lies on another, related requirements stand together, and what people placed stays put.
import { describe, expect, it } from "vitest";
import { arrange, arrangeBy, CARD, crowded, goesRound, settle, type Point, type Tie } from "../src/features/map/layout";
import { graphEdge, graphNode } from "./cov2-fixtures";

const tie = (source: string, target: string, kind: Tie["kind"] = "conflict"): Tie => ({ source, target, kind });
const at = (places: Map<string, Point>, id: string) => places.get(id) as Point;

function overlaps(places: Map<string, Point>): string[] {
  const all = [...places];
  return all.flatMap(([a, p], i) =>
    all.slice(i + 1).filter(([, q]) => Math.abs(p.x - q.x) < CARD.w && Math.abs(p.y - q.y) < CARD.h).map(([b]) => `${a} on ${b}`),
  );
}

describe("arrange", () => {
  it("puts what is related side by side, conflicts first and what has no line last", () => {
    const places = arrange(["a", "b", "c", "d", "e"], [tie("a", "b", "depends_on"), tie("d", "c")]);
    expect(at(places, "c").y).toBe(at(places, "d").y);
    expect(at(places, "a").y).toBe(at(places, "b").y);
    expect(at(places, "a").x).toBeLessThan(at(places, "b").x); // the arrow runs left to right
    expect(at(places, "c").x).toBeLessThan(at(places, "a").x);
    expect(at(places, "e").y).toBeGreaterThan(at(places, "a").y);
    expect(arrange(["a", "b", "c", "d", "e"], [tie("a", "b", "depends_on"), tie("d", "c")])).toEqual(places);
  });

  it("puts a requirement between what needs it and what it needs", () => {
    const places = arrange(["low", "mid", "top"], [tie("top", "mid", "depends_on"), tie("mid", "low", "depends_on")]);
    expect(at(places, "top").x).toBeLessThan(at(places, "mid").x);
    expect(at(places, "mid").x).toBeLessThan(at(places, "low").x);
  });

  it("keeps three that are all related next to each other", () => {
    const places = arrange(["a", "b", "c"], [tie("a", "b"), tie("a", "c"), tie("b", "c")]);
    expect(at(places, "b").x).toBe(at(places, "c").x);
    expect(goesRound(at(places, "b"), at(places, "c"))).toBe(false);
  });

  it("ignores lines to what is not on the map and findings about one requirement", () => {
    const places = arrange(["a", "b"], [tie("a", "a"), tie("a", "gone")]);
    expect(at(places, "a").y).toBe(at(places, "b").y);
    expect(arrange([], [])).toEqual(new Map());
  });

  it("never lays one card on another, in a chain, a star, a tangle or 500 requirements", () => {
    const ids = Array.from({ length: 500 }, (_, i) => `r${i}`);
    const chain = ids.slice(0, 80).map((id, i) => tie(id, ids[i + 1], "depends_on"));
    const star = ids.slice(1, 60).map((id) => tie(id, "r0", "depends_on"));
    const tangle = ids.flatMap((id, i) => [1, 7, 31, 99].map((step) => tie(id, ids[(i * step + 13) % 500], "duplicate")));
    for (const ties of [chain, star, tangle]) {
      const places = arrange(ids, ties);
      expect(places.size).toBe(500);
      expect(overlaps(places)).toEqual([]);
      expect(crowded([...places.values()])).toBe(false);
    }
    // A star is as wide as it is high, not one endless column.
    const round = arrange(ids.slice(0, 60), star);
    expect(Math.max(...[...round.values()].map((p) => p.y))).toBeLessThan(2_400);
  });
});

describe("arrangeBy", () => {
  it("lays each group out below the one before, by name, with the rest at the end", () => {
    const nodes = [graphNode("x"), graphNode("s", { group: "Sales" }), graphNode("o", { group: "Ops" }), graphNode("o2", { group: "Ops" })];
    const places = arrangeBy(nodes, [], (node) => node.group);
    expect(at(places, "o").y).toBe(at(places, "o2").y);
    expect(at(places, "s").y).toBeGreaterThan(at(places, "o").y);
    expect(at(places, "x").y).toBeGreaterThan(at(places, "s").y);
  });
});

describe("settle", () => {
  it("leaves a saved map alone", () => {
    const nodes = [graphNode("a", { x: 0, y: 0 }), graphNode("b", { x: 400, y: 7 })];
    const { places, fresh } = settle(nodes, []);
    expect(at(places, "b")).toEqual({ x: 400, y: 7 });
    expect(fresh.size).toBe(0);
  });

  it("lays out a map nobody has placed, rejected requirements last", () => {
    const nodes = [graphNode("old", { state: "Rejected", x: null, y: null }), graphNode("a", { x: null, y: null })];
    const { places, fresh } = settle(nodes, []);
    expect(fresh).toEqual(places);
    expect(at(places, "a").x).toBeLessThan(at(places, "old").x);
  });

  it("lays a map out again that was saved for smaller boxes", () => {
    const nodes = ["a", "b", "c", "d"].map((id, i) => graphNode(id, { x: i * 104, y: 0 }));
    const { places, fresh } = settle(nodes, []);
    expect(fresh.size).toBe(4);
    expect(overlaps(places)).toEqual([]);
  });

  it("puts a newcomer beside what it relates to, else below, and moves nothing else", () => {
    const placed = [graphNode("a", { x: 0, y: 0 }), graphNode("b", { x: 384, y: 0 })];
    const fresh = ["n1", "n2", "n3"].map((id) => graphNode(id, { x: null, y: null }));
    const { places, fresh: added } = settle([...placed, ...fresh], [graphEdge("e", "n1", "a"), graphEdge("e2", "b", "n2")]);
    expect([...added.keys()]).toEqual(["n1", "n2", "n3"]);
    expect(at(places, "a")).toEqual({ x: 0, y: 0 });
    expect(at(places, "n1")).toEqual({ x: -384, y: 0 }); // b already stands on its right
    expect(at(places, "n2")).toEqual({ x: 768, y: 0 });
    expect(at(places, "n3").y).toBeGreaterThan(0);
    expect(overlaps(places)).toEqual([]);
  });

  it("finds a place below when there is no room beside", () => {
    const ring = [-1, 0, 1].flatMap((x) => [-1, 0, 1].map((y) => graphNode(`r${x}${y}`, { x: x * 384, y: y * 152 })));
    const { places } = settle([...ring, graphNode("new", { x: null, y: null })], [graphEdge("e", "new", "r00")]);
    expect(at(places, "new").y).toBeGreaterThan(152);
  });
});
