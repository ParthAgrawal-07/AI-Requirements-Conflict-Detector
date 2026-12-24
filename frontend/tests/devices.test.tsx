// Where the person is signed in, and signing out from there (US-19, ADR-56).
import { afterEach, describe, expect, it, vi } from "vitest";
import { DevicesCard } from "../src/features/auth/DevicesCard";
import { mockApi, renderWithProviders, screen, waitFor, within } from "./test-utils";

const device = (id: string, name: string, more = {}) => ({
  id, device: name, signed_in_at: "2026-12-01T08:00:00Z", last_used_at: "2026-12-02T08:00:00Z", current: false, ...more,
});
const LIST = "GET /api/v1/auth/sessions";
const here = device("a", "Chrome on Windows", { current: true });

afterEach(() => vi.unstubAllGlobals());

describe("signed-in devices", () => {
  it("lists them, and signs one of the others out", async () => {
    const recent = new Date(Date.now() - 20 * 60 * 1000).toISOString();
    const { calls } = mockApi({
      [LIST]: [here, device("b", "Safari on iPhone", { last_used_at: recent }), device("c", "Firefox on Linux")],
      "DELETE /api/v1/auth/sessions/b": [204, null],
    });
    const { user } = renderWithProviders(<DevicesCard />);
    const row = async (name: string) => within((await screen.findByText(name)).closest("tr")!);
    expect((await row("Chrome on Windows")).getByText("This device")).toBeInTheDocument();
    expect((await row("Chrome on Windows")).queryByRole("button")).not.toBeInTheDocument();
    expect((await row("Safari on iPhone")).getByText("In the last hour")).toBeInTheDocument();
    expect((await row("Firefox on Linux")).getByText(/2026/, { selector: "td:nth-child(3)" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^Sign out Safari on iPhone/ }));
    expect(await screen.findByText("Safari on iPhone is signed out")).toBeInTheDocument();
    await waitFor(() => expect(calls.filter((c) => c.method === "GET")).toHaveLength(2));
  });

  it("signs out all others at once, and says why it could not", async () => {
    mockApi({
      [LIST]: [here, device("b", "Safari on iPhone")],
      "POST /api/v1/auth/sessions/end-others": [409, { error: { code: "session_unknown", message: "Reload the page and try again" } }],
    });
    const { user } = renderWithProviders(<DevicesCard />);
    await user.click(await screen.findByRole("button", { name: "Sign out all other devices" }));
    expect(await screen.findByText("Reload the page and try again")).toBeInTheDocument();
  });

  it("offers nothing to sign out when this is the only one", async () => {
    mockApi({ [LIST]: [here] });
    renderWithProviders(<DevicesCard />);
    await screen.findByText("This device");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
