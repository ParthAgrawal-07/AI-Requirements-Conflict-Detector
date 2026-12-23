import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ReviewCenterPage } from "../src/features/review/ReviewCenterPage";
import type { Finding } from "../src/features/findings/api";
import { mockApi, renderWithProviders, screen, waitFor, within } from "./test-utils";

const make = (n: number, extra: Partial<Finding> = {}, isProtected = false): Finding => ({
  id: `f${n}`, project_id: "p1", source: "AI", category: "Ambiguous", status: "flagged", severity: "high",
  confidence: 0.8, confidence_percent: 80, low_confidence: false, explanation: `Why ${n}.`,
  evidence_spans: [{ requirement_id: `r${n}`, label: `REQ-${n}`, quote: "soon", start: 0, end: 4 }],
  requirements: [{ id: `r${n}`, label: `REQ-${n}`, body: "soon enough", state: "Approved", is_protected: isProtected, origin: "document", section_heading: null, location: null, document_id: "d1", origin_message_id: null }],
  dependency_direction: null, vague_terms: [], missing_information: [], context_version: 1,
  prompt_version: "v2", analysis_run_id: null, created_at: "2026-11-01T10:00:00Z", clarification: null, ...extra,
});
const permissions = (granted: string[]) => ({
  workspace_id: "w1",
  project_id: "p1",
  role: { id: "r", name: "Analyst", is_default: true },
  permissions: granted,
  protected_only: [],
});
const F = "/api/v1/projects/p1/findings";

/** A small server: a decision takes the finding out of the queue, as the real one does. */
function server(findings: Finding[], granted = ["view", "finding.review"], more: Record<string, unknown> = {}) {
  const routes: Record<string, unknown> = {
    "GET /api/v1/me/permissions?project=p1": permissions(granted),
    "GET /api/v1/workspaces/w1/members": [{ user: { id: "u2", full_name: "Asha", email: "a@x.org" }, role: { id: "x", name: "Analyst" }, stakeholder_group: null, joined_at: "" }],
    ...more,
  };
  const refresh = () => {
    const waiting = findings.filter((f) => f.status === "flagged");
    routes[`GET ${F}`] = { items: waiting, total: waiting.length, limit: 50, offset: 0 };
    routes[`GET ${F}/review-progress`] = { total: 10, waiting: waiting.length, waiting_for_me: 1, overdue: 0 };
    for (const f of findings) {
      routes[`GET /api/v1/findings/${f.id}`] = f;
      const decide = (status: Finding["status"]) => ({ ...f, status });
      routes[`POST /api/v1/findings/${f.id}/review`] = decide(f.status === "flagged" ? "confirmed" : "flagged");
    }
  };
  refresh();
  const api = mockApi(routes);
  const real = api.fetchMock.getMockImplementation()!;
  api.fetchMock.mockImplementation(async (input, init) => {
    const response = await real(input, init);
    const id = /findings\/(f\d)\/review$/.exec(String(input))?.[1];
    if (id && init?.method === "POST") {
      const found = findings.find((f) => f.id === id)!;
      const { action } = JSON.parse(String(init.body)) as { action: string };
      found.status = action === "reopen" ? "flagged" : action === "confirm" ? "confirmed" : "dismissed";
      refresh();
    }
    return response;
  });
  const view = renderWithProviders(<ReviewCenterPage />, { route: "/w/w1/p/p1/review", path: "/w/:workspaceId/p/:projectId/review" });
  return { ...api, ...view };
}
const title = (n: number) => screen.findByRole("heading", { name: `Ambiguous: REQ-${n}` });
const ready = () => screen.findByRole("button", { name: "Confirm" });

beforeEach(() => localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

describe("ReviewCenterPage", () => {
  it("opens the first finding, shows the progress, and J and K move", async () => {
    const { user } = server([make(1), make(2)]);
    await title(1);
    expect(screen.getByText(/8 of 10 decided · 1 for you/)).toBeInTheDocument();
    expect(screen.getByText("1 of 2")).toBeInTheDocument();
    expect(screen.getByText("soon").tagName).toBe("MARK");
    await user.keyboard("j");
    expect(await title(2)).toHaveFocus();
    await user.keyboard("j"); // the last one: nothing further
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
    await user.keyboard("k");
    await title(1);
  });

  it("A asks before it accepts, then moves on; Undo brings it back", async () => {
    const { user, calls } = server([make(1), make(2)]);
    await ready();
    await user.keyboard("a");
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await user.click(screen.getByRole("button", { name: "Confirm finding" }));
    await title(2);
    expect(await screen.findByText("1 waiting")).toBeInTheDocument();
    expect(screen.getByText(/REQ-1: accepted/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Undo" }));
    await title(1);
    const last = calls.filter((c) => c.method === "POST").pop()!;
    expect(last.path).toBe("/api/v1/findings/f1/review");
    expect(JSON.parse(String(last.body))).toEqual({ action: "reopen" });
  });

  it("D needs a reason; letters typed there are text; Escape closes it", async () => {
    const { user, calls } = server([make(1), make(2)]);
    await ready();
    await user.keyboard("d");
    const reason = screen.getByLabelText("Why is it not a real issue?");
    expect(reason).toHaveFocus();
    await user.keyboard("jack");
    expect(reason).toHaveValue("jack");
    await user.keyboard("{Escape}");
    expect(reason).not.toBeInTheDocument();
    await title(1);

    await user.keyboard("d");
    await user.type(screen.getByLabelText("Why is it not a real issue?"), "Same thing");
    await user.click(screen.getByRole("button", { name: "Dismiss" }));
    await title(2);
    const post = calls.find((c) => c.method === "POST")!;
    expect(JSON.parse(String(post.body))).toEqual({ action: "dismiss", reason: expect.stringContaining("Same thing") });
  });

  it("C asks for a clarification, / goes to the search, and shortcuts can be off", async () => {
    const { user, calls } = server([make(1), make(2)], undefined, { "POST /api/v1/findings/f1/clarification": [202, null] });
    await ready();
    await user.keyboard("c");
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/f1/clarification"))).toBe(true));
    await user.keyboard("/");
    const search = screen.getByLabelText("Search");
    expect(search).toHaveFocus();
    await user.keyboard("req");
    await waitFor(() => expect(calls.some((c) => c.path.includes("q=req"))).toBe(true));
    await user.keyboard("{Escape}");
    await user.click(screen.getByLabelText("Keyboard shortcuts"));
    await user.keyboard("j");
    expect(screen.getByRole("heading", { name: "Ambiguous: REQ-1" })).toBeInTheDocument();
  });

  it("dismisses the ticked ones with one reason and says what was skipped", async () => {
    const { user, calls } = server([make(1), make(2), make(3, {}, true)], undefined, {
      [`POST ${F}/dismiss`]: { dismissed: ["f1"], skipped: [{ finding_id: "f2", code: "already_decided", message: "Somebody decided it already" }] },
    });
    await ready();
    expect(screen.getByLabelText("Select REQ-3")).toBeDisabled(); // protected
    await user.click(screen.getByLabelText("Select REQ-1"));
    await user.click(screen.getByLabelText("Select REQ-2"));
    await user.click(screen.getByRole("button", { name: "Dismiss 2 selected…" }));
    await user.type(screen.getByLabelText("Why are these 2 not real issues?"), "Glossary terms");
    await user.click(screen.getByRole("button", { name: "Dismiss 2" }));
    expect(await screen.findByText(/1 dismissed, 1 left as they were: Somebody decided it already/)).toBeInTheDocument();
    const post = calls.find((c) => c.path === `${F}/dismiss`)!;
    expect(JSON.parse(String(post.body))).toEqual({ finding_ids: ["f1", "f2"], reason: "Glossary terms" });
  });

  it("assigns a reviewer and a day", async () => {
    const { user, calls } = server([make(1)], undefined, {
      "PUT /api/v1/findings/f1/assignment": make(1, { reviewer_id: "u2", review_due_on: "2027-01-15" }),
    });
    const form = await screen.findByRole("form", { name: "Assignment" });
    await within(form).findByRole("option", { name: "Asha" });
    await user.selectOptions(within(form).getByLabelText("Reviewer"), "Asha");
    await user.type(within(form).getByLabelText("Decide by"), "2027-01-15");
    await user.click(within(form).getByRole("button", { name: "Save" }));
    await screen.findByText("Assignment saved");
    const put = calls.find((c) => c.method === "PUT")!;
    expect(JSON.parse(String(put.body))).toEqual({ reviewer_id: "u2", due_on: "2027-01-15" });
  });

  it("offers a viewer nothing to decide, by button or by key", async () => {
    const { user } = server([make(1, { reviewer_id: "u2", review_due_on: "2027-01-15" })], ["view"]);
    expect(await screen.findByText(/Assigned to Asha, due 2027-01-15/)).toBeInTheDocument();
    await user.keyboard("a");
    expect(screen.queryByRole("button", { name: /Confirm|Dismiss|Save|Ask/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: /Select/ })).not.toBeInTheDocument();
  });

  it("says when nothing waits", async () => {
    server([]);
    expect(await screen.findByText("Nothing is waiting here")).toBeInTheDocument();
  });
});
