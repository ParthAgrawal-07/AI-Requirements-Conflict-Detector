import { expect, test } from "@playwright/test";

// The first minutes of a new team (Parth — US-24, US-58): one click makes a project whose planted
// conflicts are found by the rules, without a file and without an AI key.

test("the sample project shows its findings without an AI key", async ({ page }) => {
  test.setTimeout(240_000);
  await page.goto("/login");
  await page.getByLabel("Work email").fill("owner@demo.local");
  await page.getByLabel("Password").fill("demo-password-123");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/w\/[0-9a-f-]+/);

  const workspace = /\/w\/([0-9a-f-]+)/.exec(page.url())![1];
  await page.goto(`/w/${workspace}/projects/new`);
  await page.getByRole("button", { name: "Try a sample project" }).click();
  await page.waitForURL(/\/w\/[0-9a-f-]+\/p\/[0-9a-f-]+$/);
  const project = page.url();

  // The worker reads the file, compares the requirements and runs the rules.
  await expect(async () => {
    await page.goto(`${project}/findings`);
    await expect(page.getByText("QC-013").first()).toBeVisible({ timeout: 5_000 });
    await expect(page.getByText("QC-019").first()).toBeVisible({ timeout: 5_000 });
  }).toPass({ timeout: 200_000 });
});
