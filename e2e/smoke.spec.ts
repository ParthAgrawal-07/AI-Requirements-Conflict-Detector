import { createHash } from "node:crypto";
import { expect, test } from "@playwright/test";

// Smoke (Sprint 0): the app is served, the API answers, and a signed-out visitor can try the product.
// Sprint 6 (Affan, with Madhav): production smoke — run against staging and production after each
// deploy with `npm run test:smoke`. Read-only: it signs in but changes nothing.
//   E2E_PRODUCTION=1   also check what production must hide (API docs, the schema)
//   E2E_SMOKE_EMAIL / E2E_SMOKE_PASSWORD   a real account to sign in with (default: the demo owner)

const API = process.env.E2E_API_URL ?? "http://localhost:8000";
const EMAIL = process.env.E2E_SMOKE_EMAIL ?? "owner@demo.local";
const PASSWORD = process.env.E2E_SMOKE_PASSWORD ?? "demo-password-123";

test("the API is healthy", async ({ request }) => {
  const response = await request.get(`${API}/health`);
  expect(response.ok()).toBeTruthy();
});

test("the API is ready: database and Redis answer", async ({ request }) => {
  const response = await request.get(`${API}/health/ready`);
  expect(response.status()).toBe(200);
  expect(await response.json()).toEqual({ status: "ready", checks: { database: "ok", redis: "ok" } });
});

test("a visitor can review a sample finding before signing in", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Try interactive demo" }).click();
  await expect(page.getByRole("heading", { name: "Session timeout conflict" })).toBeVisible();
  await page.getByRole("button", { name: "See suggested fix" }).click();
  await expect(page.getByText("Suggested change for your team to review")).toBeVisible();
  await page.getByRole("banner").getByRole("link", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
});

test("a deep link survives a reload: the server falls back to the app", async ({ page }) => {
  const response = await page.goto("/w/00000000-0000-4000-8000-000000000000/p/00000000-0000-4000-8000-000000000000/map");
  expect(response?.status()).toBe(200);
  await expect(page).toHaveURL(/\/login$/);
});

test("the component kit renders", async ({ page }) => {
  await page.goto("/kit");
  await expect(page.getByRole("heading", { name: "Component kit" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "Join codes" })).toBeVisible();
});

test("the API refuses without a token, in the standard error shape, and leaks nothing", async ({ request }) => {
  const response = await request.get(`${API}/api/v1/workspaces`);
  expect(response.status()).toBe(401);
  expect(response.headers()["x-content-type-options"]).toBe("nosniff");
  expect(response.headers()["x-request-id"]).toMatch(/^[0-9a-f]{32}$/);
  const body = await response.json();
  expect(Object.keys(body)).toEqual(["error"]);
  expect(typeof body.error.code).toBe("string");
  expect(JSON.stringify(body)).not.toMatch(/Traceback|File "|sqlalchemy|psycopg/i);
});

test("a wrong password is refused without saying which part was wrong", async ({ request }) => {
  const known = await request.post(`${API}/api/v1/auth/login`, { form: { username: EMAIL, password: "not-the-password" } });
  const unknown = await request.post(`${API}/api/v1/auth/login`, {
    form: { username: `nobody-${Date.now()}@example.com`, password: "not-the-password" },
  });
  expect(known.status()).toBe(401);
  expect(unknown.status()).toBe(401);
  expect((await known.json()).error.message).toBe((await unknown.json()).error.message);
});

test("production hides the API docs and schema", async ({ request }) => {
  test.skip(!process.env.E2E_PRODUCTION, "only production hides them (set E2E_PRODUCTION=1)");
  for (const path of ["/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"]) {
    expect((await request.get(`${API}${path}`)).status(), path).toBe(404);
  }
});

test("production has nothing for scanners, and still answers the rest", async ({ request }) => {
  test.skip(!process.env.E2E_PRODUCTION, "Caddy answers these");
  for (const path of ["/.env", "/.git/config", "/wp-login.php", "/index.php"]) {
    expect((await request.get(`${API}${path}`)).status(), path).toBe(404);
  }
  expect((await request.get(`${API}/w/any/p/page`)).status()).toBe(200);
});

test("a member signs in and reaches their workspace", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Work email").fill(EMAIL);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).not.toHaveURL(/\/login/);
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Sign out/ })).toBeVisible();
});

test("production protects its pages, and lets their own inline script run", async ({ request }) => {
  test.skip(!process.env.E2E_PRODUCTION, "only production serves the pages through Caddy");
  const response = await request.get(`${API}/login`);
  const headers = response.headers();
  expect(headers["x-frame-options"]).toBe("DENY");
  expect(headers["cache-control"]).toBe("no-cache");
  // After a change to the script in frontend/index.html: put the hash expected here into the Caddyfile.
  // Otherwise the browser refuses the script, and a dark page flashes white.
  const inline = [...(await response.text()).matchAll(/<script>([\s\S]*?)<\/script>/g)].map(
    ([, code]) => `'sha256-${createHash("sha256").update(code).digest("base64")}'`,
  );
  const allowed = /script-src ([^;]*);/.exec(headers["content-security-policy"])?.[1].split(" ");
  expect(allowed).toEqual(["'self'", ...inline]);
});

test("production answers 404 for a built file of an earlier release, and nobody keeps that", async ({ request }) => {
  test.skip(!process.env.E2E_PRODUCTION, "only production serves the pages through Caddy");
  const response = await request.get(`${API}/assets/gone-abc123.js`);
  expect(response.status()).toBe(404);
  expect(response.headers()["cache-control"]).toBe("no-store");
});
