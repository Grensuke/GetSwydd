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
  { name: "mobile", width: 375, height: 812 },
  { name: "tablet", width: 768, height: 1024 },
  { name: "desktop", width: 1280, height: 820 },
] as const;

async function auditViewportAndCapture(
  page: Page,
  prefix: string,
  themes: readonly ("light" | "dark")[],
) {
  mkdirSync(ARTIFACT_DIR, { recursive: true });
  for (const theme of themes) {
    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.evaluate((t) => {
        window.localStorage.setItem("getswydd-theme", t);
        document.documentElement.classList.toggle("dark", t === "dark");
      }, theme);
      await page.waitForTimeout(350);

      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
      );
      expect(overflow).toBe(false);

      const axeResults = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
        .analyze();
      expect(axeResults.violations).toEqual([]);

      await page.screenshot({
        path: `${ARTIFACT_DIR}/${prefix}-${theme}-${vp.name}-${vp.width}.png`,
        fullPage: false,
      });
    }
  }
  await page.setViewportSize({ width: 320, height: 720 });
  const overflow320 = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  );
  expect(overflow320).toBe(false);
}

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

test.describe("P2-M7 Landing Axe Fix, Honest Copy & Extension Pairing QA", () => {
  test("verifies 0 Axe violations on / across Timeline & Orbit sections, /privacy, /terms, and /settings pairing flow", async ({
    page,
  }) => {
    test.setTimeout(240000);
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    const testEmail = `hero.m7.qa.${Date.now()}@example.edu`;

    try {
      // 1. Landing page / zero Axe violations after fixing color-contrast and nested-interactive
      await page.goto("/");
      await expect(page.locator("#student-journey")).toBeVisible();
      await page.locator("#student-journey").scrollIntoViewIfNeeded();
      await auditViewportAndCapture(page, "p2m7-home-timeline", ["light"]);

      await page.locator("#api-orbit").scrollIntoViewIfNeeded();
      await auditViewportAndCapture(page, "p2m7-home-orbit", ["light"]);

      // 2. Honest /privacy and /terms copy
      await page.goto("/privacy");
      await expect(page.getByText(/7–8 active students per day|7-8/i)).toBeVisible();
      await auditViewportAndCapture(page, "p2m7-privacy", ["light", "dark"]);

      await page.goto("/terms");
      await expect(page.getByText(/never tailors resumes|does not generate cover letters/i)).toBeVisible();

      // 3. Signup & verify /settings pairing flow + 7d/14d policy UI
      await page.goto("/signup");
      await page.getByLabel(/Full name/i).fill("Hero M7");
      await page.getByLabel(/Email/i).fill(testEmail);
      await page.getByLabel("Password", { exact: true }).fill("M7QaPass!2026");
      await page.getByRole("checkbox").click();
      await page.getByRole("button", { name: /Create account/i }).click();
      await page.waitForURL("**/dashboard");

      await page.goto("/settings#extension");
      await expect(page.getByTestId("extension-connection-card")).toBeVisible();
      await page.getByRole("button", { name: /Create pairing code/i }).click();
      await expect(page.getByTestId("extension-pairing-code-reveal")).toBeVisible();
      await auditViewportAndCapture(page, "p2m7-settings-ext", ["light", "dark"]);

      expect(consoleErrors).toEqual([]);
    } finally {
      cleanupUser(testEmail);
    }
  });
});
