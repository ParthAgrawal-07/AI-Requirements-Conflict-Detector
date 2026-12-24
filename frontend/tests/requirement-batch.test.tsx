// Several requirements at once (US-04, US-36, US-37, ADR-54).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { RequirementsTable } from "../src/features/requirements/RequirementsTable";
import { mockApi, renderWithProviders, screen, waitFor, within } from "./test-utils";

const row = (n: number, group: string | null = null) => ({
  requirement_id: `r${n}`, project_id: "p1", document_id: "d1", source_req_id: n === 3 ? null : `REQ-${n}`,
  body: `Requirement number ${n}.`, location: null, order_index: n, stakeholder_group: group,
  is_protected: false, current_version: n, state: "Under_Review", origin: "document", owner_id: null,
  owner_name: null, section_heading: null, needs_review: false, review_reasons: [],
});
const permissions = (names: string[]) => ({
  workspace_id: "w1", project_id: "p1", role: { id: "r", name: "Analyst" }, permissions: names, protected_only: [],
});

function open(names: string[], more: Record<string, unknown> = {}) {
  const api = mockApi({
    "GET /api/v1/projects/p1/requirements": { items: [row(1, "Security"), row(2), row(3)], total: 3, limit: 50, offset: 0 },
    "GET /api/v1/me/permissions": permissions(names),
    ...more,
  });
  const sent = (): unknown => JSON.parse(String(api.calls.find((call) => call.method === "POST")?.body ?? "null"));
  return { ...api, sent, ...renderWithProviders(<RequirementsTable projectId="p1" />, { route: "/r" }) };
}
const BATCH = "POST /api/v1/projects/p1/requirements/batch";

beforeEach(() => localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

describe("changing several requirements", () => {
  it("offers nothing to select to who may only read", async () => {
    open(["view", "req.propose"]);
    await screen.findByText("Requirement number 1.");
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });

  it("sends what was seen, and keeps selected what was not changed, with the reason", async () => {
    const { user, sent } = open(["view", "baseline.manage"], {
      [BATCH]: { changed: ["r1"], skipped: [{ requirement_id: "r3", code: "open_high_severity", message: "A High finding is open" }] },
    });
    await user.click(await screen.findByRole("checkbox", { name: "Select REQ-1" }));
    await user.click(screen.getByRole("checkbox", { name: "Select Requirement number 3." }));
    const bar = within(screen.getByRole("region", { name: "Change the selected requirements" }));
    expect(bar.getByText("2 selected")).toBeInTheDocument();
    await user.selectOptions(bar.getByLabelText("What to do"), "Approve");
    await user.click(bar.getByRole("button", { name: "Apply to 2" }));

    expect(await screen.findByText("1 requirement changed")).toBeInTheDocument();
    expect(sent()).toEqual({
      items: [{ requirement_id: "r1", version: 1 }, { requirement_id: "r3", version: 3 }],
      state: "Approved",
    });
    expect(bar.getByRole("listitem")).toHaveTextContent("A High finding is open: “Requirement number 3.”");
    expect(screen.getByRole("checkbox", { name: "Select REQ-1" })).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Select Requirement number 3." })).toBeChecked();
    await user.click(bar.getByRole("button", { name: "Clear the selection" }));
    expect(screen.queryByText(/A High finding is open/)).not.toBeInTheDocument();
  });

  it("selects the page, and clears a group with an empty one", async () => {
    const { user, sent } = open(["view", "baseline.manage"], { [BATCH]: { changed: ["r1", "r2", "r3"], skipped: [] } });
    const all = await screen.findByRole("checkbox", { name: "Select the whole page" });
    await user.click(screen.getByRole("checkbox", { name: "Select REQ-2" }));
    expect(all).toBePartiallyChecked();
    await user.click(all);
    expect(screen.queryByRole("button", { name: "Select the whole page" })).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("What to do"), "Change the group");
    await user.click(screen.getByRole("button", { name: "Apply to 3" }));
    await waitFor(() => expect(sent()).toMatchObject({ stakeholder_group: null }));
    await waitFor(() => expect(screen.queryByText(/selected$/)).not.toBeInTheDocument());
  });

  it("asks for a reason to reject, and only offers what the member may do", async () => {
    const { user, sent } = open(["view", "baseline.manage"], { [BATCH]: { changed: ["r1"], skipped: [] } });
    await user.click(await screen.findByRole("checkbox", { name: "Select REQ-1" }));
    const action = screen.getByLabelText("What to do");
    expect(within(action).queryByRole("option", { name: "Mark as implemented" })).not.toBeInTheDocument();
    await user.selectOptions(action, "Reject");
    await user.click(screen.getByRole("button", { name: "Apply to 1" }));
    expect(sent()).toBeNull();
    await user.type(screen.getByLabelText("Reason"), "Out of scope");
    await user.click(screen.getByRole("button", { name: "Apply to 1" }));
    await waitFor(() => expect(sent()).toMatchObject({ state: "Rejected", reason: "Out of scope" }));
  });

  it("protects several", async () => {
    const { user, sent } = open(["view", "req.protect"], { "POST /api/v1/projects/p1/protection": { protected: [], missing: [] } });
    await user.click(await screen.findByRole("checkbox", { name: "Select REQ-1" }));
    await user.click(screen.getByRole("button", { name: "Apply to 1" }));
    await waitFor(() => expect(sent()).toEqual({ requirement_ids: ["r1"] }));
    expect(await screen.findByText("1 requirement changed")).toBeInTheDocument();
  });

  it("says why nothing was changed", async () => {
    const refusal = { error: { code: "unknown_owner", message: "The owner must be a member of this workspace" } };
    const { user } = open(["view", "baseline.manage"], { [BATCH]: [400, refusal] });
    await user.click(await screen.findByRole("checkbox", { name: "Select REQ-1" }));
    await user.click(screen.getByRole("button", { name: "Apply to 1" }));
    expect(await screen.findByText("The owner must be a member of this workspace")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Select REQ-1" })).toBeChecked();
  });
});
