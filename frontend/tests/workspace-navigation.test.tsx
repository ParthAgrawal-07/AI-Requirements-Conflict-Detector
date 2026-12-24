import { afterEach, describe, expect, it, vi } from "vitest";
import { Route, Routes } from "react-router-dom";
import { AppShell } from "../src/app/AppShell";
import { LoginPage } from "../src/features/auth/LoginPage";
import { mockApi, renderWithProviders, screen, waitFor, within } from "./test-utils";

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

function openWorkspace(compact: boolean) {
  vi.stubGlobal("matchMedia", () => ({
    matches: compact,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  mockApi({
    "GET /api/v1/workspaces": [],
    "GET /api/v1/workspaces/w1/projects": { items: [], total: 0 },
    "GET /api/v1/projects/p1/channels": [],
    "GET /api/v1/me/permissions": { permissions: [], protected_only: [] },
  });
  return renderWithProviders(
    <Routes>
      <Route path="/w/:workspaceId/p/:projectId" element={<AppShell />}>
        <Route index element={<h1>Project</h1>} />
        <Route path="review" element={<h1>Review Center</h1>} />
      </Route>
    </Routes>,
    { route: "/w/w1/p/p1" },
  );
}

describe("Workspace navigation (US-24, NFR-29)", () => {
  it("can expand the working area and restore the project links", async () => {
    const { user } = openWorkspace(false);
    await user.click(screen.getByRole("button", { name: "Hide sidebar" }));
    expect(screen.queryByRole("navigation", { name: "Main" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Show sidebar" }));
    const nav = within(screen.getByRole("navigation", { name: "Main" }));
    expect(nav.getByRole("link", { name: "Traceability" })).toHaveAttribute("href", "/w/w1/p/p1/traceability");
    expect(nav.getByRole("link", { name: "Project settings" })).toHaveAttribute("href", "/w/w1/p/p1/settings");
  });

  it("returns focus on Escape and closes the mobile menu after navigating", async () => {
    const { user } = openWorkspace(true);
    const toggle = screen.getByRole("button", { name: "Open navigation" });
    await user.click(toggle);
    expect(screen.getByRole("dialog", { name: "Navigation" })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(toggle).toHaveFocus();
    await user.click(toggle);
    await user.click(screen.getByRole("link", { name: "Review Center" }));
    expect(await screen.findByRole("heading", { name: "Review Center" })).toBeVisible();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getByRole("main")).toHaveFocus();
  });
});

it("shows and hides the password without submitting the sign-in form", async () => {
  const { calls } = mockApi({ "GET /api/v1/auth/signup-options": { open_signup: false } });
  const { user } = renderWithProviders(<LoginPage />);
  const field = screen.getByLabelText("Password");
  await user.type(field, "example");
  await user.click(screen.getByRole("button", { name: "Show password" }));
  expect(field).toHaveAttribute("type", "text");
  await user.click(screen.getByRole("button", { name: "Hide password" }));
  expect(field).toHaveAttribute("type", "password");
  expect(field).toHaveValue("example");
  expect(calls.some(({ method }) => method === "POST")).toBe(false);
});
