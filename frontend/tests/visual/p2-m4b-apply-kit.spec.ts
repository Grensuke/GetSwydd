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

async function captureAndVerify(page: Page, prefix: string, scrollAnchorId?: string) {
  mkdirSync(ARTIFACT_DIR, { recursive: true });
  for (const theme of ["light", "dark"] as const) {
    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.evaluate(
        ({ t, anchor }) => {
          window.localStorage.setItem("getswydd-theme", t);
          document.documentElement.classList.toggle("dark", t === "dark");
          if (anchor) {
            document.getElementById(anchor)?.scrollIntoView({ behavior: "instant", block: "start" });
          }
        },
        { t: theme, anchor: scrollAnchorId ?? null },
      );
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

  await page.setViewportSize({ width: 1280, height: 820 });
  await page.evaluate(() => {
    window.localStorage.setItem("getswydd-theme", "light");
    document.documentElement.classList.remove("dark");
  });
}

function fetchSampleActiveJobId(): string {
  const script = `
import asyncio
from sqlalchemy import select
from app.core.loop import selector_loop_factory
from app.db.models.job import Job
from app.db.session import get_engine, get_session_factory

async def run():
    f = get_session_factory()
    async with f() as db:
        jid = (
            await db.execute(
                select(Job.id).where(Job.is_active.is_(True), Job.visibility == "shared").limit(1)
            )
        ).scalar_one()
        print(jid)
    await get_engine().dispose()

asyncio.run(run(), loop_factory=selector_loop_factory)
`;
  return execFileSync(BACKEND_PYTHON, ["-c", script], { cwd: BACKEND_DIR, encoding: "utf-8" }).trim();
}

function cleanupEphemeralUser(email: string) {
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

test.describe("P2-M4b Apply Kit Visual & Accessibility Gate", () => {
  test("verifies /signup, /privacy, /settings Apply Kit answers, and /jobs/[id] checklist + approval log", async ({
    page,
  }) => {
    test.setTimeout(240000);
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") {
        consoleErrors.push(msg.text());
      }
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    const testEmail = `hero.m4b.qa.${Date.now()}@example.edu`;

    try {
      // 1. /privacy updated disclosures
      await page.goto("/privacy");
      await expect(page.getByText(/AES-256-GCM/i)).toBeVisible();
      await captureAndVerify(page, "p2m4b-privacy");

      // 2. /signup Consent v3 notice
      await page.goto("/signup");
      await expect(page.getByText(/AES-256-GCM|encrypted/i).first()).toBeVisible();
      await captureAndVerify(page, "p2m4b-signup");

      // Sign up ephemeral student
      await page.getByLabel(/Full name/i).fill("Aarav Mehta");
      await page.getByLabel(/Email/i).fill(testEmail);
      await page.getByLabel("Password", { exact: true }).fill("M4bQaPass!2026");
      await page.getByRole("checkbox").click();
      await page.getByRole("button", { name: /Create account/i }).click();
      await page.waitForURL("**/dashboard");

      // 3. /settings Apply Kit answers card
      await page.goto("/settings#application-answers");
      await expect(page.getByRole("heading", { name: /Reusable Apply Kit answers/i })).toBeVisible();

      await page.getByRole("textbox", { name: /Phone number/i }).fill("+91 98765 43210");
      await page.getByRole("textbox", { name: /Current city/i }).fill("Bengaluru");
      await page
        .getByRole("textbox", { name: /Mailing address/i })
        .fill("HSR Layout Sector 2, Bengaluru 560102");
      await page.getByRole("button", { name: /Add Q&A/i }).click();
      await page.getByLabel(/Question 1/i).fill("Why are you interested in backend systems?");
      await page
        .getByLabel(/Reusable answer 1/i)
        .fill("Built FastAPI APIs and async PostgreSQL pipelines cleanly.");
      await page.getByRole("checkbox", { name: /I confirm these application details/i }).click();
      await page.getByRole("button", { name: /Save Apply Kit answers/i }).click();
      await expect(page.getByText(/Saved \(2026-12-15-v3\)/i)).toBeVisible();

      await captureAndVerify(page, "p2m4b-settings", "application-answers");

      // 4. /jobs/[id] Apply Kit panel (checklist copy, mark applied, approval log, undo)
      const jobId = fetchSampleActiveJobId();
      await page.goto(`/jobs/${jobId}#apply-kit`);
      await expect(page.getByRole("heading", { name: /Apply Kit checklist/i })).toBeVisible();

      await page.getByRole("button", { name: /Copy Phone number/i }).click();
      await page.getByRole("checkbox", { name: /I reviewed my details/i }).click();
      await page.getByLabel(/Submission note/i).fill("Verified via official portal");
      await page.getByRole("button", { name: /Mark as applied/i }).click();

      await expect(page.getByText(/Recorded as applied/i)).toBeVisible();
      await expect(page.getByText(/Approval & confirmation log \(append-only\)/i)).toBeVisible();
      await captureAndVerify(page, "p2m4b-job-apply-kit", "apply-kit");

      // Test Undo flow append-only UI transition
      await page.getByRole("button", { name: /Undo mark as applied/i }).click();
      await page.getByLabel(/Reason \(appends a new undo event/i).fill("QA undo check");
      await page.getByRole("button", { name: /Confirm undo/i }).click();
      await expect(page.getByText(/Mark-as-applied undone/i)).toBeVisible();

      expect(consoleErrors).toEqual([]);
    } finally {
      cleanupEphemeralUser(testEmail);
    }
  });
});
