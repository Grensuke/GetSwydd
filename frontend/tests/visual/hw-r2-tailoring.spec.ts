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

function seedTailoringFixture(email: string): { jobId: string } {
  const script = `
import asyncio, json, uuid
from datetime import UTC, datetime
from sqlalchemy import text
from app.core.loop import selector_loop_factory
from app.db.models.job import Job, JobSource
from app.db.models.profile import Profile, ProfileSkill
from app.db.models.resume import Resume
from app.db.session import get_engine, get_session_factory

async def run():
    sf = get_session_factory()
    async with sf() as db, db.begin():
        uid = (await db.execute(text("SELECT id FROM users WHERE email = :em"), {"em": ${JSON.stringify(email)}})).scalar_one()
        now = datetime.now(UTC)
        rid = uuid.uuid4()
        db.add(Resume(
            id=rid, user_id=uid, original_filename="r2.pdf", mime_type="application/pdf",
            size_bytes=1024, file_sha256=uuid.uuid4().hex + uuid.uuid4().hex,
            storage_key=f"qa/{rid}.pdf",
            extracted_text="Devak Demo\\nB.Tech CSE NIT Pune\\nBuilt Python scripts.",
            status="confirmed", is_active=True,
        ))
        await db.flush()
        pid = uuid.uuid4()
        db.add(Profile(
            id=pid, user_id=uid, resume_id=rid, version_number=1,
            generation_key=f"r2qa-{uuid.uuid4().hex[:8]}", is_active=True,
            confirmed_by_user=True, confirmed_at=now,
            profile_text="Python FastAPI PostgreSQL Docker",
            profile_json={
                "contact": {"full_name": "Devak Demo", "email": ${JSON.stringify(email)}, "phone": "+919800011122", "location": "Bengaluru", "links": {}},
                "summary": "CSE undergraduate building Python backend systems.",
                "education": [{"institution": "NIT Pune", "degree": "B.Tech", "field_of_study": "CSE", "end_year": 2027}],
                "experience": [{"company": "CampusPay", "role": "Backend Intern", "start": "2025-05", "end": "2025-07", "summary": ["Built REST APIs using Python, FastAPI, PostgreSQL, and Docker."], "skills_used": ["Python", "FastAPI", "PostgreSQL", "Docker"]}],
                "projects": [{"name": "RelayQueue", "description": "Async worker in Python and Docker.", "tech": ["Python", "Docker"], "links": []}],
                "skills": [], "certifications": [], "achievements": [],
                "languages_spoken": ["English"], "inferred_seniority": "student", "target_roles_suggested": ["Backend Intern"],
            },
        ))
        await db.flush()
        for raw, norm, cat, ev in (
            ("Python", "Python", "language", "Built Python scripts."),
            ("FastAPI", "FastAPI", "framework", "Confirmed FastAPI backend work."),
            ("PostgreSQL", "PostgreSQL", "database", "Confirmed PostgreSQL schema."),
            ("Docker", "Docker", "tool", "Confirmed Docker runtime."),
        ):
            db.add(ProfileSkill(id=uuid.uuid4(), profile_id=pid, raw_name=raw, normalized_name=norm, category=cat, evidence=ev, source="explicit", confidence=0.92, user_confirmed=True))
        sid = uuid.uuid4()
        db.add(JobSource(id=sid, name=f"r2qa-src-{uuid.uuid4().hex[:8]}", kind="greenhouse", base_url="https://boards-api.greenhouse.io/v1/boards/demo/jobs", enabled=True))
        await db.flush()
        jid = uuid.uuid4()
        db.add(Job(
            id=jid, source_id=sid, external_id=f"r2qa-{uuid.uuid4().hex[:8]}",
            canonical_key=f"ck-r2qa-{uuid.uuid4().hex[:8]}",
            title="Backend Engineering Intern (R2 QA)", company="NilaStack QA",
            location="Bengaluru", country="India", is_remote=False,
            opportunity_type="internship",
            description_text="Looking for Python, FastAPI, PostgreSQL, Docker, and Kubernetes.",
            apply_url="https://boards.greenhouse.io/nilastack/jobs/99999",
            origin="official_api", visibility="shared",
            required_skills=["Python", "FastAPI", "PostgreSQL"],
            preferred_skills=["Docker", "Kubernetes"],
            content_hash=uuid.uuid4().hex, is_active=True,
        ))
    await get_engine().dispose()
    print(json.dumps({"jobId": str(jid)}))

asyncio.run(run(), loop_factory=selector_loop_factory)
`;
  const stdout = execFileSync(BACKEND_PYTHON, ["-c", script], {
    cwd: BACKEND_DIR,
    encoding: "utf-8",
  }).trim();
  return JSON.parse(stdout) as { jobId: string };
}

function cleanupTailoringFixture(email: string, jobId: string | null) {
  const script = `
import asyncio
from sqlalchemy import text
from app.core.loop import selector_loop_factory
from app.db.session import get_engine, get_session_factory

async def run():
    sf = get_session_factory()
    async with f_ctx(sf) as db, db.begin():
        await db.execute(text("DELETE FROM users WHERE email = :em"), {"em": ${JSON.stringify(email)}})
        jid = ${jobId ? JSON.stringify(jobId) : "None"}
        if jid:
            src = (await db.execute(text("DELETE FROM jobs WHERE id = :jid RETURNING source_id"), {"jid": jid})).scalar_one_or_none()
            if src:
                await db.execute(text("DELETE FROM job_sources WHERE id = :sid"), {"sid": str(src)})
    await get_engine().dispose()

def f_ctx(sf):
    return sf()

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

test.describe("HW-R2 Grounded Tailoring & ATS Proxy QA", () => {
  test("verifies /jobs/[id] tailoring generation, ATS gauge, evidence chips, 360px layout, and 0 Axe violations", async ({
    page,
  }) => {
    test.setTimeout(180000);
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    const testEmail = `devak.r2.qa.${Date.now()}@example.edu`;
    let seededJobId: string | null = null;

    try {
      await page.goto("/signup");
      await page.getByLabel(/Full name/i).fill("Devak Demo");
      await page.getByRole("button", { name: /^Next$/i }).click();
      await page.getByLabel(/Enter mail/i).fill(testEmail);
      await page.getByLabel("Password", { exact: true }).fill("R2QaPass!2026");
      await page.getByRole("checkbox").click();
      await page.getByRole("button", { name: /Create account/i }).click();
      await page.waitForURL("**/dashboard");

      const seeded = seedTailoringFixture(testEmail);
      seededJobId = seeded.jobId;

      await page.goto(`/jobs/${seededJobId}`);
      await expect(page.getByTestId("tailor-generate-button")).toBeVisible();
      await page.getByTestId("tailor-generate-button").click();

      await expect(page.getByTestId("tailoring-result")).toBeVisible({ timeout: 30000 });
      await expect(page.getByTestId("ats-before-value")).toBeVisible();
      await expect(page.getByTestId("ats-after-value")).toBeVisible();
      await expect(page.getByTestId("missing-keywords-panel")).toContainText(
        "Add only if you really have them",
      );
      await expect(page.getByTestId("missing-keywords-panel")).toContainText("Kubernetes");
      await expect(page.getByTestId("tailored-cover-letter-section")).toContainText(
        "NilaStack QA",
      );
      await expect(page.getByTestId("ats-before-value")).toContainText("Your resume covers");
      await expect(page.getByTestId("ats-after-value")).toContainText("Your resume covers");
      await expect(page.getByTestId("how-calculated-button")).toBeVisible();
      await page.getByTestId("how-calculated-button").click();
      await expect(page.getByTestId("how-calculated-popover")).toBeVisible();
      await expect(page.getByTestId("evidence-chip-block-Contact")).toBeVisible();
      await expect(page.getByTestId("evidence-chip-block-Skills")).toBeVisible();
      await expect(page.getByTestId("evidence-chip-block-Education")).toBeVisible();
      await expect(page.getByText("Repaired on retry")).toHaveCount(0);
      await expect(page.getByTestId("export-resume-docx-button")).toBeVisible();
      await expect(page.getByTestId("export-resume-pdf-button")).toBeVisible();
      await expect(page.getByTestId("export-cover-docx-button")).toBeVisible();
      await expect(page.getByTestId("export-cover-pdf-button")).toBeVisible();

      // Click first evidence chip and assert evidence drawer appears
      const firstChip = page.locator('[data-testid^="evidence-chip-"]').first();
      await firstChip.click();
      await expect(page.locator('[data-testid^="evidence-drawer-"]').first()).toBeVisible();

      // Verify panel fits cleanly at 360/768/1280 in light & dark with 0 Axe violations
      await page.getByTestId("tailoring-panel").scrollIntoViewIfNeeded();
      await auditAndCapture(page, "hw-r2-tailoring");
      expect(consoleErrors).toEqual([]);
    } finally {
      cleanupTailoringFixture(testEmail, seededJobId);
    }
  });
});
