// The person's own Groq key: the account card and the notice on screens that start AI work (ADR-57).
import { afterEach, describe, expect, it, vi } from "vitest";
import { AiKeyNotice } from "../src/features/auth/AiKeyNotice";
import { GroqKeyCard } from "../src/features/auth/GroqKeyCard";
import type { GroqKey } from "../src/features/auth/groqKey";
import { mockApi, renderWithProviders, screen, waitFor } from "./test-utils";

const PATH = "/api/v1/me/groq-key";
const TYPED = "a-pasted-key-that-is-long-enough";
const MISSING: GroqKey = {
  state: "missing",
  message: "AI features need your own Groq key.",
  added_at: null,
  last_used_at: null,
  limited_until: null,
};
const READY: GroqKey = { ...MISSING, state: "ready", message: "Your Groq key works.", added_at: "2026-12-20T09:00:00Z" };
const REJECTED: GroqKey = {
  ...READY,
  state: "rejected",
  message: "Groq does not accept your key.",
};
const refusal = (status: number, code: string, message: string, details: unknown[] = []) => [
  status,
  { error: { code, message, details } },
];

afterEach(() => vi.unstubAllGlobals());

describe("GroqKeyCard", () => {
  it("says what is off without a key, and saves one without keeping it on the page", async () => {
    const { calls } = mockApi({ [`GET ${PATH}`]: MISSING, [`PUT ${PATH}`]: READY });
    const { user, queryClient, container } = renderWithProviders(<GroqKeyCard />);
    await user.click(await screen.findByRole("button", { name: "Add your Groq key" }));
    const input = screen.getByLabelText("Groq key");
    expect(input).toHaveAttribute("type", "password");
    expect(input).toHaveAttribute("autocomplete", "off");
    await user.type(input, ` ${TYPED} `);
    await user.click(screen.getByRole("button", { name: "Save key" }));
    expect(await screen.findByText("Your Groq key works.")).toBeInTheDocument();
    expect(screen.getByText(/Not used yet/)).toBeInTheDocument();
    expect(JSON.parse(String(calls.find((c) => c.method === "PUT")?.body))).toEqual({ key: TYPED });
    expect(container.innerHTML).not.toContain(TYPED);
    await waitFor(() =>
      expect(JSON.stringify(queryClient.getMutationCache().getAll().map((m) => m.state))).not.toContain(TYPED),
    );
  });

  it("keeps the form open and says why when Groq refuses the key", async () => {
    mockApi({ [`GET ${PATH}`]: MISSING, [`PUT ${PATH}`]: refusal(409, "ai_key_rejected", REJECTED.message) });
    const { user } = renderWithProviders(<GroqKeyCard />);
    await user.click(await screen.findByRole("button", { name: "Add your Groq key" }));
    await user.type(screen.getByLabelText("Groq key"), TYPED);
    await user.click(screen.getByRole("button", { name: "Save key" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(REJECTED.message);
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByText(/AI features are off for you/)).toBeInTheDocument();
  });

  it("shows the server's reason for a value that is no key, or that nothing answered", async () => {
    mockApi({
      [`GET ${PATH}`]: READY,
      [`PUT ${PATH}`]: refusal(422, "validation_error", "Request validation failed", [
        { field: "key", message: "Value error, A Groq key has no spaces" },
      ]),
    });
    const { user, unmount } = renderWithProviders(<GroqKeyCard />);
    await user.click(await screen.findByRole("button", { name: "Replace" }));
    expect(screen.getByText(/used until the new one is saved/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Groq key"), `${TYPED} x`);
    await user.click(screen.getByRole("button", { name: "Save key" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/^A Groq key has no spaces$/);
    unmount();

    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(new Response(JSON.stringify(READY))).mockResolvedValue(null));
    const again = renderWithProviders(<GroqKeyCard />);
    await again.user.click(await screen.findByRole("button", { name: "Test key" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("That did not work. Try again.");
  });

  it("tests the key and shows what Groq said about it", async () => {
    const until = "2026-12-24T14:05:00Z";
    mockApi({
      [`GET ${PATH}`]: { ...READY, last_used_at: "2026-12-24T09:00:00Z" },
      [`POST ${PATH}/test`]: { ...READY, state: "limited", message: "Your Groq account has reached its rate limit.", limited_until: until },
    });
    const { user } = renderWithProviders(<GroqKeyCard />);
    expect(await screen.findByText(/Last used/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Test key" }));
    const time = new Date(until).toLocaleTimeString([], { timeStyle: "short" });
    expect(await screen.findByText(/reached its rate limit/)).toHaveTextContent(`Groq takes calls again at ${time}.`);
  });

  it("removes the key after asking", async () => {
    let now: unknown = READY;
    const { fetchMock } = mockApi({});
    fetchMock.mockImplementation(async (_input, init) => {
      if (init?.method === "DELETE") {
        now = MISSING;
        return new Response(null, { status: 204 });
      }
      if (init?.method === "POST") return new Response(JSON.stringify(now));
      return new Response(JSON.stringify(now));
    });
    const { user } = renderWithProviders(<GroqKeyCard />);
    await user.click(await screen.findByRole("button", { name: "Test key" }));
    expect(await screen.findByText("Your Groq key works")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Remove" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await user.click(screen.getByRole("button", { name: "Remove" }));
    await user.click(screen.getByRole("button", { name: "Remove key" }));
    expect(await screen.findByRole("button", { name: "Add your Groq key" })).toBeInTheDocument();
  });

  it("does not offer to test a key that cannot be read any more", async () => {
    mockApi({ [`GET ${PATH}`]: { ...READY, state: "unreadable", message: "Your saved Groq key can no longer be read." } });
    renderWithProviders(<GroqKeyCard />);
    expect(await screen.findByText("Your saved Groq key can no longer be read.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Test key" })).not.toBeInTheDocument();
  });

  it("takes the reader who followed a notice to the card, and says when it cannot load", async () => {
    mockApi({ [`GET ${PATH}`]: MISSING });
    const { unmount } = renderWithProviders(<GroqKeyCard />, { route: "/account#groq-key" });
    await waitFor(() => expect(screen.getByRole("heading", { name: "Groq key for AI features" })).toHaveFocus());
    unmount();
    mockApi({});
    renderWithProviders(<GroqKeyCard />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load");
  });
});

describe("AiKeyNotice", () => {
  it("says why AI is off and links to the card", async () => {
    mockApi({ [`GET ${PATH}`]: MISSING });
    renderWithProviders(<AiKeyNotice>You can still upload.</AiKeyNotice>);
    expect(await screen.findByRole("status")).toHaveTextContent(`${MISSING.message} You can still upload.`);
    expect(screen.getByRole("link", { name: "Add your Groq key" })).toHaveAttribute("href", "/account#groq-key");
  });

  it("has another word for a key that stopped working, and no link for a pause", async () => {
    mockApi({ [`GET ${PATH}`]: REJECTED });
    const { unmount } = renderWithProviders(<AiKeyNotice />);
    expect(await screen.findByRole("link", { name: "Check your Groq key" })).toBeInTheDocument();
    unmount();
    mockApi({ [`GET ${PATH}`]: { ...READY, state: "limited", message: "Rate limit.", limited_until: "2026-12-24T14:05:00Z" } });
    renderWithProviders(<AiKeyNotice />);
    expect(await screen.findByText(/Groq takes calls again at/)).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("is silent while the key works, and when that is not known", async () => {
    const { calls } = mockApi({ [`GET ${PATH}`]: READY });
    const { container, unmount } = renderWithProviders(<AiKeyNotice />);
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(container.querySelector(".banner")).toBeNull();
    unmount();
    const failing = mockApi({});
    const second = renderWithProviders(<AiKeyNotice />);
    await waitFor(() => expect(failing.calls).toHaveLength(1));
    expect(second.container.querySelector(".banner")).toBeNull();
  });
});
