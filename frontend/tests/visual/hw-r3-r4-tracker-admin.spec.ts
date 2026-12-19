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

interface SeededFixture {
  savedJobId: string;
  appliedJobId: string;
  interviewJobId: string;
  sourceIds: string[];
  adminEmail: string;
  adminPassword: string;
}

function seedR3R4Fixture(candidateEmail: string, adminEmail: string, adminPassword: string): SeededFixture {
  const script = `
import asyncio, json, uuid
from datetime import UTC, datetime, timedelta
from sqlalchemy import text
from app.core.loop import selector_loop_factory
from app.core.security import hash_password
from app.db.models.job import Job, JobSource
from app.db.models.match import UserJobStatus
from app.db.models.profile import Profile, ProfileSkill
from app.db.models.resume import Resume
from app.db.models.tracker import ApplicationStageEvent
from app.db.models.user import User
from app.db.session import get_engine, get_session_factory

async def run():
    sf = get_session_factory()
    async with sf() as db, db.begin():
        uid = (await db.execute(text("SELECT id FROM users WHERE email = :em"), {"em": ${JSON.stringify(candidateEmail)}})).scalar_one()
        now = datetime.now(UTC)

        rid = uuid.uuid4()
        db.add(Resume(
            id=rid, user_id=uid, original_filename="r3qa.pdf", mime_type="application/pdf",
            size_bytes=1024, file_sha256=uuid.uuid4().hex + uuid.uuid4().hex,
            storage_key=f"qa/{rid}.pdf",
            extracted_text="Aarav QA\\nB.Tech CSE\\nPython FastAPI PostgreSQL",
            status="confirmed", is_active=True,
        ))
        await db.flush()

        pid = uuid.uuid4()
        db.add(Profile(
            id=pid, user_id=uid, resume_id=rid, version_number=1,
            generation_key=f"r3qa-{uuid.uuid4().hex[:8]}", is_active=True,
            confirmed_by_user=True, confirmed_at=now,
            profile_text="Python FastAPI PostgreSQL React",
            profile_json={
                "contact": {"full_name": "Aarav QA", "email": ${JSON.stringify(candidateEmail)}, "phone": "+919800011122", "location": "Bengaluru", "links": {}},
                "summary": "Backend and full-stack student.",
                "education": [{"institution": "NIT QA", "degree": "B.Tech", "field_of_study": "CSE", "end_year": 2027}],
                "experience": [],
                "projects": [{"name": "CampusQueue", "description": "Built FastAPI service with PostgreSQL migrations.", "tech": ["Python", "FastAPI", "PostgreSQL"], "links": []}],
                "skills": [], "certifications": [], "achievements": [],
                "languages_spoken": ["English"], "inferred_seniority": "student", "target_roles_suggested": ["Backend Intern"],
            },
        ))
        await db.flush()

        for raw, norm, cat, ev in (
            ("Python", "Python", "language", "Built FastAPI service."),
            ("FastAPI", "FastAPI", "framework", "Async API endpoints."),
            ("PostgreSQL", "PostgreSQL", "database", "Database schema design."),
        ):
            db.add(ProfileSkill(id=uuid.uuid4(), profile_id=pid, raw_name=raw, normalized_name=norm, category=cat, evidence=ev, source="explicit", confidence=0.95, user_confirmed=True))

        src_gh = uuid.uuid4()
        src_lv = uuid.uuid4()
        src_az = uuid.uuid4()
        db.add_all([
            JobSource(id=src_gh, name=f"r3qa-gh-{uuid.uuid4().hex[:6]}", kind="greenhouse", base_url="https://boards-api.greenhouse.io/v1/boards/demo/jobs", enabled=True),
            JobSource(id=src_lv, name=f"r3qa-lv-{uuid.uuid4().hex[:6]}", kind="lever", base_url="https://api.lever.co/v0/postings/demo", enabled=True),
            JobSource(id=src_az, name=f"r3qa-az-{uuid.uuid4().hex[:6]}", kind="adzuna", base_url="https://api.adzuna.com/v1/api/jobs/in/search", enabled=True),
        ])
        await db.flush()

        j_saved = uuid.uuid4()
        j_applied = uuid.uuid4()
        j_interview = uuid.uuid4()
        db.add_all([
            Job(
                id=j_saved, source_id=src_gh, external_id=f"r3s-{uuid.uuid4().hex[:8]}",
                canonical_key=f"ck-r3s-{uuid.uuid4().hex[:8]}",
                title="Platform Intern (Saved QA)", company="NilaStack", location="Bengaluru",
                country="India", is_remote=False, opportunity_type="internship",
                description_text="Python FastAPI PostgreSQL internship role.",
                apply_url="https://boards.greenhouse.io/nilastack/jobs/101",
                origin="official_api", visibility="shared",
                required_skills=["Python", "FastAPI"], preferred_skills=["PostgreSQL"],
                content_hash=uuid.uuid4().hex, is_active=True,
            ),
            Job(
                id=j_applied, source_id=src_lv, external_id=f"r3a-{uuid.uuid4().hex[:8]}",
                canonical_key=f"ck-r3a-{uuid.uuid4().hex[:8]}",
                title="Backend Engineer Intern (Applied QA)", company="CloudMint", location="Hyderabad",
                country="India", is_remote=True, opportunity_type="internship",
                description_text="PostgreSQL FastAPI backend systems role.",
                apply_url="https://jobs.lever.co/cloudmint/202",
                origin="official_api", visibility="shared",
                required_skills=["Python", "PostgreSQL"], preferred_skills=["FastAPI"],
                content_hash=uuid.uuid4().hex, is_active=True,
            ),
            Job(
                id=j_interview, source_id=src_az, external_id=f"r3i-{uuid.uuid4().hex[:8]}",
                canonical_key=f"ck-r3i-{uuid.uuid4().hex[:8]}",
                title="Junior Python Engineer (Interview QA)", company="VectorGrid", location="Pune",
                country="India", is_remote=False, opportunity_type="job",
                description_text="FastAPI services and SQL migrations.",
                apply_url="https://www.adzuna.in/details/303",
                origin="official_api", visibility="shared",
                required_skills=["Python", "FastAPI"], preferred_skills=[],
                content_hash=uuid.uuid4().hex, is_active=True,
            ),
        ])
        await db.flush()

        old_applied = now - timedelta(days=16)
        db.add_all([
            UserJobStatus(user_id=uid, job_id=j_saved, status="saved", tracker_stage="saved", tracker_updated_at=now - timedelta(days=2)),
            UserJobStatus(
                user_id=uid, job_id=j_applied, status="applied",
                tracker_stage="applied", tracker_updated_at=old_applied,
                reminder_interval_days=7,
            ),
            UserJobStatus(
                user_id=uid, job_id=j_interview, status="applied",
                tracker_stage="interview", tracker_updated_at=now - timedelta(days=1),
            ),
        ])
        await db.flush()

        db.add_all([
            ApplicationStageEvent(id=uuid.uuid4(), user_id=uid, job_id=j_saved, from_stage=None, to_stage="saved", at=now - timedelta(days=2)),
            ApplicationStageEvent(id=uuid.uuid4(), user_id=uid, job_id=j_applied, from_stage=None, to_stage="applied", at=old_applied),
            ApplicationStageEvent(id=uuid.uuid4(), user_id=uid, job_id=j_interview, from_stage=None, to_stage="applied", at=now - timedelta(days=10)),
            ApplicationStageEvent(id=uuid.uuid4(), user_id=uid, job_id=j_interview, from_stage="applied", to_stage="interview", at=now - timedelta(days=1)),
        ])

        admin_uid = uuid.uuid4()
        db.add(User(
            id=admin_uid,
            email=${JSON.stringify(adminEmail)},
            full_name="Synthetic Moderator",
            password_hash=hash_password(${JSON.stringify(adminPassword)}),
            role="admin",
            email_verified=True,
            consent_version="2026-12-01-v3",
            consent_at=now,
            timezone="Asia/Kolkata",
        ))
    await get_engine().dispose()
    print(json.dumps({
        "savedJobId": str(j_saved),
        "appliedJobId": str(j_applied),
        "interviewJobId": str(j_interview),
        "sourceIds": [str(src_gh), str(src_lv), str(src_az)],
        "adminEmail": ${JSON.stringify(adminEmail)},
        "adminPassword": ${JSON.stringify(adminPassword)},
    }))

asyncio.run(run(), loop_factory=selector_loop_factory)
`;
  const stdout = execFileSync(BACKEND_PYTHON, ["-c", script], {
    cwd: BACKEND_DIR,
    encoding: "utf-8",
  }).trim();
  return JSON.parse(stdout) as SeededFixture;
}

function cleanupR3R4Fixture(
  candidateEmail: string,
  adminEmail: string,
  jobIds: string[],
  sourceIds: string[],
) {
  const script = `
import asyncio
from sqlalchemy import text
from app.core.loop import selector_loop_factory
from app.db.session import get_engine, get_session_factory

async def run():
    sf = get_session_factory()
    async with sf() as db, db.begin():
        await db.execute(text("DELETE FROM users WHERE email = ANY(:ems)"), {"ems": [${JSON.stringify(candidateEmail)}, ${JSON.stringify(adminEmail)}]})
        jids = ${JSON.stringify(jobIds)}
        sids = ${JSON.stringify(sourceIds)}
        if jids:
            await db.execute(text("DELETE FROM jobs WHERE id::text = ANY(:jids)"), {"jids": jids})
        if sids:
            await db.execute(text("DELETE FROM job_sources WHERE id::text = ANY(:sids)"), {"sids": sids})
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

test.describe("HW-R3 & HW-R4 Tracker + RBAC Admin Visual & E2E QA", () => {
  test("verifies /tracker Kanban, reminders, interview prep, analytics, shared flagging, and /admin console at 360/768/1280 light+dark", async ({
    page,
    browser,
  }) => {
    test.setTimeout(240000);
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    const ts = Date.now();
    const candidateEmail = `aarav.r3qa.${ts}@example.edu`;
    const adminEmail = `mod.r4qa.${ts}@example.com`;
    const adminPassword = `ModQa!Pass_${ts}`;
    let fixture: SeededFixture | null = null;

    try {
      await page.goto("/signup");
      await page.getByLabel(/Full name/i).fill("Aarav QA");
      await page.getByRole("button", { name: /^Next$/i }).click();
      await page.getByLabel(/Enter mail/i).fill(candidateEmail);
      await page.getByLabel("Password", { exact: true }).fill("CandidateQa!2026");
      await page.getByRole("checkbox").click();
      await page.getByRole("button", { name: /Create account/i }).click();
      await page.waitForURL("**/dashboard");

      fixture = seedR3R4Fixture(candidateEmail, adminEmail, adminPassword);

      // 1. /tracker Kanban, derived No reply (>14d), move, reminder, interview prep, analytics
      await page.goto("/tracker");
      await expect(page.getByTestId("tracker-column-saved")).toBeVisible();
      await expect(page.getByTestId("tracker-column-applied")).toBeVisible();
      await expect(page.getByTestId("tracker-column-interview")).toBeVisible();
      await expect(page.getByTestId("tracker-column-offer")).toBeVisible();
      await expect(page.getByTestId("tracker-column-rejected")).toBeVisible();
      await expect(page.getByText(/No reply \(>14d\)/i)).toBeVisible();
      await expect(page.getByText("Small sample (<5)").first()).toBeVisible();

      // Open interview prep modal for Saved card and close it before screenshot pass
      const savedCard = page.getByTestId(`tracker-card-${fixture.savedJobId}`);
      await savedCard.getByRole("button", { name: /Interview prep/i }).click();
      await expect(page.getByRole("dialog")).toBeVisible();
      await expect(page.getByText("Q1")).toBeVisible({ timeout: 20000 });
      await page.getByRole("button", { name: /^Close$/i }).click();
      await expect(page.getByRole("dialog")).toBeHidden();

      // Change reminder interval and verify persistence
      await page
        .getByLabel("Follow-up reminder for Backend Engineer Intern (Applied QA)")
        .selectOption("3");
      await expect(
        page.getByLabel("Follow-up reminder for Backend Engineer Intern (Applied QA)"),
      ).toHaveValue("3");

      await auditAndCapture(page, "hw-r3-tracker");

      // 2. /jobs/[id]: verify Interview Prep + Flag shared job workflow
      await page.goto(`/jobs/${fixture.savedJobId}`);
      await expect(page.getByRole("button", { name: /Report listing issue/i })).toBeVisible();
      await page.getByRole("button", { name: /Report listing issue/i }).click();
      await page.getByLabel(/Optional details/i).fill("Apply link returned 404 in QA");
      await page.getByRole("button", { name: /Submit report/i }).click();
      await expect(page.getByRole("button", { name: /Listing reported/i })).toBeVisible();

      await page.getByRole("button", { name: /Load interview prep/i }).click();
      await expect(page.getByText("Q1")).toBeVisible({ timeout: 20000 });
      await auditAndCapture(page, "hw-r4-job-flag");

      // Candidate navigating to /admin sees restricted message
      await page.goto("/admin");
      await expect(
        page.getByRole("heading", { name: /Admin access required/i }),
      ).toBeVisible();

      // 3. Admin login on single /login -> automatic redirect to /admin -> moderate & audit
      const adminCtx = await browser.newContext();
      const adminPage = await adminCtx.newPage();
      adminPage.on("console", (msg) => {
        if (msg.type() === "error") consoleErrors.push(msg.text());
      });
      adminPage.on("pageerror", (err) => consoleErrors.push(err.message));

      await adminPage.goto("/login");
      await adminPage.getByPlaceholder("Enter email").fill(adminEmail);
      await adminPage.getByPlaceholder("Enter password").fill(adminPassword);
      await adminPage.getByRole("button", { name: /Log in/i }).click();
      await adminPage.waitForURL("**/admin");

      await expect(adminPage.getByText(/Zero-PII boundary active/i)).toBeVisible();
      await expect(adminPage.getByText("Platform Intern (Saved QA)")).toBeVisible();
      await auditAndCapture(adminPage, "hw-r4-admin");

      await adminPage.getByRole("button", { name: /Deactivate job/i }).first().click();
      await expect(adminPage.getByText(/No flags match this filter/i)).toBeVisible({
        timeout: 15000,
      });
      await expect(adminPage.getByText("admin_flag_resolved").first()).toBeVisible();

      await adminCtx.close();
      expect(consoleErrors).toEqual([]);
    } finally {
      if (fixture) {
        cleanupR3R4Fixture(
          candidateEmail,
          adminEmail,
          [fixture.savedJobId, fixture.appliedJobId, fixture.interviewJobId],
          fixture.sourceIds,
        );
      } else {
        cleanupR3R4Fixture(candidateEmail, adminEmail, [], []);
      }
    }
  });
});
