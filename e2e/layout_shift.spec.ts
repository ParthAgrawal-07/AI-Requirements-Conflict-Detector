import { expect, test } from "@playwright/test";

// Nothing moves while a page loads (Parth): the font arrives late here, as on a slow connection.
// 0.1 is the limit below which Google counts a page as steady.
for (const path of ["/", "/login"]) {
  test(`${path} stays where it is when the font arrives`, async ({ page }) => {
    await page.route("**/*.woff2", async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 1_500));
      await route.continue();
    });
    await page.addInitScript(() => {
      const seen = window as unknown as { shift: number };
      seen.shift = 0;
      new PerformanceObserver((list) => {
        for (const entry of list.getEntries()) seen.shift += (entry as unknown as { value: number }).value;
      }).observe({ type: "layout-shift", buffered: true });
    });
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.waitForFunction(() => document.fonts.check('16px "Instrument Sans"'));
    await page.waitForTimeout(500);
    const shift = await page.evaluate(() => (window as unknown as { shift: number }).shift);
    test.info().annotations.push({ type: "layout shift", description: shift.toFixed(4) });
    expect(shift).toBeLessThan(0.1);
  });
}
