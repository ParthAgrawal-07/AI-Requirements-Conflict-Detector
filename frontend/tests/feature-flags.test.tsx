// Feature switches: the administrator's page, and what the app hides (ADR-67).
import { afterEach, describe, expect, it, vi } from "vitest";
import { setAccessToken } from "../src/api/client";
import { FlagsPage } from "../src/features/admin/FlagsPage";
import { SuggestionPanel } from "../src/features/findings/SuggestionPanel";
import { mockApi, renderWithProviders, screen, waitFor } from "./test-utils";

const flag = (name: string, title: string, more = {}) => ({
  name, title, about: `About ${title}.`, percent: 100, shared_out: true, updated_at: null, updated_by: null, ...more,
});
const me = (platform_role: string | null) => ({
  id: "u1", email: "a@example.com", full_name: "Asha", platform_role, memberships: [],
});
const session = (role: string | null) => ({
  "POST /api/v1/auth/refresh": { access_token: "t", token_type: "bearer", expires_in: 3600 },
  "GET /api/v1/auth/me": me(role),
});

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe("the feature switches page", () => {
  it("lists every switch, and turns one off", async () => {
    const { calls } = mockApi({
      ...session("platform_admin"),
      "GET /api/v1/admin/flags": [
        flag("batch_edit", "Batch edit"),
        flag("alerts_to_apps", "Alerts", { percent: 0, shared_out: false, updated_at: "2026-12-27T08:00:00Z", updated_by: "Riya" }),
      ],
      "PUT /api/v1/admin/flags/batch_edit": flag("batch_edit", "Batch edit", { percent: 0 }),
    });
    const { user } = renderWithProviders(<FlagsPage />, { restoreSession: true });
    const batch = await screen.findByRole("group", { name: "Batch edit" });
    expect(screen.getByRole("group", { name: "Alerts" })).toHaveTextContent("Turn on");
    expect(screen.queryByLabelText("Share of workspaces for Alerts")).not.toBeInTheDocument();
    expect(screen.getByText(/by Riya/)).toBeInTheDocument();

    await user.click(batch.querySelector("button")!);
    expect(await screen.findByText("Batch edit: off")).toBeInTheDocument();
    expect(calls.find((call) => call.method === "PUT")?.body).toBe(JSON.stringify({ percent: 0 }));
  });

  it("turns one on for a share of the workspaces, and says why it could not", async () => {
    const { calls } = mockApi({
      ...session("platform_admin"),
      "GET /api/v1/admin/flags": [flag("batch_edit", "Batch edit", { percent: 0 })],
      "PUT /api/v1/admin/flags/batch_edit": [503, { error: { code: "service_unavailable", message: "Try again later" } }],
    });
    const { user } = renderWithProviders(<FlagsPage />, { restoreSession: true });
    await user.selectOptions(await screen.findByLabelText("Share of workspaces for Batch edit"), "25");
    await user.click(screen.getByRole("button", { name: "Turn on for this share" }));
    expect(await screen.findByText("Try again later")).toBeInTheDocument();
    expect(calls.find((call) => call.method === "PUT")?.body).toBe(JSON.stringify({ percent: 25 }));
  });

  it("is not for anybody else", async () => {
    const { calls } = mockApi(session(null));
    renderWithProviders(<FlagsPage />, { restoreSession: true });
    expect(await screen.findByText("Only a platform administrator can switch features.")).toBeInTheDocument();
    expect(calls.some((call) => call.path.includes("flags"))).toBe(false);
  });
});

describe("a feature that is off", () => {
  const permissions = (on: boolean) => ({
    workspace_id: "w", project_id: "p", role: { id: "r", name: "Owner", is_default: true },
    permissions: ["view"], protected_only: [], flags: { ai_suggestions: on },
  });
  const at = { route: "/w/w/p/p", path: "/w/:workspaceId/p/:projectId" };

  it.each([[true], [false]])("asks for suggestions only when they are on (%s)", async (on) => {
    const { calls } = mockApi({
      "GET /api/v1/me/permissions?project=p": permissions(on),
      "GET /api/v1/findings/f/suggestions": [202, { id: "s", status: "pending", options: [] }],
    });
    renderWithProviders(<SuggestionPanel findingId="f" />, at);
    await waitFor(() => expect(calls.some((call) => call.path.startsWith("/api/v1/me/permissions"))).toBe(true));
    if (on) expect(await screen.findByText("Generating suggestions…")).toBeInTheDocument();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(calls.some((call) => call.path.includes("suggestions"))).toBe(on);
  });
});
