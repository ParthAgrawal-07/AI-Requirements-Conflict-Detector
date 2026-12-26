import { expect, test, type Page, type TestInfo } from "@playwright/test";

// The requirements map as people see it (US-14): every card can be read where it stands, no card
// covers another, the key hides and shows, and a click opens a requirement. The findings are made
// up here, because the demo project has none without a model key; the requirements are its own.
//
// Pictures of each view are attached to the report, so a change of the map can be looked at.

const PASSWORD = "demo-password-123";
type Kind = "conflict" | "duplicate" | "depends_on" | "ambiguous" | "incomplete" | "link";
type Node = { id: string; label: string | null; state: string; is_protected: boolean; open_issues: number; x: number | null; y: number | null };

// [from, to, kind, severity], by place in the list of requirements.
const LINES: [number, number, Kind, string | null][] = [
  [3, 31, "conflict", "high"], [31, 19, "conflict", "medium"], [1, 11, "conflict", "high"],
  [20, 22, "conflict", "medium"], [33, 34, "conflict", "low"], [23, 27, "conflict", "high"],
  [8, 15, "duplicate", null], [9, 13, "duplicate", null], [2, 28, "duplicate", null],
  [4, 0, "depends_on", null], [0, 7, "depends_on", null], [5, 7, "depends_on", null], [8, 0, "depends_on", null],
  [12, 24, "depends_on", null], [16, 17, "link", null],
  [6, 6, "ambiguous", "low"], [14, 14, "ambiguous", "low"], [22, 22, "incomplete", "medium"], [5, 5, "incomplete", "low"],
];

async function openMap(page: Page): Promise<string> {
  await page.goto("/login");
  await page.getByLabel("Work email").fill("owner@demo.local");
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).not.toHaveURL(/\/login/);
  await page.goto("/");
  await page.getByLabel("Workspace", { exact: true }).selectOption({ label: "Demo Workspace" });
  await expect(page).toHaveURL(/\/w\/[0-9a-f-]+$/);
  await page.getByLabel("Project", { exact: true }).selectOption({ label: "Demo Project" });
  await expect(page).toHaveURL(/\/p\/[0-9a-f-]+$/);
  const base = new URL(page.url()).pathname;

  await page.route("**/graph/positions", (route) => route.fulfill({ status: 204 })); // keep the demo as it is
  await page.route(/\/graph$/, async (route) => {
    const response = await route.fetch({ headers: { ...route.request().headers(), "if-none-match": "" } });
    const graph = await response.json() as { nodes: Node[]; edges: unknown[] };
    const nodes = graph.nodes.map((node, i) => ({
      ...node,
      x: null,
      y: null,
      state: i % 9 === 4 ? "Proposed" : i % 11 === 6 ? "Under_Review" : "Approved",
      is_protected: i === 1,
      open_issues: i === 31 ? 1 : 0,
    }));
    const edges = LINES.filter(([a, b]) => a < nodes.length && b < nodes.length).map(([a, b, kind, severity], i) => ({
      id: `00000000-0000-4000-8000-${String(i).padStart(12, "0")}`,
      source: nodes[a].id,
      target: nodes[b].id,
      kind,
      status: "flagged",
      severity,
      confidence: 0.9,
      found_by: "ai",
      link_kind: kind === "link" ? "related_to" : null,
    }));
    await route.fulfill({ json: { ...graph, nodes, edges } });
  });
  await page.goto(`${base}/map`);
  await expect(page.locator(".map-card p").first()).not.toBeEmpty();
  return base;
}

async function picture(page: Page, info: TestInfo, name: string) {
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(400); // Cytoscape draws on the next frames
  await info.attach(name, { body: await page.screenshot(), contentType: "image/png" });
}

test("the map can be read without opening anything", async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await openMap(page);
  await picture(page, info, "map-desktop");

  // At the size it opens in, the words are at least 10 px high and no card covers another.
  const seen = await page.locator(".map-card").evaluateAll((cards) => cards.map((card) => card.getBoundingClientRect().toJSON() as DOMRect));
  expect(seen.length).toBeGreaterThan(20);
  expect(seen[0].height).toBeGreaterThanOrEqual(90);
  const covered = seen.flatMap((a, i) => seen.slice(i + 1).filter((b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom));
  expect(covered).toEqual([]);

  const key = page.getByRole("group", { name: /What the lines mean/ });
  await expect(key.getByRole("button", { name: "Conflicts 6" })).toBeVisible();
  const unrelated = key.getByRole("button", { name: /Without a line/ });
  await unrelated.click();
  await expect(unrelated).toHaveAttribute("aria-pressed", "false");
  expect(await page.locator(".map-card").count()).toBeLessThan(seen.length);
  await page.getByRole("button", { name: "Show all" }).click();
  await picture(page, info, "map-all-related");
  await unrelated.click();
  await page.getByRole("button", { name: "Show all" }).click();
  await picture(page, info, "map-from-afar");
});

test("a card opens its requirement, and one requirement can be looked at alone", async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const base = await openMap(page);
  const card = page.locator(".map-card").first();
  const id = await card.locator("strong").innerText();
  const box = await card.boundingBox();
  if (!box) throw new Error("the first card is not on the screen");
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await picture(page, info, "map-pointing-at-a-card");
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByRole("heading", { name: id, exact: true })).toBeVisible();
  await page.keyboard.press("Escape");

  // Choosing it in the search box is in a11y.spec.ts; an ID can occur twice in a project.
  await page.goto(`${base}/map?around=${await card.getAttribute("data-id")}`);
  await expect(page.getByText(`Showing ${id} and 3 related to it.`)).toBeVisible();
  await picture(page, info, "map-one-requirement");
  await page.getByRole("button", { name: "Show the whole map" }).click();
  await page.getByText("More filters").click();
  await page.getByLabel("Put in boxes by").selectOption("type");
  await page.getByRole("button", { name: "Latest changes" }).click();
  await picture(page, info, "map-in-boxes");
  await page.getByText("How to read this map").click();
  await picture(page, info, "map-help");
});

test.describe("dark", () => {
  test.use({ colorScheme: "dark" });
  test("the map in the dark theme", async ({ page }, info) => {
    await page.setViewportSize({ width: 1440, height: 1000 });
    await openMap(page);
    await picture(page, info, "map-dark");
  });
});

test("the map on a phone", async ({ page }, info) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openMap(page);
  await picture(page, info, "map-phone");
  await page.locator(".graph-canvas").scrollIntoViewIfNeeded();
  await picture(page, info, "map-phone-scrolled");
  const sideways = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(sideways).toBeLessThanOrEqual(0);
});
