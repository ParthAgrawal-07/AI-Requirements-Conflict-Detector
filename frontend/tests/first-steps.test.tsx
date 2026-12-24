import { fireEvent } from "@testing-library/react";
import { useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GoTo } from "../src/features/goto/GoTo";
import { FirstSteps, type FirstStepsProps } from "../src/features/projects/FirstSteps";
import { mockApi, renderWithProviders, screen, waitFor, within } from "./test-utils";

const page = (items: unknown[], total = items.length) => ({ items, total, limit: 20, offset: 0 });
beforeEach(() => localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

describe("first steps", () => {
  const show = (over: Partial<FirstStepsProps> = {}, api: Record<string, unknown> = {}) => {
    const mocked = mockApi({
      "GET /api/v1/projects/p1/baselines": [],
      "GET /api/v1/workspaces/w1/members": [{}, {}],
      "GET /api/v1/projects/p1/findings": page([]),
      ...api,
    });
    const onUpload = vi.fn();
    const props = { projectId: "p1", contextConfirmed: true, hasDocuments: false, canInvite: true, onUpload, ...over };
    return { ...mocked, onUpload, ...renderWithProviders(<FirstSteps {...props} />, { route: "/w/w1/p/p1", path: "/w/:workspaceId/p/:projectId" }) };
  };
  const step = (name: string) => screen.getByText(name).closest("li")!;

  it("ticks what the project already has and points at the next step", async () => {
    const { user, onUpload } = show();
    expect(await screen.findByText("2 of 5 done")).toBeInTheDocument();
    expect(within(step("Confirm the project context")).getByText("(done)", { exact: false })).toBeInTheDocument();
    expect(step("Upload the SRS")).toHaveAttribute("aria-current", "step");
    await user.click(screen.getByRole("button", { name: "Choose a file" }));
    expect(onUpload).toHaveBeenCalled();
    expect(screen.getByRole("link", { name: "Open the Review Center" })).toHaveAttribute("href", "/w/w1/p/p1/review");
  });

  it("counts a decided finding, and leaves out what the member may not do", async () => {
    show({ hasDocuments: true, canInvite: false }, { "GET /api/v1/projects/p1/findings": page([{}], 3) });
    expect(await screen.findByText("3 of 4 done")).toBeInTheDocument();
    expect(screen.queryByText("Invite the team")).not.toBeInTheDocument();
    expect(step("Freeze the first baseline")).toHaveAttribute("aria-current", "step");
  });

  it("is gone after the first baseline, and asks for nothing else", async () => {
    const { calls } = show({}, { "GET /api/v1/projects/p1/baselines": [{ id: "b1" }] });
    await waitFor(() => expect(calls.some((c) => c.path.includes("/baselines"))).toBe(true));
    expect(screen.queryByText("First steps")).not.toBeInTheDocument();
    expect(calls.some((c) => c.path.includes("/findings"))).toBe(false);
  });

  it("stays hidden once hidden", async () => {
    const first = show();
    await first.user.click(await screen.findByRole("button", { name: "Hide these steps" }));
    expect(screen.queryByText("First steps")).not.toBeInTheDocument();
    first.unmount();
    show();
    expect(screen.queryByText("First steps")).not.toBeInTheDocument();
  });
});

let address = "";
function Address() {
  const { pathname, search } = useLocation();
  address = pathname + search;
  return null;
}

describe("Go to (Ctrl+K)", () => {
  const REQ = { requirement_id: "r1", source_req_id: "REQ-014", body: "Sessions end after 30 minutes." };
  const show = (projectId?: string) => {
    const mocked = mockApi({ "GET /api/v1/projects/p1/requirements": page([REQ]) });
    return { ...mocked, ...renderWithProviders(<><GoTo workspaceId="w1" projectId={projectId} /><Address /></>, { route: "/x" }) };
  };
  const field = async () => {
    const input = await screen.findByRole("combobox");
    await waitFor(() => expect(input).toHaveFocus());
    return input;
  };

  it("opens a page from the keyboard alone", async () => {
    const { user, calls } = show("p1");
    await user.keyboard("{Control>}k{/Control}");
    await user.type(await field(), "r");
    expect(calls).toHaveLength(0); // one letter searches only the pages
    await user.clear(screen.getByRole("combobox"));
    await user.keyboard("{ArrowDown}{ArrowDown}{Enter}");
    expect(address).toBe("/w/w1/p/p1/map");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("finds a requirement and opens it on the map", async () => {
    const { user, calls } = show("p1");
    await user.click(screen.getByRole("button", { name: /Go to/ }));
    await user.type(await field(), "014");
    await user.click(await screen.findByRole("option", { name: /^REQ-014/ }));
    // Only what was typed is ever asked: a list of everything would put another one first.
    expect(calls.length).toBeGreaterThan(0);
    expect(calls.every((call) => call.path.includes("q=014"))).toBe(true);
    expect(address).toBe("/w/w1/p/p1/map?focus=r1");
  });

  it("offers only pages outside a project, and never opens over another dialog", async () => {
    const { user } = show();
    const other = document.body.appendChild(document.createElement("div"));
    other.setAttribute("role", "dialog");
    other.setAttribute("aria-modal", "true");
    fireEvent.keyDown(document, { key: "k", ctrlKey: true });
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    other.remove();
    fireEvent.keyDown(document, { key: "K", metaKey: true });
    await field();
    expect(screen.queryByRole("option", { name: "Map" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("option", { name: "Inbox" }));
    expect(address).toBe("/inbox");
  });
});
