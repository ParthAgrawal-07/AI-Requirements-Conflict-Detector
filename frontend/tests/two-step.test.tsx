// Two-step sign-in: the second step at sign-in and the settings in the account (US-19, ADR-55).
import { afterEach, describe, expect, it, vi } from "vitest";
import { LoginPage } from "../src/features/auth/LoginPage";
import { TwoStepCard } from "../src/features/auth/TwoStepCard";
import { mockApi, renderWithProviders, screen, waitFor } from "./test-utils";

const refusal = (status: number, code: string, message: string) => [status, { error: { code, message } }];
const LOGIN = "POST /api/v1/auth/login";
const forms = (calls: { path: string; body?: unknown }[]) =>
  calls.filter((c) => c.path.endsWith("/auth/login")).map((c) => Object.fromEntries(new URLSearchParams(String(c.body))));

afterEach(() => vi.unstubAllGlobals());

async function password(user: { type: (e: Element, t: string) => Promise<void>; click: (e: Element) => Promise<void> }) {
  await user.type(screen.getByLabelText("Work email"), "riya@acme.in");
  await user.type(screen.getByLabelText("Password"), "correct-horse-battery");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
}

describe("the second step at sign-in", () => {
  it("asks for the code after the password, and sends both", async () => {
    const { calls } = mockApi({ [LOGIN]: refusal(401, "two_step_required", "Enter the code from your authenticator app") });
    const { user } = renderWithProviders(<LoginPage />, { route: "/login" });
    await password(user);
    const code = await screen.findByLabelText("Code from the app");
    expect(code).toHaveFocus();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await user.type(code, "123456");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(forms(calls)).toHaveLength(2));
    expect(forms(calls)[0]).toEqual({ username: "riya@acme.in", password: "correct-horse-battery" });
    expect(forms(calls)[1]).toEqual({ username: "riya@acme.in", password: "correct-horse-battery", code: "123456" });
  });

  it("takes a recovery code instead, says when it is wrong, and can go back", async () => {
    const api = mockApi({ [LOGIN]: refusal(401, "two_step_required", "Enter the code from your authenticator app") });
    const { user } = renderWithProviders(<LoginPage />, { route: "/login" });
    await password(user);
    await user.click(await screen.findByRole("button", { name: "Use a recovery code" }));
    vi.unstubAllGlobals();
    mockApi({ [LOGIN]: refusal(403, "two_step_invalid", "That code is wrong or was already used.") });
    await user.type(screen.getByLabelText("Recovery code"), "AAAA-BBBB-CCCC-DDDD");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("That code is wrong");
    expect(screen.getByLabelText("Recovery code")).toHaveValue("");
    await user.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.getByLabelText("Password")).toHaveValue("");
    expect(api.calls.length).toBeGreaterThan(0);
  });
});

const STATUS = "GET /api/v1/auth/two-step";
const on = (left: number) => ({ enabled_at: "2026-12-24T08:00:00Z", recovery_codes_left: left });
const CODES = Array.from({ length: 10 }, (_, n) => `AAAA-BBBB-CCCC-DDD${n}`);

describe("two-step sign-in in the account", () => {
  it("sets it up: password, key, first code, recovery codes", async () => {
    const { calls } = mockApi({
      [STATUS]: { enabled_at: null, recovery_codes_left: 0 },
      "POST /api/v1/auth/two-step/setup": { secret: "ABCDEFGH", uri: "otpauth://totp/x?secret=ABCDEFGH" },
      "POST /api/v1/auth/two-step/confirm": { recovery_codes: CODES },
    });
    const { user } = renderWithProviders(<TwoStepCard />);
    const start = await screen.findByRole("button", { name: "Set up two-step sign-in" });
    await waitFor(() => expect(start).toBeEnabled());
    await user.click(start);
    await user.type(screen.getByLabelText("Password"), "correct-horse-battery");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByText("ABCD EFGH")).toBeInTheDocument();
    expect(await screen.findByRole("img", { name: "QR code for your authenticator app" })).toBeInTheDocument();
    await user.type(screen.getByLabelText("Code from the app"), "123456");
    await user.click(screen.getByRole("button", { name: "Turn on" }));
    expect(await screen.findAllByRole("listitem")).toHaveLength(10);
    expect(decodeURIComponent(screen.getByRole("link", { name: "Download" }).getAttribute("href") ?? "")).toContain(CODES[9]);
    expect(calls.filter((c) => c.method === "POST").map((c) => JSON.parse(String(c.body)))).toEqual([
      { password: "correct-horse-battery" }, { code: "123456" },
    ]);
    await user.click(screen.getByRole("button", { name: "I have saved them" }));
    expect(screen.queryByText(CODES[0])).not.toBeInTheDocument();
  });

  it("warns when few recovery codes are left, and shows new ones", async () => {
    mockApi({ [STATUS]: on(1), "POST /api/v1/auth/two-step/recovery-codes": { recovery_codes: CODES } });
    const { user } = renderWithProviders(<TwoStepCard />);
    expect(await screen.findByText(/1 recovery code left\. Get new ones/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "New recovery codes" }));
    await user.type(screen.getByLabelText("Password"), "correct-horse-battery");
    await user.type(screen.getByLabelText("Code from the app"), "123456");
    await user.click(screen.getByRole("button", { name: "Get new codes" }));
    expect(await screen.findByText(CODES[0])).toBeInTheDocument();
  });

  it("does not switch off with a wrong password, and says so", async () => {
    mockApi({ [STATUS]: on(10), "POST /api/v1/auth/two-step/off": refusal(403, "wrong_password", "That password is not right") });
    const { user } = renderWithProviders(<TwoStepCard />);
    await user.click(await screen.findByRole("button", { name: "Turn off" }));
    await user.type(screen.getByLabelText("Password"), "nope");
    await user.type(screen.getByLabelText("Code from the app"), "123456");
    await user.click(screen.getByRole("button", { name: "Turn off" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("That password is not right");
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(await screen.findByText(/On since/)).toBeInTheDocument();
  });
});
