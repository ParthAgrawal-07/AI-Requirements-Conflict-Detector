// "Undo" on the message after a change (NFR-29): each is a second change on the server.
import { act, fireEvent } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useUndo } from "../src/app/useUndo";
import { FindingDrawer } from "../src/features/findings/FindingDrawer";
import { IssuePage } from "../src/features/issues/IssuePage";
import { DecisionRulesTab } from "../src/features/members/DecisionRulesTab";
import { RequirementsTable } from "../src/features/requirements/RequirementsTable";
import { DiscussionPanel } from "../src/features/discussion/DiscussionPanel";
import { mockApi, renderWithProviders, screen, waitFor } from "./test-utils";

const permissions = (...names: string[]) => ({
  workspace_id: "w1", project_id: "p1", role: { id: "r", name: "Analyst", is_default: true }, permissions: names, protected_only: [],
});
type Calls = ReturnType<typeof mockApi>["calls"];
const changes = (calls: Calls) =>
  calls
    .filter((call) => call.method !== "GET")
    .map((call) => [call.method, call.path.replace("/api/v1", ""), call.body ? JSON.parse(String(call.body)) : null] as unknown[]);
const undo = () => screen.findByRole("button", { name: "Undo" });

beforeEach(() => localStorage.clear());
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("undo", () => {
  function Trigger({ run }: { run: () => Promise<unknown> }) {
    const undoable = useUndo();
    return <button onClick={() => undoable("It is gone", run)}>Go</button>;
  }

  it("says how it went", async () => {
    const run = vi.fn().mockResolvedValueOnce(null).mockRejectedValueOnce(new Error("x"));
    const { user } = renderWithProviders(<Trigger run={run} />);
    await user.click(screen.getByRole("button", { name: "Go" }));
    await user.click(await undo());
    expect(await screen.findByText("Undone")).toBeInTheDocument();
    expect(screen.queryByText("It is gone")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Go" }));
    await user.click(await undo());
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not undo it");
  });

  it("stays long enough, and as long as somebody is on it", () => {
    vi.useFakeTimers();
    renderWithProviders(<Trigger run={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Go" }));
    act(() => vi.advanceTimersByTime(11_000));
    fireEvent.mouseEnter(screen.getByRole("status"));
    act(() => vi.advanceTimersByTime(60_000));
    expect(screen.getByText("It is gone")).toBeInTheDocument();
    fireEvent.mouseLeave(screen.getByRole("status"));
    act(() => vi.advanceTimersByTime(12_000));
    expect(screen.queryByText("It is gone")).not.toBeInTheDocument();
  });

  it("reopens a finding that was decided", async () => {
    const finding = {
      id: "f1", project_id: "p1", source: "AI", category: "Conflicting", status: "flagged", severity: "high", confidence: 0.8,
      confidence_percent: 80, low_confidence: false, explanation: "They differ.", evidence_spans: [], requirements: [],
      dependency_direction: null, vague_terms: [], missing_information: [], context_version: 1, prompt_version: "v2",
      analysis_run_id: null, created_at: "2026-11-01T10:00:00Z", ai_category: "Conflicting", clarification: null, resolved: false,
    };
    const { calls } = mockApi({
      "GET /api/v1/findings/f1": finding,
      "GET /api/v1/me/permissions?project=p1": permissions("view", "finding.review"),
      "POST /api/v1/findings/f1/review": { ...finding, status: "confirmed" },
    });
    const { user } = renderWithProviders(<FindingDrawer projectId="p1" findingId="f1" onClose={() => undefined} />);
    await user.click(await screen.findByRole("button", { name: "Confirm" }));
    await user.click(await undo());
    await waitFor(() =>
      expect(changes(calls)).toEqual([
        ["POST", "/findings/f1/review", { action: "confirm" }],
        ["POST", "/findings/f1/review", { action: "reopen" }],
      ]),
    );
  });

  it("puts back each requirement's own old group", async () => {
    const row = (n: number, group: string | null) => ({
      requirement_id: `r${n}`, project_id: "p1", document_id: "d1", source_req_id: `REQ-${n}`, body: `Requirement ${n}.`,
      location: null, order_index: n, stakeholder_group: group, is_protected: false, current_version: n, state: "Approved",
      origin: "document", owner_id: null, owner_name: null, section_heading: null, needs_review: false, review_reasons: [],
    });
    const { calls } = mockApi({
      "GET /api/v1/projects/p1/requirements": { items: [row(1, "Security"), row(2, null), row(3, "Security")], total: 3, limit: 50, offset: 0 },
      "GET /api/v1/me/permissions": permissions("view", "baseline.manage"),
      "POST /api/v1/projects/p1/requirements/batch": { changed: ["r1", "r2", "r3"], skipped: [] },
    });
    const { user } = renderWithProviders(<RequirementsTable projectId="p1" />, { route: "/r" });
    await user.click(await screen.findByRole("checkbox", { name: "Select the whole page" }));
    await user.selectOptions(screen.getByLabelText("What to do"), "Change the group");
    await user.type(screen.getByLabelText("New group"), "Legal");
    await user.click(screen.getByRole("button", { name: "Apply to 3" }));
    await user.click(await undo());
    await waitFor(() => expect(changes(calls)).toHaveLength(3));
    expect(changes(calls).slice(1).map(([, , body]) => body)).toEqual([
      { items: [{ requirement_id: "r1", version: 1 }, { requirement_id: "r3", version: 3 }], stakeholder_group: "Security" },
      { items: [{ requirement_id: "r2", version: 2 }], stakeholder_group: null },
    ]);
  });

  it("makes a deleted decision rule again, as it was", async () => {
    const rule = {
      id: "d1", name: "Security decides", priority: 7, is_default: false, specificity: 1, match_category: null, match_label: null,
      match_group: "Security", match_req_type: null, match_protected: null, owner: { kind: "role", id: "o1", name: "Owner" },
      required_reviewers: [{ kind: "user", id: "u1", name: "Meera" }], optional_reviewers: [],
    };
    const { calls } = mockApi({
      "GET /api/v1/projects/p1/decision-rules": [rule],
      "GET /api/v1/me/permissions?project=p1": permissions("view", "project.manage"),
      "DELETE /api/v1/decision-rules/d1": [204, null],
      "POST /api/v1/projects/p1/decision-rules": [201, rule],
    });
    const { user } = renderWithProviders(<DecisionRulesTab workspaceId="w1" projectId="p1" />);
    await user.click(await screen.findByRole("button", { name: "Delete rule Security decides" }));
    await user.click(await undo());
    await waitFor(() => expect(changes(calls)).toHaveLength(2));
    expect(changes(calls)[1][2]).toMatchObject({
      name: "Security decides", priority: 7, match_group: "Security", owner_kind: "role", owner_id: "o1",
      required_reviewers: [{ kind: "user", id: "u1" }], optional_reviewers: [],
    });
  });

  it("puts a removed link back on the side it came from", async () => {
    const link = {
      id: "l1", source_id: "r9", source_label: "REQ-9", target_id: "r1", target_label: "REQ-1", kind: "refines", direction: "incoming",
      note: "from the workshop", created_by: null, created_by_name: null, created_at: "2026-11-01T10:00:00Z", found_by: "person",
    };
    const { calls } = mockApi({
      "GET /api/v1/requirements/r1/social": { requirement_id: "r1", links: [link], reactions: [], watch: null, votes: null },
      "GET /api/v1/me/permissions?project=p1": permissions("view", "req.link"),
      "DELETE /api/v1/requirements/r1/links/l1": [204, null],
      "POST /api/v1/requirements/r9/links": [201, link],
    });
    const { user } = renderWithProviders(<DiscussionPanel projectId="p1" requirementId="r1" label="REQ-1" />);
    await user.click(await screen.findByRole("button", { name: /^Remove link/ }));
    await user.click(await undo());
    await waitFor(() =>
      expect(changes(calls)[1]).toEqual(["POST", "/requirements/r9/links", { target_id: "r1", kind: "refines", note: "from the workshop" }]),
    );
  });

  it("reopens an issue that was closed", async () => {
    const issue = {
      id: "i1", key: "ISS-1", number: 1, project_id: "p1", title: "They differ", body: "", status: "open", severity: null, category: null,
      labels: [], assignees: [], requirements: [], finding_id: null, created_at: "2026-11-01T10:00:00Z", updated_at: "2026-11-01T10:00:00Z",
      opened_by: null, close_reason: null, events: [],
    };
    const { calls } = mockApi({
      "GET /api/v1/issues/i1": issue,
      "GET /api/v1/issues/i1/comments": [],
      "GET /api/v1/me/permissions?project=p1": permissions("view", "issue.open"),
      "GET /api/v1/workspaces/w1/members": [],
      "PATCH /api/v1/issues/i1": { ...issue, status: "closed" },
    });
    const { user } = renderWithProviders(<IssuePage />, { route: "/w/w1/p/p1/issues/i1", path: "/w/:workspaceId/p/:projectId/issues/:issueId" });
    await user.click(await screen.findByRole("button", { name: "Close issue" }));
    await user.click(await undo());
    await waitFor(() => expect(changes(calls).map(([, , body]) => body)).toEqual([{ status: "closed" }, { status: "open" }]));
  });
});
