import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LongTableBody, rowCount, WINDOW_AFTER } from "../src/components/LongTableBody";

const numbers = (count: number) => Array.from({ length: count }, (_, index) => `REQ-${index + 1}`);

function show(items: string[]) {
  render(
    <main>
      <table aria-rowcount={rowCount(items.length)}>
        <thead><tr><th>ID</th></tr></thead>
        <LongTableBody items={items} columns={1} itemKey={(id) => id}>{(id) => <td>{id}</td>}</LongTableBody>
      </table>
    </main>,
  );
}

describe("LongTableBody", () => {
  // jsdom lays nothing out: give the scrolling area and the rows a height.
  beforeEach(() => {
    vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(600);
    vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(48);
  });
  afterEach(() => vi.restoreAllMocks());

  it("draws a short table whole", () => {
    show(numbers(WINDOW_AFTER));
    expect(screen.getAllByRole("cell")).toHaveLength(WINDOW_AFTER);
    expect(screen.getByRole("table")).not.toHaveAttribute("aria-rowcount");
  });

  it("draws only what is near the screen of a long one, and says how long it is", () => {
    show(numbers(10_000));
    expect(screen.getByRole("cell", { name: "REQ-1" })).toBeInTheDocument();
    expect(screen.getAllByRole("cell").length).toBeLessThan(60);
    expect(screen.queryByText("REQ-10000")).not.toBeInTheDocument();
    expect(screen.getByRole("table")).toHaveAttribute("aria-rowcount", "10001");
    expect(screen.getByRole("cell", { name: "REQ-1" }).closest("tr")).toHaveAttribute("aria-rowindex", "2");
  });
});
