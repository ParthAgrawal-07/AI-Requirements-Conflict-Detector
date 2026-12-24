import { fireEvent } from "@testing-library/react";
import { useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { RequirementsTable } from "../src/features/requirements/RequirementsTable";
import { mockApi, renderWithProviders, screen, waitFor, within } from "./test-utils";

const row = (n: number) => ({
  requirement_id: `r${n}`, project_id: "p1", document_id: "d1", source_req_id: `REQ-${n}`,
  body: `Requirement number ${n}.`, location: null, order_index: n, stakeholder_group: "Security",
  is_protected: false, current_version: 1, state: "Approved", origin: "document", owner_id: null,
  owner_name: null, section_heading: "3.2 Sessions", needs_review: false, review_reasons: [],
});

let address = "";
function Address() {
  const { pathname, search } = useLocation();
  address = pathname + search;
  return null;
}
const open = (route = "/r", total = 120) => {
  const api = mockApi({
    "GET /api/v1/projects/p1/requirements": { items: [row(1)], total, limit: 50, offset: 0 },
  });
  const view = renderWithProviders(<><RequirementsTable projectId="p1" /><Address /></>, { route });
  return { ...api, ...view };
};
const last = (calls: { path: string }[]) =>
  new URLSearchParams(calls.filter((c) => c.path.includes("/requirements")).slice(-1)[0].path.split("?")[1]);

beforeEach(() => localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

describe("requirement filters in the address", () => {
  it("opens a shared link with its filters, search and page", async () => {
    const { calls } = open("/r?show=Approved&origin=document&q=session&page=2");
    await screen.findByText("Requirement number 1.");
    expect(Object.fromEntries(last(calls))).toEqual({
      q: "session", state: "Approved", origin: "document", limit: "50", offset: "50",
    });
    expect(screen.getByRole("button", { name: "Approved" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByLabelText("Search requirements")).toHaveValue("session");
  });

  it("writes each choice to the address and goes back to the first page", async () => {
    const { user } = open("/r?page=2");
    await screen.findByText("Requirement number 1.");
    await user.type(screen.getByLabelText("Search requirements"), "login");
    await waitFor(() => expect(address).toBe("/r?q=login"));
    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(address).toBe("/r?q=login&page=2");
    await user.click(screen.getByRole("button", { name: "Proposed" }));
    expect(address).toBe("/r?q=login&show=Proposed");
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(address).toBe("/r");
    expect(screen.getByLabelText("Search requirements")).toHaveValue("");
  });

  it("shows the last page when a link points past the end", async () => {
    open("/r?page=99");
    await waitFor(() => expect(address).toBe("/r?page=3"));
  });

  it("ignores values it does not know", async () => {
    const { calls } = open("/r?show=nonsense&origin=nowhere&page=-4");
    await screen.findByText("Requirement number 1.");
    expect(Object.fromEntries(last(calls))).toEqual({ limit: "50", offset: "0" });
  });
});

describe("view options", () => {
  it("hides and adds columns, changes the page size, and remembers both", async () => {
    const first = open();
    await screen.findByText("Requirement number 1.");
    expect(screen.queryByRole("columnheader", { name: "Section" })).not.toBeInTheDocument();
    await first.user.click(screen.getByRole("button", { name: "View options" }));
    await first.user.click(screen.getByRole("checkbox", { name: "Section" }));
    await first.user.click(screen.getByRole("checkbox", { name: "Owner" }));
    await first.user.selectOptions(screen.getByLabelText("Rows per page"), "25");
    first.unmount();

    const { calls } = open();
    await screen.findByText("3.2 Sessions");
    expect(screen.getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      "ID", "Statement", "State", "Origin", "Group", "Section",
    ]);
    expect(last(calls).get("limit")).toBe("25");
  });

  it("saves a view, opens it later, and removes it", async () => {
    const { user } = open("/r?show=Approved&q=session&page=2");
    await screen.findByText("Requirement number 1.");
    await user.click(screen.getByRole("button", { name: "View options" }));
    const dialog = screen.getByRole("dialog", { name: "View options" });
    await user.type(within(dialog).getByLabelText("Name"), "Approved sessions");
    await user.click(within(dialog).getByRole("button", { name: "Save view" }));
    await user.keyboard("{Escape}");
    const select = screen.getByLabelText("Saved view");
    expect(select).toHaveValue("Approved sessions");

    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(select).toHaveValue("");
    await user.selectOptions(select, "Approved sessions");
    expect(address).toBe("/r?show=Approved&q=session");

    await user.click(screen.getByRole("button", { name: "View options" }));
    await user.click(screen.getByRole("button", { name: "Remove the view Approved sessions" }));
    expect(screen.queryByLabelText("Saved view")).not.toBeInTheDocument();
  });

  it("starts from the defaults when the stored choice is broken", async () => {
    localStorage.setItem("rcd.requirement-views..p1", "{oops");
    localStorage.setItem("rcd.requirement-views.u1.p1", JSON.stringify({ layout: { columns: "x", pageSize: 9999 }, views: [null, { name: 1 }] }));
    const { calls } = open();
    await screen.findByText("Requirement number 1.");
    expect(last(calls).get("limit")).toBe("50");
    fireEvent.click(screen.getByRole("button", { name: "View options" }));
    expect(screen.getByRole("checkbox", { name: "State" })).toBeChecked();
  });
});
