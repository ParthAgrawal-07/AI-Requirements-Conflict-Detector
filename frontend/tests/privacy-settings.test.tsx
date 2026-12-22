// AI and privacy settings (NFR-14, ADR-42).
import { afterEach, describe, expect, it, vi } from "vitest";
import { PrivacyTab } from "../src/features/members/PrivacyTab";
import { mockApi, renderWithProviders, screen, waitFor } from "./test-utils";

afterEach(() => vi.unstubAllGlobals());

const project = {
  id: "p1",
  ai_external_enabled: true,
  ai_providers: null,
  ai_redaction_enabled: true,
  ai_redacted_terms: ["Falcon"],
  document_retention_days: null,
};

function setup() {
  const api = mockApi({ "GET /api/v1/projects/p1": project, "PATCH /api/v1/projects/p1": project });
  const sent = (): unknown => JSON.parse(String(api.calls.find((call) => call.method === "PATCH")?.body ?? "null"));
  return { ...renderWithProviders(<PrivacyTab projectId="p1" />), sent };
}

describe("PrivacyTab", () => {
  it("shows the stored policy and saves every field", async () => {
    const { user, sent } = setup();
    await user.click(await screen.findByLabelText(/Groq/));
    const terms = screen.getByLabelText(/Also hide these words/);
    expect(terms).toHaveValue("Falcon");
    await user.type(terms, "{enter} ACME {enter}");
    await user.type(screen.getByLabelText(/Delete uploaded files/), "90");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(sent()).toEqual({
        ai_external_enabled: true,
        ai_providers: ["gemini"],
        ai_redaction_enabled: true,
        ai_redacted_terms: ["Falcon", "ACME"],
        document_retention_days: 90,
      }),
    );
  });

  it("explains local only and hides what no longer matters", async () => {
    const { user, sent } = setup();
    await user.click(await screen.findByLabelText(/external AI provider/));
    expect(screen.getByText(/nothing is sent out/)).toBeInTheDocument();
    expect(screen.queryByLabelText(/Groq/)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sent()).toMatchObject({ ai_external_enabled: false }));
  });

  it("does not save external AI without a provider", async () => {
    const { user } = setup();
    await user.click(await screen.findByLabelText(/Gemini$/));
    await user.click(screen.getByLabelText(/Groq/));
    expect(screen.getByRole("alert")).toHaveTextContent("Choose a provider");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });
});
