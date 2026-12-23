import { act, fireEvent, render } from "@testing-library/react";
import { useRef } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { neighbourhood } from "../src/features/map/explore";
import { FullScreenButton } from "../src/features/map/FullScreenButton";
import { graphEdge, graphNode } from "./cov2-fixtures";
import { screen } from "./test-utils";

describe("neighbourhood", () => {
  // d - b - a - c - e, with a finding about a alone
  const nodes = ["a", "b", "c", "d", "e", "far"].map((id) => graphNode(id));
  const edges = [graphEdge("ab", "a", "b"), graphEdge("ca", "c", "a"), graphEdge("bd", "b", "d"), graphEdge("ce", "c", "e"), graphEdge("aa", "a", "a")];
  const ids = (depth: number, from = "a") => neighbourhood(nodes, edges, from, depth).nodes.map((n) => n.id);

  it("follows relationships both ways, one step at a time", () => {
    expect(ids(1)).toEqual(["a", "b", "c"]);
    expect(ids(2)).toEqual(["a", "b", "c", "d", "e"]);
    expect(neighbourhood(nodes, edges, "a", 1).edges.map((e) => e.id)).toEqual(["ab", "ca", "aa"]);
  });

  it("shows a requirement without relationships alone, and nothing for one that is not there", () => {
    expect(ids(2, "far")).toEqual(["far"]);
    expect(neighbourhood(nodes, edges, "gone", 2)).toEqual({ nodes: [], edges: [] });
  });

  it("does not cross a requirement the filters hide", () => {
    const visible = nodes.filter((node) => node.id !== "b");
    expect(neighbourhood(visible, edges, "a", 2).nodes.map((n) => n.id)).toEqual(["a", "c", "e"]);
  });
});

describe("full screen", () => {
  afterEach(() => {
    for (const name of ["fullscreenEnabled", "fullscreenElement", "exitFullscreen"]) Reflect.deleteProperty(document, name);
  });
  function Page() {
    const target = useRef<HTMLDivElement>(null);
    return <div ref={target} data-testid="page"><FullScreenButton target={target} /></div>;
  }

  it("is not offered where the browser cannot do it", () => {
    render(<Page />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("opens and leaves full screen, also when Escape ended it", () => {
    const define = (name: string, value: unknown) => Object.defineProperty(document, name, { value, configurable: true });
    define("fullscreenEnabled", true);
    const exit = vi.fn(() => Promise.resolve());
    define("exitFullscreen", exit);
    render(<Page />);
    const page = screen.getByTestId("page");
    page.requestFullscreen = vi.fn(() => Promise.reject(new Error("refused")));
    fireEvent.click(screen.getByRole("button", { name: "Full screen" }));
    expect(page.requestFullscreen).toHaveBeenCalled();

    define("fullscreenElement", page);
    act(() => { document.dispatchEvent(new Event("fullscreenchange")); });
    fireEvent.click(screen.getByRole("button", { name: "Leave full screen" }));
    expect(exit).toHaveBeenCalled();
    define("fullscreenElement", null);
    act(() => { document.dispatchEvent(new Event("fullscreenchange")); });
    expect(screen.getByRole("button", { name: "Full screen" })).toBeInTheDocument();
  });
});
