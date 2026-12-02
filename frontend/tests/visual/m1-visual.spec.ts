import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const VIEWPORTS = [
  { name: "mobile", width: 375, height: 812 },
  { name: "tablet", width: 768, height: 1024 },
  { name: "desktop", width: 1280, height: 820 },
] as const;

const PUBLIC_PAGES = [
  { slug: "landing", path: "/", heading: /Your next internship, found while you sleep/i },
  { slug: "signup", path: "/signup", heading: /Create your account/i },
  { slug: "login", path: "/login", heading: /Welcome back/i },
] as const;

async function checkAccessibilityAndOverflow(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  );
  expect(overflow).toBe(false);

  const axeResults = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(axeResults.violations).toEqual([]);
}

test.describe("M1 public routes visual & accessibility gate", () => {
  for (const route of PUBLIC_PAGES) {
    for (const theme of ["light", "dark"] as const) {
      for (const vp of VIEWPORTS) {
        test(`${route.path} (${route.slug}) renders cleanly at ${vp.width}px in ${theme} mode`, async ({
          page,
        }) => {
          const errors: string[] = [];
          page.on("console", (msg) => {
            if (msg.type() === "error") errors.push(msg.text());
          });
          page.on("pageerror", (err) => errors.push(err.message));

          await page.setViewportSize({ width: vp.width, height: vp.height });
          await page.addInitScript((t) => {
            window.localStorage.setItem("getswydd-theme", t);
          }, theme);

          await page.goto(route.path, { waitUntil: "load" });
          await page.evaluate(() => document.fonts.ready);
          await expect(page.getByRole("heading", { name: route.heading })).toBeVisible({ timeout: 15000 });
          await page.waitForTimeout(250);

          await checkAccessibilityAndOverflow(page);
          expect(errors).toEqual([]);

          await page.screenshot({
            path: `test-results/${route.slug}-${theme}-${vp.name}-${vp.width}.png`,
            fullPage: false,
          });
        });
      }
    }
  }
});
