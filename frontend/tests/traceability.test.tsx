import { afterEach, describe, expect, it, vi } from "vitest";
import { TraceabilityPage, type TraceLine } from "../src/features/traceability/TraceabilityPage";
import { mockApi, renderWithProviders, screen, waitFor, within } from "./test-utils";

const LINE: TraceLine = {
  requirement_id: "r1", source_req_id: "REQ-014", body: "Sessions end after 15 minutes.", state: "Approved",
  version: 2, owner_name: "Riya", source: "srs.pdf, page 3",
  related: [{ requirement_id: "r2", label: "REQ-031", relation: "depends on" }],
  findings_open: 1, findings_decided: 2,
  changes: [{ change_request_id: "c7", key: "RCR-7", status: "needs_update" }],
  baseline: "R1", baseline_version: 1, gaps: ["undecided", "unbaselined"],
};
const PATH = "GET /api/v1/projects/p1/traceability";
const answer = (items: TraceLine[], total = items.length) => ({
  items, total, limit: 50, offset: 0, gap_counts: { unowned: 0, unlinked: 3, undecided: 1, unbaselined: 1 },
});
const open = (body: unknown, query = "") => ({
  ...mockApi({ [PATH]: body }),
  ...renderWithProviders(<TraceabilityPage />, { route: `/w/w1/p/p1/traceability${query}`, path: "/w/:workspaceId/p/:projectId/traceability" }),
});
afterEach(() => vi.unstubAllGlobals());

describe("traceability matrix", () => {
  it("follows a requirement from its source to its baseline and says what is missing", async () => {
    open(answer([LINE]));
    const row = (await screen.findByRole("link", { name: "REQ-014" })).closest("tr")!;
    expect(within(row).getByText("srs.pdf, page 3")).toBeInTheDocument();
    expect(within(row).getByRole("link", { name: "REQ-031" })).toHaveAttribute("href", "/w/w1/p/p1/map?focus=r2");
    expect(within(row).getByText("1 open, 2 decided")).toBeInTheDocument();
    expect(within(row).getByRole("link", { name: "RCR-7" })).toHaveAttribute("href", "/w/w1/p/p1/changes/c7");
    expect(within(row).getByText("R1 (v1)")).toBeInTheDocument();
    expect(within(row).getByText("Open finding")).toBeInTheDocument();
    expect(within(row).getByText("Not in a baseline")).toBeInTheDocument();
  });

  it("filters by what is missing, with pages, in the address", async () => {
    const { user, calls } = open(answer([LINE], 120), "?gap=undecided&page=2");
    await screen.findByText("Showing 51–100 of 120");
    expect(calls.slice(-1)[0].path).toMatch(/gap=undecided.*offset=50|offset=50.*gap=undecided/);
    await user.click(screen.getByRole("button", { name: "No relation (3)" }));
    await waitFor(() => expect(calls.slice(-1)[0].path).toMatch(/gap=unlinked/));
    expect(await screen.findByText("Showing 1–50 of 120")).toBeInTheDocument();
  });

  it("says when nothing is missing", async () => {
    open(answer([]), "?gap=unowned");
    expect(await screen.findByText("Nothing is missing here.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download CSV" })).toBeDisabled();
  });
});
