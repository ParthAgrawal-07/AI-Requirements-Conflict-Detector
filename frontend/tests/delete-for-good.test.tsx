// Deleting a project, a workspace or your own account for good (NFR-14, ADR-76).
import { Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DeleteAccountCard, DeleteProject, DeleteWorkspace } from "../src/features/setup/DeleteForGood";
import { mockApi, renderWithProviders, screen, waitFor } from "./test-utils";

const { logout, refreshUser } = vi.hoisted(() => ({ logout: vi.fn(), refreshUser: vi.fn(async () => undefined) }));
vi.mock("../src/app/auth", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../src/app/auth")>()),
  useAuth: () => ({ logout, refreshUser }),
}));

beforeEach(() => localStorage.setItem("rcd.lastProject", JSON.stringify({ workspaceId: "w1", projectId: "p1" })));
afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

const body = (calls: { method: string; body: unknown }[]): unknown =>
  JSON.parse(String(calls.find((call) => call.method === "POST")?.body ?? "null"));

describe("deleting for good", () => {
  it("deletes a project once its name is typed, and goes back to the workspace", async () => {
    const { calls } = mockApi({
      "GET /api/v1/projects/p1": { id: "p1", name: "Mobile Banking" },
      "POST /api/v1/projects/p1/delete": [204, null],
    });
    const { user } = renderWithProviders(
      <Routes>
        <Route path="/settings" element={<DeleteProject workspaceId="w1" projectId="p1" />} />
        <Route path="/w/w1" element={<p>The workspace</p>} />
      </Routes>,
      { route: "/settings" },
    );
    await user.click(await screen.findByRole("button", { name: "Delete this project" }));
    expect(screen.getByText("This cannot be undone.")).toBeInTheDocument();
    const go = screen.getByRole("button", { name: "Delete for good" });
    await user.type(screen.getByLabelText(/Type “Mobile Banking”/), "Mobile");
    expect(go).toBeDisabled();
    await user.type(screen.getByLabelText(/Type “Mobile Banking”/), " Banking");
    await user.click(go);
    expect(await screen.findByText("The workspace")).toBeInTheDocument();
    expect(body(calls)).toEqual({ name: "Mobile Banking" });
    expect(localStorage.getItem("rcd.lastProject")).toBeNull();
  });

  it("deletes a workspace and reads the memberships again", async () => {
    mockApi({
      "GET /api/v1/workspaces": [{ id: "w1", name: "Acme Bank" }],
      "POST /api/v1/workspaces/w1/delete": [204, null],
    });
    const { user } = renderWithProviders(
      <Routes>
        <Route path="/w/w1" element={<DeleteWorkspace workspaceId="w1" />} />
        <Route path="/account" element={<p>Your account</p>} />
      </Routes>,
      { route: "/w/w1" },
    );
    await user.click(await screen.findByRole("button", { name: "Delete this workspace" }));
    await user.type(screen.getByLabelText(/Type “Acme Bank”/), "Acme Bank");
    await user.click(screen.getByRole("button", { name: "Delete for good" }));
    expect(await screen.findByText("Your account")).toBeInTheDocument();
    expect(refreshUser).toHaveBeenCalledOnce();
  });

  it("deletes the account with the password, and signs out", async () => {
    const { calls } = mockApi({ "POST /api/v1/me/delete-account": [204, null] });
    const { user } = renderWithProviders(<DeleteAccountCard />);
    await user.click(screen.getByRole("button", { name: "Delete my account" }));
    await user.type(screen.getByLabelText("Your password"), "secret-1");
    await user.click(screen.getByRole("button", { name: "Delete for good" }));
    await waitFor(() => expect(logout).toHaveBeenCalledOnce());
    expect(body(calls)).toEqual({ password: "secret-1" });
  });

  it("says why it could not, and Cancel puts everything back", async () => {
    mockApi({
      "POST /api/v1/me/delete-account": [409, { error: { code: "last_owner", message: "You are the only Owner of Acme Bank." } }],
    });
    const { user } = renderWithProviders(<DeleteAccountCard />);
    await user.click(screen.getByRole("button", { name: "Delete my account" }));
    await user.type(screen.getByLabelText("Your password"), "secret-1");
    await user.click(screen.getByRole("button", { name: "Delete for good" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("You are the only Owner of Acme Bank.");
    expect(logout).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByLabelText("Your password")).not.toBeInTheDocument();
  });
});
