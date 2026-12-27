import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { RouterProvider, createMemoryRouter } from "react-router-dom";
import { ApiError } from "../src/api/client";
import { CrashBoundary } from "../src/app/CrashPage";
import { framesOf, reportCrash, routePattern, startCrashReports } from "../src/app/crashReports";
import { withLoadingFallback } from "../src/app/loadingFallback";
import { routes } from "../src/app/routes";
import { mockApi, render, screen, waitFor } from "./test-utils";

const SECRET = "The vault code is 4711";
const CHROME = `TypeError: ${SECRET}
    at draw (https://app.example/assets/index-Ab_1.js:1:234)
    at async Object.load (https://app.example/assets/map-9.js:2:5)
    at https://app.example/assets/index-Ab_1.js:3:4
    at other (chrome-extension://abc/content.js:1:1)`;
const FIREFOX = `draw@https://app.example/assets/index-Ab_1.js:1:234
@https://app.example/assets/index-Ab_1.js:3:4`;

function crash(stack: string, type = "TypeError"): Error {
  const error = new Error(SECRET);
  error.name = type;
  error.stack = stack;
  return error;
}

let stop = () => {};
let api: ReturnType<typeof mockApi>;
const reports = () => api.calls.map((call) => JSON.parse(String(call.body)) as Record<string, unknown>);

beforeEach(() => {
  api = mockApi({ "POST /api/v1/client-errors": [204, null] });
  stop = startCrashReports(() => "/w/:workspaceId");
  vi.spyOn(console, "error").mockImplementation(() => undefined);
});
afterEach(() => {
  stop();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("crash reports (ADR-68)", () => {
  it("reads the stacks of Chrome and Firefox, our own files only", () => {
    const top = { file: "/assets/index-Ab_1.js", function: "draw", line: 1, column: 234 };
    const last = { file: "/assets/index-Ab_1.js", function: "", line: 3, column: 4 };
    expect(framesOf(CHROME)).toEqual([top, { file: "/assets/map-9.js", function: "Object.load", line: 2, column: 5 }, last]);
    expect(framesOf(FIREFOX)).toEqual([top, last]);
    expect(framesOf(undefined)).toEqual([]);
  });

  it("names the route, not the address", () => {
    expect(routePattern(routes, "/w/11/p/22/requirements")).toBe("/w/:workspaceId/p/:projectId/requirements");
    expect(routePattern(routes, "/join/SECRET-CODE")).toBe("/join/:code");
    expect(routePattern(routes, "/")).toBe("/");
  });

  it("tells the server where it happened and nothing that was said", async () => {
    window.dispatchEvent(new ErrorEvent("error", { error: crash(CHROME), message: SECRET }));
    await waitFor(() => expect(api.calls).toHaveLength(1));
    expect(JSON.stringify(api.calls)).not.toContain("vault");
    expect(reports()[0]).toMatchObject({ type: "TypeError", kind: "error", page: "/w/:workspaceId" });
    expect(reports()[0].frames).toHaveLength(3);
  });

  it("says a thing once, and stops after ten", async () => {
    for (let i = 0; i < 3; i += 1) reportCrash(crash(CHROME), "error");
    for (let i = 0; i < 20; i += 1) reportCrash(crash(CHROME, `Problem${i}`), "error");
    await waitFor(() => expect(api.calls).toHaveLength(10));
  });

  it("leaves out what is expected and what is not ours", async () => {
    reportCrash(new ApiError(409, "taken", SECRET), "promise");
    reportCrash(new DOMException("stopped", "AbortError"), "promise");
    reportCrash(new TypeError("Failed to fetch dynamically imported module: https://x/a.js"), "page");
    reportCrash(crash("at x (chrome-extension://abc/content.js:1:1)"), "error");
    reportCrash("just words", "promise");
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(api.calls).toHaveLength(0);
  });

  it("does not mind a server that does not know the route yet", async () => {
    api = mockApi({});
    reportCrash(crash(CHROME), "error");
    await waitFor(() => expect(api.calls).toHaveLength(1));
  });
});

describe("a page that crashed", () => {
  function Broken({ error }: { error: Error }): never {
    throw error;
  }
  const at = (error: Error) =>
    createMemoryRouter(withLoadingFallback([{ path: "/", element: <Broken error={error} /> }]));

  it("says so and offers a way on", async () => {
    render(<RouterProvider router={at(crash(CHROME))} />);
    expect(await screen.findByText("Something went wrong on this page")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reload the page" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to the start" })).toHaveAttribute("href", "/");
    expect(screen.queryByText(/vault/)).not.toBeInTheDocument();
    await waitFor(() => expect(reports()[0]).toMatchObject({ type: "TypeError" }));
  });

  it("explains a page that is gone after a release", async () => {
    render(<RouterProvider router={at(new TypeError("Failed to fetch dynamically imported module: x"))} />);
    expect(await screen.findByText("This page did not load")).toBeInTheDocument();
    expect(api.calls).toHaveLength(0);
  });

  it("is caught outside the router too", async () => {
    render(<CrashBoundary><Broken error={crash(CHROME)} /></CrashBoundary>);
    expect(screen.getByRole("alert")).toHaveTextContent("Something went wrong");
    await waitFor(() => expect(api.calls).toHaveLength(1));
  });
});
