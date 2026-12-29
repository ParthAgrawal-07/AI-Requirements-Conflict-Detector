// A copied link opens the same tab or filter (US-24), and the tour of the menu (NFR-15).
import { afterEach, describe, expect, it } from "vitest";
import { useLocation } from "react-router-dom";
import { useTab } from "../src/app/useAddress";
import { IssueList } from "../src/features/issues/IssueList";
import { startTour, Tour, TourOffer } from "../src/features/help/Tour";
import { act, mockApi, renderWithProviders, screen, waitFor } from "./test-utils";

afterEach(() => localStorage.clear());

const Address = () => <output>{useLocation().search}</output>;

function Page({ ids }: { ids: string[] }) {
  const [tab, setTab] = useTab(ids);
  return (
    <>
      <h1>{tab}</h1>
      {ids.map((id) => <button key={id} onClick={() => setTab(id)}>{id}</button>)}
      <Address />
    </>
  );
}

describe("useTab", () => {
  it("opens the tab of the link, and writes the one that is chosen", async () => {
    const { user } = renderWithProviders(<Page ids={["review", "checks"]} />, { route: "/x?tab=checks&a=1", path: "/x" });
    expect(screen.getByRole("heading")).toHaveTextContent("checks");
    await user.click(screen.getByRole("button", { name: "review" }));
    expect(screen.getByRole("status")).toHaveTextContent("?a=1");
    await user.click(screen.getByRole("button", { name: "checks" }));
    expect(screen.getByRole("status")).toHaveTextContent("?a=1&tab=checks");
  });

  it("opens the first tab when the link names one this person does not have", () => {
    renderWithProviders(<Page ids={["members", "roles"]} />, { route: "/x?tab=codes", path: "/x" });
    expect(screen.getByRole("heading")).toHaveTextContent("members");
  });
});

describe("IssueList", () => {
  it("takes its filters from the address and keeps them there", async () => {
    const { calls } = mockApi({
      "GET /api/v1/me/permissions": { role: null, permissions: [], protected_only: [] },
      "GET /api/v1/projects/p1/issues": { items: [], total: 0, limit: 20, offset: 0 },
    });
    const { user } = renderWithProviders(<><IssueList /><Address /></>, {
      route: "/w/w1/p/p1/issues?status=closed&label=login",
      path: "/w/:workspaceId/p/:projectId/issues",
    });
    await waitFor(() => expect(calls.some((c) => /status=closed/.test(c.path) && /label=login/.test(c.path))).toBe(true));
    expect(screen.getByRole("button", { name: "Closed" })).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "All" }));
    await user.click(screen.getByRole("button", { name: "Assigned to me" }));
    await user.clear(screen.getByLabelText("Label"));
    expect(screen.getByText(/^\?status/)).toHaveTextContent("?status=all&mine=true");
  });
});

describe("Tour", () => {
  const menu = (
    <>
      <nav className="sidebar">
        <a href="/w/w1/p/p1/requirements">Requirements</a>
        <a href="/help">Help</a>
      </nav>
      <TourOffer />
      <Tour />
    </>
  );

  it("is offered once, shows what is on the screen, and gives the focus back", async () => {
    const { user, unmount } = renderWithProviders(menu);
    await user.click(screen.getByRole("button", { name: "Show me" }));
    expect(screen.getByRole("dialog", { name: "Requirements" })).toHaveFocus();
    expect(screen.getByText("1 of 2")).toBeInTheDocument(); // the others are not in this menu
    expect(screen.getByRole("link", { name: "Requirements" })).toHaveClass("tour-target");
    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(screen.getByRole("dialog", { name: "Help" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Requirements" })).not.toHaveClass("tour-target");
    await user.click(screen.getByRole("button", { name: "Back" }));
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    unmount();
    renderWithProviders(menu);
    expect(screen.queryByText(/New here/)).not.toBeInTheDocument();
  });

  it("can be turned down, and tells about the menu where it is folded away", async () => {
    const { user } = renderWithProviders(<><TourOffer /><Tour /></>);
    await user.click(screen.getByRole("button", { name: "No thanks" }));
    expect(screen.queryByText(/New here/)).not.toBeInTheDocument();
    act(startTour);
    expect(screen.getByText("1 of 6")).toBeInTheDocument();
    for (let step = 1; step < 6; step += 1) await user.click(screen.getByRole("button", { name: "Next" }));
    await user.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
