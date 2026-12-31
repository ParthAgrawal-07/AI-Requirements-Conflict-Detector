import { afterEach, describe, expect, it, vi } from "vitest";
import { CreateAccountPage } from "../src/features/auth/CreateAccountPage";
import { LegalLinks } from "../src/features/legal/LegalLinks";
import { PrivacyPage, TermsPage } from "../src/features/legal/LegalPages";
import { site } from "../src/features/legal/site";
import { mockApi, renderWithProviders, screen } from "./test-utils";

const OPTIONS = "GET /api/v1/auth/signup-options";
const approve = () => Object.assign(site, { operator: "Acme Team", contactEmail: "help@acme.example", approvedOn: "15 January 2027" });

afterEach(() => {
  Object.assign(site, { operator: "", contactEmail: "", approvedOn: "" });
  vi.unstubAllGlobals();
});

describe("before the texts are approved", () => {
  it("nothing links to them, and they say they are drafts", async () => {
    mockApi({ [OPTIONS]: { open_signup: true } });
    renderWithProviders(<><LegalLinks /><CreateAccountPage /><PrivacyPage /><TermsPage /></>);
    await screen.findByRole("button", { name: "Create account and workspace" });
    expect(screen.queryByRole("link", { name: "Privacy" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "terms" })).not.toBeInTheDocument();
    expect(screen.getAllByText(/It is not in force/)).toHaveLength(2);
  });
});

describe("once they are approved", () => {
  it("the public pages link to them and to a contact address", async () => {
    approve();
    mockApi({ [OPTIONS]: { open_signup: true } });
    renderWithProviders(<><LegalLinks /><CreateAccountPage /></>);
    expect(await screen.findByRole("link", { name: "terms" })).toHaveAttribute("href", "/terms");
    expect(screen.getByRole("link", { name: "Privacy" })).toHaveAttribute("href", "/privacy");
    expect(screen.getByRole("link", { name: "Contact" })).toHaveAttribute("href", "mailto:help@acme.example");
  });

  it("they name who runs the service and drop the draft note", () => {
    approve();
    renderWithProviders(<><PrivacyPage /><TermsPage /></>);
    expect(screen.getAllByText(/Acme Team/).length).toBeGreaterThan(1);
    expect(screen.queryByText(/It is not in force/)).not.toBeInTheDocument();
  });
});
