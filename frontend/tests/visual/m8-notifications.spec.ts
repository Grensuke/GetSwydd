import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "child_process";
import { resolve } from "path";

const BACKEND_PYTHON = resolve(__dirname, "../../../backend/.venv/Scripts/python.exe");
const BACKEND_DIR = resolve(__dirname, "../../../backend");

const VIEWPORTS = [
  { name: "mobile", width: 375, height: 812 },
  { name: "tablet", width: 768, height: 1024 },
  { name: "desktop", width: 1280, height: 820 },
] as const;

async function captureAndVerify(page: Page, prefix: string) {
  for (const theme of ["light", "dark"] as const) {
    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.evaluate((t) => {
        window.localStorage.setItem("getswydd-theme", t);
        document.documentElement.classList.toggle("dark", t === "dark");
      }, theme);
      await page.waitForTimeout(450);

      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
      );
      expect(overflow).toBe(false);

      const axeResults = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
        .analyze();
      expect(axeResults.violations).toEqual([]);

      await page.screenshot({
        path: `test-results/${prefix}-${theme}-${vp.name}-${vp.width}.png`,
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

function seedNotificationsForEmail(email: string) {
  const script = `
import asyncio, json
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from sqlalchemy import select
from app.core.loop import selector_loop_factory
from app.db.models.job import Job
from app.db.models.notification import Notification
from app.db.models.user import User
from app.db.session import get_engine, get_session_factory

async def seed():
    f = get_session_factory()
    async with f() as db, db.begin():
        u = (await db.execute(select(User).where(User.email == ${JSON.stringify(email)}))).scalar_one()
        u.email_verified = True
        job = (await db.execute(select(Job).where(Job.is_active.is_(True)).limit(1))).scalar_one_or_none()
        jid = job.id if job else None
        now = datetime.now(UTC)
        db.add_all([
            Notification(
                user_id=u.id,
                job_id=jid,
                kind="new_strong_match",
                channel="inapp",
                dedupe_key=f"pw-strong-{uuid4()}",
                payload_json={
                    "job_id": str(jid) if jid else None,
                    "title": job.title if job else "Software Engineer Intern",
                    "company": job.company if job else "Razorpay",
                    "location": "Bengaluru",
                    "is_remote": False,
                    "final_score": 66.2,
                    "priority": "good_fit",
                    "reasons": ["Python and FastAPI skills match.", "Relevant backend coursework."],
                    "apply_url": job.apply_url if job else "https://razorpay.com/jobs/example",
                },
                status="sent",
                sent_at=now - timedelta(minutes=15),
                created_at=now - timedelta(minutes=15),
            ),
            Notification(
                user_id=u.id,
                job_id=jid,
                kind="deadline_reminder",
                channel="inapp",
                dedupe_key=f"pw-dl-{uuid4()}",
                payload_json={
                    "job_id": str(jid) if jid else None,
                    "title": "SDE Intern — Cloud Platform",
                    "company": "Atlassian",
                    "location": "Bengaluru",
                    "is_remote": True,
                    "deadline": (now + timedelta(days=3)).date().isoformat(),
                    "days_left": 3,
                    "apply_url": "https://www.atlassian.com/company/careers/example",
                },
                status="sent",
                sent_at=now - timedelta(hours=1),
                created_at=now - timedelta(hours=1),
            ),
            Notification(
                user_id=u.id,
                job_id=None,
                kind="daily_digest",
                channel="inapp",
                dedupe_key=f"pw-digest-{uuid4()}",
                payload_json={
                    "digest_date": (now - timedelta(days=1)).date().isoformat(),
                    "new_matches_count": 2,
                    "upcoming_deadlines_count": 1,
                    "matches": [
                        {"job_id": str(jid) if jid else None, "title": "Full Stack Intern", "company": "Zerodha", "final_score": 63.0},
                        {"job_id": None, "title": "Platform Engineering Intern", "company": "Groww", "final_score": 60.5},
                    ],
                    "deadlines": [
                        {"job_id": None, "title": "Graduate Trainee", "company": "BrowserStack", "deadline": now.date().isoformat(), "days_left": 1},
                    ],
                },
                status="sent",
                sent_at=now - timedelta(days=1),
                read_at=now - timedelta(hours=18),
                created_at=now - timedelta(days=1),
            ),
        ])
    await get_engine().dispose()

asyncio.run(seed(), loop_factory=selector_loop_factory)
`;
  execFileSync(BACKEND_PYTHON, ["-c", script], { cwd: BACKEND_DIR, stdio: "pipe" });
}

test.describe("M8 Notifications Center Visual & Accessibility Gate", () => {
  test("renders empty and populated notifications inbox cleanly with unread badge sync", async ({
    page,
  }) => {
    test.setTimeout(180000);
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error" && !msg.text().includes("status of 409 (Conflict)")) {
        consoleErrors.push(msg.text());
      }
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    const testEmail = `hero.m8.${Date.now()}@example.edu`;
    await page.goto("/signup");
    await page.getByLabel(/Full name/i).fill("Aarav Sharma");
    await page.getByLabel(/Email/i).fill(testEmail);
    await page.getByLabel("Password", { exact: true }).fill("M8Password!2026");
    await page.getByRole("checkbox").click();
    await page.getByRole("button", { name: /Create account/i }).click();
    await page.waitForURL("**/dashboard");

    // 1. Soft-navigate to /notifications -> Empty inbox
    await page.getByRole("link", { name: /^Notifications/i }).click();
    await page.waitForURL("**/notifications");
    await expect(page.getByText(/No notifications yet/i)).toBeVisible();
    await captureAndVerify(page, "m8-notifications-empty");

    // 2. Seed real notifications while on /dashboard, then soft-click Notifications -> badge syncs without hard reload
    await page.getByRole("link", { name: /^Dashboard/i }).click();
    await page.waitForURL("**/dashboard");
    seedNotificationsForEmail(testEmail);
    await page.getByRole("link", { name: /^Notifications/i }).click();
    await page.waitForURL("**/notifications");
    await expect(page.getByTestId("sidebar-unread-badge")).toHaveText("2 unread");
    await expect(page.getByText(/Daily opportunity summary/i)).toBeVisible();
    await captureAndVerify(page, "m8-notifications-list");

    // Verify badge also renders on /dashboard via soft navigation
    await page.getByRole("link", { name: /^Dashboard/i }).click();
    await page.waitForURL("**/dashboard");
    await expect(page.getByTestId("sidebar-unread-badge")).toHaveText("2 unread");
    await page.getByRole("link", { name: /^Notifications/i }).click();
    await page.waitForURL("**/notifications");

    // 3. Mark one read -> badge drops to 1; Mark all read -> badge clears across reload
    const markReadBtns = page.getByRole("button", { name: /^Mark read$/i });
    await markReadBtns.first().click();
    await expect(page.getByTestId("sidebar-unread-badge")).toHaveText("1 unread");

    await page.getByRole("button", { name: /Mark all read/i }).click();
    await expect(page.getByTestId("sidebar-unread-badge")).toBeHidden();
    await page.reload({ waitUntil: "load" });
    await expect(page.getByTestId("sidebar-unread-badge")).toBeHidden();

    expect(consoleErrors).toEqual([]);
  });
});
