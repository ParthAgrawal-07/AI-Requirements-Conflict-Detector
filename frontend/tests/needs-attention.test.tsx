import { afterEach, describe, expect, it, vi } from "vitest";
import { NeedsAttention, type Attention } from "../src/features/dashboard/NeedsAttention";
import { mockApi, renderWithProviders, screen } from "./test-utils";

afterEach(() => vi.unstubAllGlobals());
const show = (answer: Attention) => {
  mockApi({ "GET /api/v1/projects/p1/attention": answer });
  renderWithProviders(<NeedsAttention projectId="p1" base="/w/w1/p/p1" />);
};

describe("NeedsAttention", () => {
  it("opens the work behind each line, and single items by their key", async () => {
    show({
      analysis: "complete",
      entries: [
        { key: "conflicts", count: 5, items: [] },
        { key: "my_reviews", count: 1, items: [{ id: "c7", key: "RCR-7" }] },
      ],
    });
    expect(await screen.findByRole("link", { name: "5 high-severity conflicts to decide" }))
      .toHaveAttribute("href", "/w/w1/p/p1/review?category=Conflicting&severity=high");
    expect(screen.getByRole("link", { name: "1 change request waits for your review" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "RCR-7" })).toHaveAttribute("href", "/w/w1/p/p1/changes/c7");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("says when nothing waits, and when the numbers are not complete", async () => {
    show({ analysis: "running", entries: [] });
    expect(await screen.findByText("Nothing is waiting for you.")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("still running");
  });

  it("says when the last analysis failed", async () => {
    show({ analysis: "failed", entries: [] });
    expect(await screen.findByRole("status")).toHaveTextContent("findings may be missing");
  });
});
