import { afterEach, describe, expect, it, vi } from "vitest";
import { WorkspaceHomePage } from "../src/features/projects/WorkspaceHomePage";
import { mockApi, renderWithProviders, screen, waitFor } from "./test-utils";

const PROJECTS = "/api/v1/workspaces/w1/projects";
const ROUTE = { route: "/w/w1", path: "/w/:workspaceId" };
const mocks = (permissions: string[]) => ({
  "GET /api/v1/workspaces": [],
  [`GET ${PROJECTS}`]: { items: [], total: 0, limit: 100, offset: 0 },
  "GET /api/v1/me/permissions": { workspace_id: "w1", project_id: null, role: { id: "r", name: "Owner", is_default: true }, permissions, protected_only: [], flags: {} },
  [`POST ${PROJECTS}`]: [201, { id: "p9", name: "QuickCart (sample)" }],
  "PUT /api/v1/projects/p9/context": {},
  "POST /api/v1/projects/p9/documents": [202, {}],
});

/** The mocked API plus the sample file, which the page asks its own site for. */
function serve(routes: Record<string, unknown>) {
  const api = mockApi(routes);
  const viaApi = api.fetchMock.getMockImplementation()!;
  api.fetchMock.mockImplementation((input, init) =>
    String(input).startsWith("/samples/") ? Promise.resolve(new Response("docx")) : viaApi(input, init));
  return api;
}

afterEach(() => vi.unstubAllGlobals());

describe("the sample project", () => {
  it("is made, described and filled with the sample specification", async () => {
    const { calls } = serve(mocks(["project.manage"]));
    const { user } = renderWithProviders(<WorkspaceHomePage />, ROUTE);
    await user.click(await screen.findByRole("button", { name: "Try a sample project" }));

    await waitFor(() => expect(calls.some((call) => call.path.endsWith("/documents"))).toBe(true));
    const sent = calls.filter((call) => call.method !== "GET").map((call) => `${call.method} ${call.path}`);
    expect(sent).toEqual([`POST ${PROJECTS}`, "PUT /api/v1/projects/p9/context", "POST /api/v1/projects/p9/documents"]);
  });

  it("says so when it cannot be made", async () => {
    const routes: Record<string, unknown> = mocks(["project.manage"]);
    delete routes[`POST ${PROJECTS}`];
    serve(routes);
    const { user } = renderWithProviders(<WorkspaceHomePage />, ROUTE);
    await user.click(await screen.findByRole("button", { name: "Try a sample project" }));
    expect(await screen.findByText("no mock")).toBeInTheDocument();
  });

  it("is not offered to somebody who may not make projects", async () => {
    const { calls } = serve(mocks([]));
    renderWithProviders(<WorkspaceHomePage />, ROUTE);
    await screen.findByText("No projects yet");
    await waitFor(() => expect(calls.some((call) => call.path.includes("/me/permissions"))).toBe(true));
    expect(screen.queryByRole("button", { name: "Try a sample project" })).not.toBeInTheDocument();
  });
});
