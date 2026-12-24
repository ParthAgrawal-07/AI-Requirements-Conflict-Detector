// System status (NFR-08, ADR-40): each component has a word, and failed jobs can be started again.
import { afterEach, describe, expect, it, vi } from "vitest";
import { SystemStatusTab } from "../src/features/members/SystemStatusTab";
import { mockApi, renderWithProviders, screen, waitFor, within } from "./test-utils";

afterEach(() => vi.unstubAllGlobals());

const at = "2026-12-22T10:00:00Z";
const status = {
  checked_at: at,
  components: [
    { component: "api", state: "operational", detail: null, reported_at: null },
    { component: "embeddings", state: "unavailable", detail: "The model is not installed.", reported_at: at },
    { component: "ai_classification", state: "rate_limited", detail: "Limit reached.", reported_at: at },
    { component: "rule_based_analysis", state: "operational", detail: null, reported_at: at },
  ],
};
const failed = {
  items: [{ job_id: "j1", task: "documents.process", attempts: 4, last_error: "Storage was down.", finished_at: at }],
  total: 1,
};

describe("SystemStatusTab", () => {
  it("says in words what works and what does not", async () => {
    mockApi({
      "GET /api/v1/projects/p1/system-status": status,
      "GET /api/v1/projects/p1/jobs": { items: [], total: 0 },
    });
    renderWithProviders(<SystemStatusTab projectId="p1" />);
    const rows = within(await screen.findByRole("list", { name: "Components" })).getAllByRole("listitem");
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringMatching(/^API.*Working/),
      expect.stringMatching(/^Similarity model.*Not available.*The model is not installed\./),
      expect.stringMatching(/^AI classification.*Rate limited/),
      expect.stringMatching(/^Rule-based analysis.*Working/),
    ]);
    expect(await screen.findByText(/^None\./)).toBeInTheDocument();
  });

  it("starts a failed job again", async () => {
    const { calls } = mockApi({
      "GET /api/v1/projects/p1/system-status": status,
      "GET /api/v1/projects/p1/jobs": failed,
      "POST /api/v1/projects/p1/jobs/j1/retry": [202, {}],
    });
    const { user } = renderWithProviders(<SystemStatusTab projectId="p1" />);
    expect(await screen.findByText(/Storage was down\. 4 attempts/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/jobs/j1/retry"))).toBe(true));
    expect(await screen.findByText("Started again")).toBeInTheDocument();
  });

  it("says so when the status cannot be read", async () => {
    mockApi({
      "GET /api/v1/projects/p1/system-status": [503, { error: { code: "x", message: "Down." } }],
      "GET /api/v1/projects/p1/jobs": failed,
    });
    renderWithProviders(<SystemStatusTab projectId="p1" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("could not be read");
  });
});
