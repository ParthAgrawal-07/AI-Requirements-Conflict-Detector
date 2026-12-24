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
    const terms = await screen.findByLabelText(/Also hide these words/);
    expect(terms).toHaveValue("Falcon");
    await user.type(terms, "{enter} ACME {enter}");
    await user.type(screen.getByLabelText(/Delete uploaded files/), "90");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(sent()).toEqual({
        ai_external_enabled: true,
        ai_providers: null,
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
    expect(screen.queryByLabelText(/Hide confidential details/)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sent()).toMatchObject({ ai_external_enabled: false }));
  });

  it("shows external AI as off for a project that had ruled Groq out", async () => {
    mockApi({ "GET /api/v1/projects/p1": { ...project, ai_providers: ["gemini"] } });
    renderWithProviders(<PrivacyTab projectId="p1" />);
    expect(await screen.findByLabelText(/external AI provider/)).not.toBeChecked();
  });
});
