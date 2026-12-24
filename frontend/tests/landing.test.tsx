import { afterEach, describe, expect, it, vi } from "vitest";
import { useRoutes } from "react-router-dom";
import { routes } from "../src/app/routes";
import { mockApi, renderWithProviders, screen, within } from "./test-utils";

function RoutedApp() {
  return useRoutes(routes);
}

afterEach(() => vi.unstubAllGlobals());

describe("Public home (US-05, US-19, ADR-37)", () => {
  it("lets visitors explore findings and fixes without sending project data", async () => {
    const { calls } = mockApi({ "GET /api/v1/auth/signup-options": { open_signup: true } });
    const { user } = renderWithProviders(<RoutedApp />);
    const demo = within(await screen.findByRole("region", { name: "Interactive demo" }));
    for (const [name, title] of [
      ["Duplicates", "Two alerts for one payment"],
      ["Ambiguity", "Unclear response time"],
      ["Gaps", "Missing failure case"],
      ["Dependencies", "Verification before transfer"],
      ["Conflicts", "Session timeout conflict"],
    ]) {
      const button = demo.getByRole("button", { name });
      await user.click(button);
      expect(button).toHaveAttribute("aria-pressed", "true");
      expect(demo.getByRole("heading", { name: title })).toBeVisible();
      await user.click(demo.getByRole("button", { name: "See suggested fix" }));
      expect(demo.getByRole("link", { name: "Create account" })).toHaveAttribute("href", "/register");
    }
    await user.click(demo.getByRole("button", { name: "Back to analysis" }));
    expect(demo.getByText("AI analysis")).toBeVisible();
    expect(calls.map(({ path }) => path)).toEqual(["/api/v1/auth/signup-options"]);
  });

  it.each([
    { result: { open_signup: false } },
    { result: [503, {}] },
  ])("offers join codes when registration is unavailable ($result)", async ({ result }) => {
    mockApi({ "GET /api/v1/auth/signup-options": result });
    const { user } = renderWithProviders(<RoutedApp />);
    const start = await screen.findByRole("link", { name: "Get started" });
    expect(start).toHaveAttribute("href", "/signup");
    await user.click(start);
    expect(await screen.findByRole("heading", { name: "Join your team" })).toBeVisible();
  });

  it("closes navigation with Escape and returns focus to the menu button", async () => {
    mockApi({ "GET /api/v1/auth/signup-options": { open_signup: true } });
    const { user } = renderWithProviders(<RoutedApp />);
    const menu = await screen.findByRole("button", { name: "Menu" });
    await user.click(menu);
    expect(menu).toHaveAttribute("aria-expanded", "true");
    await user.tab();
    await user.keyboard("{Escape}");
    expect(menu).toHaveAttribute("aria-expanded", "false");
    expect(menu).toHaveFocus();
  });
});
