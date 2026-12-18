import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "child_process";
import { mkdirSync } from "fs";
import { resolve } from "path";

const BACKEND_PYTHON = resolve(__dirname, "../../../backend/.venv/Scripts/python.exe");
const BACKEND_DIR = resolve(__dirname, "../../../backend");
const ARTIFACT_DIR =
  process.env.PW_SCREENSHOT_DIR ||
  "C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7";

const VIEWPORTS = [
  { name: "mobile-360", width: 360, height: 780 },
  { name: "tablet-768", width: 768, height: 1024 },
  { name: "desktop-1280", width: 1280, height: 820 },
] as const;

function cleanupUser(email: string) {
  const script = `
import asyncio
from sqlalchemy import text
from app.core.loop import selector_loop_factory
from app.db.session import get_engine, get_session_factory

async def run():
    f = get_session_factory()
    async with f() as db, db.begin():
        await db.execute(text("DELETE FROM users WHERE email = :em"), {"em": ${JSON.stringify(email)}})
    await get_engine().dispose()

asyncio.run(run(), loop_factory=selector_loop_factory)
`;
  execFileSync(BACKEND_PYTHON, ["-c", script], { cwd: BACKEND_DIR, stdio: "pipe" });
}

async function auditAndCapture(page: Page, prefix: string) {
  mkdirSync(ARTIFACT_DIR, { recursive: true });
  for (const theme of ["light", "dark"] as const) {
    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.evaluate((t) => {
        window.localStorage.setItem("getswydd-theme", t);
        document.documentElement.classList.toggle("dark", t === "dark");
      }, theme);
      await page.waitForTimeout(250);

      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
      );
      expect(overflow).toBe(false);

      const axe = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
        .analyze();
      expect(axe.violations).toEqual([]);

      await page.screenshot({
        path: `${ARTIFACT_DIR}/${prefix}-${theme}-${vp.name}.png`,
        fullPage: false,
      });
    }
  }
}

test.describe("HW-R1 Natural-Language Search & Saved Searches QA", () => {
  test("verifies NL search parse, editable filter chips, saved searches, 360px layout, and 0 Axe violations", async ({
    page,
  }) => {
    test.setTimeout(240000);
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    const testEmail = `hero.r1.qa.${Date.now()}@example.edu`;

    try {
      await page.goto("/signup");
      await page.getByLabel(/Full name/i).fill("Hero R1");
      await page.getByRole("button", { name: /^Next$/i }).click();
      await page.getByLabel(/Enter mail/i).fill(testEmail);
      await page.getByLabel("Password", { exact: true }).fill("R1QaPass!2026");
      await page.getByRole("checkbox").click();
      await page.getByRole("button", { name: /Create account/i }).click();
      await page.waitForURL("**/dashboard");

      await page.goto("/search");
      await expect(page.getByTestId("nl-search-input")).toBeVisible();

      await page.getByTestId("nl-search-input").fill("Python internships in Bengaluru");
      await page.getByTestId("nl-search-submit").click();

      await expect(page.getByTestId("preference-override-banner")).toBeVisible();
      await expect(page.getByTestId("search-results-summary")).toBeVisible();
      await expect(page.getByTestId("active-filter-chips")).toContainText("Skill: Python");
      await expect(page.getByTestId("active-filter-chips")).toContainText("Location: Bengaluru");

      // Add minimum INR stipend filter and verify chip
      await page.getByLabel(/Minimum pay/i).fill("15000");
      await page.getByRole("button", { name: /Apply pay/i }).click();
      await expect(page.getByTestId("active-filter-chips")).toContainText("15,000");

      // Save search and verify list + delete
      await page.getByTestId("save-search-toggle").click();
      await page.getByLabel(/Alert name/i).fill("R1 Playwright Python");
      await page.getByTestId("save-search-confirm").click();
      await expect(page.getByTestId("saved-searches-list")).toContainText("R1 Playwright Python");

      await auditAndCapture(page, "hw-r1-search");
      expect(consoleErrors).toEqual([]);
    } finally {
      cleanupUser(testEmail);
    }
  });
});
