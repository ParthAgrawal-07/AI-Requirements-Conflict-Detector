import { afterEach, describe, expect, it, vi } from "vitest";
import { ForgotPasswordPage, ResetPasswordPage } from "../src/features/auth/PasswordResetPages";
import { LoginPage } from "../src/features/auth/LoginPage";
import { mockApi, renderWithProviders, screen, waitFor } from "./test-utils";

// A forgotten password (ADR-75): ask for a link, then set a new one with it.
const OPTIONS = "GET /api/v1/auth/signup-options";
const FORGOT = "POST /api/v1/auth/password/forgot";
const RESET = "POST /api/v1/auth/password/reset";

const sent = (calls: { body: unknown }[]) => JSON.parse(String(calls[calls.length - 1]?.body)) as unknown;

afterEach(() => vi.unstubAllGlobals());

describe("the sign-in page", () => {
  it("offers a new password where the server can send mail", async () => {
    mockApi({ [OPTIONS]: { open_signup: false, password_reset: true } });
    renderWithProviders(<LoginPage />, { route: "/login", path: "/login" });
    expect(await screen.findByRole("link", { name: "Forgot your password?" })).toHaveAttribute("href", "/forgot-password");
  });

  it("does not offer it elsewhere", async () => {
    const { fetchMock } = mockApi({ [OPTIONS]: { open_signup: false, password_reset: false } });
    renderWithProviders(<LoginPage />, { route: "/login", path: "/login" });
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(screen.queryByRole("link", { name: "Forgot your password?" })).not.toBeInTheDocument();
  });
});

describe("ForgotPasswordPage", () => {
  it("sends the link and lets the person try again", async () => {
    const { calls } = mockApi({ [FORGOT]: { status: "link_sent", expires_in_minutes: 60 } });
    const { user } = renderWithProviders(<ForgotPasswordPage />, { route: "/forgot-password", path: "/forgot-password" });
    await user.type(screen.getByLabelText("Work email"), "asha@acme.in");
    await user.click(screen.getByRole("button", { name: "Send the link" }));

    expect(await screen.findByRole("heading", { name: "Check your inbox" })).toBeInTheDocument();
    expect(sent(calls)).toEqual({ email: "asha@acme.in" });
    await user.click(screen.getByRole("button", { name: "try again" }));
    expect(screen.getByLabelText("Work email")).toHaveValue("asha@acme.in");
  });

  it("says when it did not work", async () => {
    mockApi({});
    const { user } = renderWithProviders(<ForgotPasswordPage />, { route: "/forgot-password", path: "/forgot-password" });
    await user.type(screen.getByLabelText("Work email"), "asha@acme.in");
    await user.click(screen.getByRole("button", { name: "Send the link" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });
});

describe("ResetPasswordPage", () => {
  const open = (route = "/reset-password?token=abc") =>
    renderWithProviders(<ResetPasswordPage />, { route, path: "/reset-password" });

  it("sets the new password", async () => {
    const { calls } = mockApi({ [RESET]: undefined });
    const { user } = open();
    await user.type(screen.getByLabelText("New password"), "a-brand-new-long-password");
    await user.click(screen.getByRole("button", { name: "Save password" }));

    expect(await screen.findByRole("heading", { name: "Your new password is set" })).toBeInTheDocument();
    expect(sent(calls)).toEqual({ token: "abc", password: "a-brand-new-long-password" });
  });

  it("offers a new link when this one is incomplete", () => {
    mockApi({});
    open("/reset-password");
    expect(screen.getByRole("link", { name: "Get a new link" })).toHaveAttribute("href", "/forgot-password");
  });
});
