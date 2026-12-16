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

function seedResumeForEphemeralUserAndFetchJobId(email: string): {
  jobId: string;
  storageKey: string;
} {
  const script = `
import asyncio, hashlib, json, uuid
from sqlalchemy import select
from app.core.config import get_settings
from app.core.loop import selector_loop_factory
from app.db.models.job import Job
from app.db.models.resume import Resume
from app.db.models.user import User
from app.db.session import get_engine, get_session_factory
from app.storage.local import LocalDiskStorage

async def run():
    settings = get_settings()
    storage = LocalDiskStorage(settings.storage_path)
    f = get_session_factory()
    async with f() as db, db.begin():
        user = (await db.execute(select(User).where(User.email == ${JSON.stringify(email)}))).scalar_one()
        pdf_bytes = b"%PDF-1.4 Hero sample attachment CV payload"
        key = f"qa-m6a/{user.id}/qa_resume.pdf"
        await storage.save(key, pdf_bytes)
        db.add(Resume(
            id=uuid.uuid4(),
            user_id=user.id,
            original_filename="Hero_QA_Resume.pdf",
            mime_type="application/pdf",
            size_bytes=len(pdf_bytes),
            storage_key=key,
            file_sha256=hashlib.sha256(pdf_bytes).hexdigest(),
            extracted_text="Python FastAPI PostgreSQL",
            extracted_links=[],
            extraction_method="pdfplumber",
            status="parsed",
            version_number=1,
            is_active=True,
        ))
        jid = (
            await db.execute(
                select(Job.id).where(Job.is_active.is_(True), Job.visibility == "shared").limit(1)
            )
        ).scalar_one()
        print(json.dumps({"jobId": str(jid), "storageKey": key}))
    await get_engine().dispose()

asyncio.run(run(), loop_factory=selector_loop_factory)
`;
  const raw = execFileSync(BACKEND_PYTHON, ["-c", script], {
    cwd: BACKEND_DIR,
    encoding: "utf-8",
  }).trim();
  return JSON.parse(raw) as { jobId: string; storageKey: string };
}

function cleanupEphemeralUserAndFile(email: string, storageKey: string | null) {
  const script = `
import asyncio
from sqlalchemy import text
from app.core.config import get_settings
from app.core.loop import selector_loop_factory
from app.db.session import get_engine, get_session_factory
from app.storage.local import LocalDiskStorage

async def run():
    settings = get_settings()
    storage = LocalDiskStorage(settings.storage_path)
    key = ${storageKey ? JSON.stringify(storageKey) : "None"}
    if key:
        await storage.delete(key)
    f = get_session_factory()
    async with f() as db, db.begin():
        await db.execute(text("DELETE FROM users WHERE email = :em"), {"em": ${JSON.stringify(email)}})
    await get_engine().dispose()

asyncio.run(run(), loop_factory=selector_loop_factory)
`;
  execFileSync(BACKEND_PYTHON, ["-c", script], { cwd: BACKEND_DIR, stdio: "pipe" });
}

test.describe("P2-M6a Gmail Drafts & Approval Visual/Axe Gate", () => {
  test("verifies /jobs/[id]#gmail-draft-heading light/dark viewports, opt-in attach, Open in Gmail, and approval log", async ({
    page,
  }) => {
    test.setTimeout(240000);
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    const testEmail = `hero.m6a.qa.${Date.now()}@example.edu`;
    let storageKey: string | null = null;

    try {
      await page.goto("/signup");
      await page.getByLabel(/Full name/i).fill("Hero QA");
      await page.getByLabel(/Email/i).fill(testEmail);
      await page.getByLabel("Password", { exact: true }).fill("M6aQaPass!2026");
      await page.getByRole("checkbox").click();
      await page.getByRole("button", { name: /Create account/i }).click();
      await page.waitForURL("**/dashboard");

      const seeded = seedResumeForEphemeralUserAndFetchJobId(testEmail);
      storageKey = seeded.storageKey;

      await page.goto(`/jobs/${seeded.jobId}#gmail-draft-heading`);
      await expect(page.getByRole("heading", { name: /Email application & Open in Gmail/i })).toBeVisible();
      await expect(page.getByText(/Unverified recipient address/i)).toBeVisible();

      const attachBox = page.getByRole("checkbox", { name: /Attach my active resume/i });
      await expect(attachBox).not.toBeChecked();
      await expect(page.getByText(/Hero_QA_Resume\.pdf/i)).toBeVisible();

      const gmailLink = page.getByRole("link", { name: /Open in Gmail/i });
      await expect(gmailLink).toHaveAttribute("href", /^https:\/\/mail\.google\.com\/mail\//);

      await page.getByLabel(/Recipient email/i).fill("talent@razorpay.com");
      await attachBox.click();
      await page.getByRole("button", { name: /Prepare & freeze email draft/i }).click();
      await expect(page.getByText(/Verified attachment locked into approval hash/i)).toBeVisible();

      await page.getByRole("checkbox", { name: /I reviewed recipient/i }).click();
      await page.getByRole("checkbox", { name: /I verified this manually typed/i }).click();
      await page.getByRole("button", { name: /Approve email payload/i }).click();

      await expect(page.getByText("Approved (not sent yet)", { exact: true })).toBeVisible();
      await expect(
        page.getByText("Email draft approved (not sent yet)", { exact: true }),
      ).toBeVisible();

      await captureAndVerify(page, "p2m6a-job-gmail", "gmail-draft-heading");
      expect(consoleErrors).toEqual([]);
    } finally {
      cleanupEphemeralUserAndFile(testEmail, storageKey);
    }
  });
});
