import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const VIEWPORTS = [
  { name: "mobile", width: 375, height: 812 },
  { name: "tablet", width: 768, height: 1024 },
  { name: "desktop", width: 1280, height: 820 },
] as const;

test.describe("Styleguide visual and accessibility gate", () => {
  for (const theme of ["light", "dark"] as const) {
    for (const vp of VIEWPORTS) {
      test(`/styleguide renders cleanly at ${vp.width}px in ${theme} mode`, async ({ page }) => {
        const errors: string[] = [];
        page.on("console", (msg) => {
          if (msg.type() === "error") errors.push(msg.text());
        });
        page.on("pageerror", (err) => errors.push(err.message));

        await page.setViewportSize({ width: vp.width, height: vp.height });
        await page.addInitScript((t) => {
          window.localStorage.setItem("getswydd-theme", t);
        }, theme);

        await page.goto("/styleguide", { waitUntil: "networkidle" });
        await expect(page.getByRole("heading", { name: "GetSwydd Design System" })).toBeVisible();

        // No horizontal overflow
        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
        );
        expect(overflow).toBe(false);

        // Axe WCAG 2.2 AA check
        const axeResults = await new AxeBuilder({ page })
          .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
          .analyze();
        expect(axeResults.violations).toEqual([]);

        // Zero console/hydration errors
        expect(errors).toEqual([]);

        await page.screenshot({
          path: `test-results/styleguide-${theme}-${vp.name}-${vp.width}.png`,
          fullPage: false,
        });
      });
    }
  }
});
