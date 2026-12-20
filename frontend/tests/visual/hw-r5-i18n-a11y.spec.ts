0import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "child_process";
import { mkdirSync } from "fs";
import { resolve } from "path";

const BACKEND_PYTHON = resolve(__dirname, "../../../backend/.venv/Scripts/python.exe");
const BACKEND_DIR = resolve(__dirname, "../../../backend");
const ARTIFACT_DIR =
  process.env.PW_SCREENSHOT_DIR ||
  "C:/Users/Neo/.gemini/antigravity/brain/79667e61-d647-4e63-958c-326c59c38cf3/r5_screenshots";

const LOCALES = ["en", "te", "hi"] as const;
const THEMES = ["light", "dark"] as const;
const VIEWPORTS = [
  { name: "mobile-360", width: 360, height: 800 },
  { name: "tablet-768", width: 768, height: 1024 },
  { name: "desktop-1280", width: 1280, height: 820 },
] as const;

interface SeededR5Fixture {
  email: string;
  password: string;
  jobId: string;
  sourceId: string;
}

function seedR5User(
  email: string,
  password: string,
  onboardingCompleted = true,
): SeededR5Fixture {
  const script = `
import asyncio, json, uuid
from datetime import UTC, datetime, timedelta
from app.core.loop import selector_loop_factory
from app.core.security import hash_password
from app.db.models.job import Job, JobSource
from app.db.models.match import Match, UserJobStatus
from app.db.models.notification import Notification
from app.db.models.preference import Preference
from app.db.models.profile import Profile, ProfileSkill
from app.db.models.resume import Resume
from app.db.models.tracker import ApplicationStageEvent
from app.db.models.user import User
from app.db.session import get_engine, get_session_factory

async def run():
    sf = get_session_factory()
    async with sf() as db, db.begin():
        now = datetime.now(UTC)
        uid = uuid.uuid4()
        db.add(User(
            id=uid,
            email=${JSON.stringify(email)},
            full_name="Ananya Synthetic",
            password_hash=hash_password(${JSON.stringify(password)}),
            role="candidate",
            email_verified=True,
            consent_version="2026-12-15-v3",
            consent_at=now,
            timezone="Asia/Kolkata",
            ui_language="en",
            onboarding_completed_at=now if ${onboardingCompleted ? "True" : "False"} else None,
        ))
        await db.flush()

        rid = uuid.uuid4()
        db.add(Resume(
            id=rid, user_id=uid, original_filename="ananya_synthetic.pdf",
            mime_type="application/pdf", size_bytes=2048,
            file_sha256=uuid.uuid4().hex + uuid.uuid4().hex,
            storage_key=f"qa/{rid}.pdf",
            extracted_text="Ananya Synthetic\\nB.Tech CSE\\nPython FastAPI PostgreSQL React",
            status="confirmed", is_active=True,
        ))
        await db.flush()

        pid = uuid.uuid4()
        db.add(Profile(
            id=pid, user_id=uid, resume_id=rid, version_number=1,
            generation_key=f"r5qa-{uuid.uuid4().hex[:8]}", is_active=True,
            confirmed_by_user=True, confirmed_at=now,
            profile_text="Python FastAPI PostgreSQL React",
            profile_json={
                "contact": {"full_name": "Ananya Synthetic", "email": ${JSON.stringify(email)}, "phone": "+919800000000", "location": "Hyderabad", "links": {}},
                "summary": "Final-year CSE student focusing on backend systems.",
                "education": [{"institution": "NIT QA", "degree": "B.Tech", "field_of_study": "CSE", "end_year": 2027}],
                "experience": [],
                "projects": [{"name": "CampusQueue", "description": "Built FastAPI service with PostgreSQL.", "tech": ["Python", "FastAPI", "PostgreSQL"], "links": []}],
                "skills": [], "certifications": [], "achievements": [],
                "languages_spoken": ["English", "Telugu"], "inferred_seniority": "student", "target_roles_suggested": ["Backend Intern"],
            },
        ))
        await db.flush()

        for raw, norm, cat, ev in (
            ("Python", "Python", "language", "Built FastAPI service."),
            ("FastAPI", "FastAPI", "framework", "Async API endpoints."),
            ("PostgreSQL", "PostgreSQL", "database", "SQL schema design."),
            ("React", "React", "framework", "Built accessible UI components."),
        ):
            db.add(ProfileSkill(
                id=uuid.uuid4(), profile_id=pid, raw_name=raw, normalized_name=norm,
                category=cat, evidence=ev, source="explicit", confidence=0.95, user_confirmed=True,
            ))

        db.add(Preference(
            user_id=uid, desired_roles=["Backend Intern", "Full Stack Intern"],
            locations=["Hyderabad", "Bengaluru"], remote_ok=True,
            opportunity_types=["internship", "job"], min_stipend_inr=15000,
        ))

        src_id = uuid.uuid4()
        db.add(JobSource(
            id=src_id, name=f"r5qa-gh-{uuid.uuid4().hex[:6]}",
            kind="greenhouse",
            base_url="https://boards-api.greenhouse.io/v1/boards/demo/jobs",
            enabled=True,
        ))
        await db.flush()

        jid = uuid.uuid4()
        db.add(Job(
            id=jid, source_id=src_id, external_id=f"r5-{uuid.uuid4().hex[:8]}",
            canonical_key=f"ck-r5-{uuid.uuid4().hex[:8]}",
            title="Python Backend Intern (R5 QA)", company="KaveriCloud",
            location="Hyderabad", country="India", is_remote=True,
            opportunity_type="internship", stipend_min=30000, stipend_max=35000,
            compensation_period="monthly", currency="INR",
            deadline=(now + timedelta(days=2)).date(), deadline_source="source_field",
            description_text="Looking for Python, FastAPI, PostgreSQL backend intern to build reliable APIs.",
            apply_url="https://boards.greenhouse.io/kavericloud/jobs/101",
            origin="official_api", visibility="shared",
            required_skills=["Python", "FastAPI", "PostgreSQL"],
            preferred_skills=["React"],
            content_hash=uuid.uuid4().hex, is_active=True,
        ))
        await db.flush()

        db.add(Match(
            id=uuid.uuid4(), user_id=uid, job_id=jid, profile_id=pid,
            skill_overlap_score=90.0, semantic_score=84.0,
            candidate_score=87.0, final_score=88.0, llm_reranked=True,
            matched_skills=["Python", "FastAPI", "PostgreSQL"],
            missing_skills=[],
            reasons=["matched_skills: Python, FastAPI, PostgreSQL", "location_match: Hyderabad"],
            red_flags=[],
            priority="apply_soon",
        ))

        db.add(UserJobStatus(
            user_id=uid, job_id=jid, status="saved",
            tracker_stage="saved", tracker_updated_at=now,
        ))
        db.add(ApplicationStageEvent(
            id=uuid.uuid4(), user_id=uid, job_id=jid,
            from_stage=None, to_stage="saved", at=now,
        ))

        db.add(Notification(
            id=uuid.uuid4(), user_id=uid, job_id=jid,
            kind="deadline_reminder", channel="inapp",
            status="sent",
            dedupe_key=f"r5qa:{uid}:{jid}",
            payload_json={
                "title": "Python Backend Intern (R5 QA)",
                "company": "KaveriCloud",
                "deadline": (now + timedelta(days=2)).date().isoformat(),
                "apply_url": "https://boards.greenhouse.io/kavericloud/jobs/101",
                "final_score": 88,
            },
            sent_at=now, created_at=now,
        ))
    await get_engine().dispose()
    print(json.dumps({
        "email": ${JSON.stringify(email)},
        "password": ${JSON.stringify(password)},
        "jobId": str(jid),
        "sourceId": str(src_id),
    }))

asyncio.run(run(), loop_factory=selector_loop_factory)
`;
  const stdout = execFileSync(BACKEND_PYTHON, ["-c", script], {
    cwd: BACKEND_DIR,
    encoding: "utf-8",
  }).trim();
  return JSON.parse(stdout) as SeededR5Fixture;
}

function cleanupR5User(email: string, jobId: string | null, sourceId: string | null) {
  const script = `
import asyncio
from sqlalchemy import text
from app.core.loop import selector_loop_factory
from app.db.session import get_engine, get_session_factory

async def run():
    sf = get_session_factory()
    async with sf() as db, db.begin():
        await db.execute(text("DELETE FROM users WHERE email = :em"), {"em": ${JSON.stringify(email)}})
        if ${JSON.stringify(jobId)}:
            await db.execute(text("DELETE FROM jobs WHERE id::text = :jid"), {"jid": ${JSON.stringify(jobId)}})
        if ${JSON.stringify(sourceId)}:
            await db.execute(text("DELETE FROM job_sources WHERE id::text = :sid"), {"sid": ${JSON.stringify(sourceId)}})
    await get_engine().dispose()

asyncio.run(run(), loop_factory=selector_loop_factory)
`;
  execFileSync(BACKEND_PYTHON, ["-c", script], { cwd: BACKEND_DIR, stdio: "pipe" });
}

async function setThemeAndLocale(
  page: Page,
  baseURL: string,
  locale: string,
  theme: "light" | "dark",
  applyDomTheme = true,
) {
  await page.context().addCookies([
    {
      name: "NEXT_LOCALE",
      value: locale,
      url: baseURL,
      sameSite: "Lax",
    },
  ]);
  if (applyDomTheme) {
    await page.evaluate((t) => {
      try {
        window.localStorage.setItem("getswydd-theme", t);
      } catch {
        // about:blank before first navigation
      }
      document.documentElement.classList.toggle("dark", t === "dark");
    }, theme);
  }
}

async function runRouteMatrix(
  page: Page,
  baseURL: string,
  routes: readonly { name: string; path: string; expectedLang?: string }[],
  captureRepresentative: boolean,
) {
  mkdirSync(ARTIFACT_DIR, { recursive: true });
  for (const route of routes) {
    for (const locale of LOCALES) {
      for (const theme of THEMES) {
        await setThemeAndLocale(page, baseURL, locale, theme, false);
        await page.goto(route.path, { waitUntil: "domcontentloaded" });
        await page.evaluate((t) => {
          window.localStorage.setItem("getswydd-theme", t);
          document.documentElement.classList.toggle("dark", t === "dark");
        }, theme);
        await page.waitForTimeout(120);

        const langAttr = await page.evaluate(() => document.documentElement.lang);
        expect(langAttr, `Expected <html lang="${locale}"> on ${route.path}`).toBe(locale);

        for (const vp of VIEWPORTS) {
          await page.setViewportSize({ width: vp.width, height: vp.height });
          await page.waitForTimeout(40);

          const overflow = await page.evaluate(
            () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
          );
          expect(
            overflow,
            `Horizontal overflow on ${route.path} (${locale}/${theme}/${vp.name})`,
          ).toBe(false);

          const axe = await new AxeBuilder({ page })
            .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
            .analyze();
          const blocking = axe.violations.filter(
            (v) => v.impact === "serious" || v.impact === "critical",
          );
          expect(
            blocking,
            `Serious/critical axe violations on ${route.path} (${locale}/${theme}/${vp.name}): ${JSON.stringify(
              blocking.map((b) => ({ id: b.id, impact: b.impact, nodes: b.nodes.length })),
            )}`,
          ).toEqual([]);

          if (
            captureRepresentative &&
            theme === "light" &&
            (vp.width === 360 || vp.width === 1280) &&
            (route.name === "landing" ||
              route.name === "dashboard" ||
              route.name === "matches" ||
              route.name === "notifications" ||
              route.name === "settings")
          ) {
            await page.screenshot({
              path: `${ARTIFACT_DIR}/r5-${route.name}-${locale}-${vp.name}.png`,
              fullPage: false,
            });
          }
        }
      }
    }
  }
}

async function signInOnPage(page: Page, email: string, password: string) {
  await page.goto("/login");
  await page.locator('input[type="email"]').fill(email);
  await page.locator('input[type="password"]').fill(password);
  await page.locator('button[type="submit"]').click();
  await page.waitForURL("**/dashboard", { timeout: 25000, waitUntil: "commit" });
  await page.getByTestId("hero-all-pool-matches").waitFor({ state: "visible", timeout: 15000 });
}

test.describe("HW-R5 i18n, Accessibility & Mobile Visual Matrix", () => {
  test("1. Public & Auth routes pass 3x2x3 matrix (en/te/hi x light/dark x 360/768/1280)", async ({
    page,
    baseURL,
  }) => {
    test.setTimeout(360000);
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    await runRouteMatrix(
      page,
      baseURL ?? "http://localhost:3000",
      [
        { name: "landing", path: "/" },
        { name: "login", path: "/login" },
        { name: "signup", path: "/signup" },
        { name: "privacy", path: "/privacy" },
        { name: "terms", path: "/terms" },
      ],
      true,
    );
    expect(consoleErrors).toEqual([]);
  });

  test("2. Core workspace routes Part A (dashboard, matches, search) pass 3x2x3 matrix", async ({
    page,
    baseURL,
  }) => {
    test.setTimeout(360000);
    const ts = Date.now();
    const email = `ananya.r5a.${ts}@example.edu`;
    const password = `R5Qa!Pass_${ts}`;
    const fixture = seedR5User(email, password, true);

    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    try {
      await signInOnPage(page, email, password);
      await runRouteMatrix(
        page,
        baseURL ?? "http://localhost:3000",
        [
          { name: "dashboard", path: "/dashboard" },
          { name: "matches", path: "/matches" },
          { name: "search", path: "/search" },
        ],
        true,
      );
      expect(consoleErrors).toEqual([]);
    } finally {
      cleanupR5User(email, fixture.jobId, fixture.sourceId);
    }
  });

  test("3. Workspace routes Part B (saved, tracker, notifications, profile) pass 3x2x3 matrix", async ({
    page,
    baseURL,
  }) => {
    test.setTimeout(360000);
    const ts = Date.now();
    const email = `ananya.r5b.${ts}@example.edu`;
    const password = `R5Qa!Pass_${ts}`;
    const fixture = seedR5User(email, password, true);

    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    try {
      await signInOnPage(page, email, password);
      await runRouteMatrix(
        page,
        baseURL ?? "http://localhost:3000",
        [
          { name: "saved", path: "/saved" },
          { name: "tracker", path: "/tracker" },
          { name: "notifications", path: "/notifications" },
          { name: "profile", path: "/profile" },
        ],
        true,
      );
      expect(consoleErrors).toEqual([]);
    } finally {
      cleanupR5User(email, fixture.jobId, fixture.sourceId);
    }
  });

  test("4. Workspace routes Part C (settings, capture, onboarding, job detail) + 200% zoom pass 3x2x3 matrix", async ({
    page,
    baseURL,
  }) => {
    test.setTimeout(360000);
    const ts = Date.now();
    const email = `ananya.r5c.${ts}@example.edu`;
    const password = `R5Qa!Pass_${ts}`;
    const fixture = seedR5User(email, password, true);

    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    try {
      await signInOnPage(page, email, password);
      await runRouteMatrix(
        page,
        baseURL ?? "http://localhost:3000",
        [
          { name: "settings", path: "/settings" },
          { name: "capture", path: "/capture" },
          { name: "onboarding", path: "/onboarding" },
          { name: "job-detail", path: `/jobs/${fixture.jobId}` },
        ],
        true,
      );

      // Verify 200% zoom equivalent (640x480 CSS viewport) has zero clipping/overflow
      await setThemeAndLocale(page, baseURL ?? "http://localhost:3000", "te", "light", false);
      await page.setViewportSize({ width: 640, height: 480 });
      await page.goto("/notifications");
      await page.waitForTimeout(150);
      const zoomOverflow = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
      );
      expect(zoomOverflow).toBe(false);
      expect(consoleErrors).toEqual([]);
    } finally {
      cleanupR5User(email, fixture.jobId, fixture.sourceId);
    }
  });

  test("5. Pseudo-locale (qps) pass + full Telugu E2E flow (switch, login, search, job/tailor, tracker move, voice alert, replay onboarding)", async ({
    page,
    baseURL,
  }) => {
    test.setTimeout(180000);
    const ts = Date.now();
    const email = `ananya.r5e2e.${ts}@example.edu`;
    const password = `R5Qa!Pass_${ts}`;
    const fixture = seedR5User(email, password, false);
    const resolvedBase = baseURL ?? "http://127.0.0.1:3100";

    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    await page.addInitScript(() => {
      (window as unknown as { __r5Spoken: Array<{ text: string; lang: string }> }).__r5Spoken = [];
      class MockUtterance {
        text: string;
        lang = "";
        voice: unknown = null;
        rate = 1;
        volume = 1;
        constructor(t: string) {
          this.text = t;
        }
      }
      (window as unknown as { SpeechSynthesisUtterance: typeof MockUtterance }).SpeechSynthesisUtterance =
        MockUtterance;
      Object.defineProperty(window, "speechSynthesis", {
        configurable: true,
        value: {
          getVoices: () => [
            { lang: "en-IN", name: "Mock English" },
            { lang: "te-IN", name: "Mock Telugu" },
            { lang: "hi-IN", name: "Mock Hindi" },
          ],
          speak: (u: MockUtterance) => {
            (window as unknown as { __r5Spoken: Array<{ text: string; lang: string }> }).__r5Spoken.push({
              text: u.text,
              lang: u.lang,
            });
          },
          cancel: () => {},
          addEventListener: () => {},
          removeEventListener: () => {},
        },
      });
    });

    try {
      // Pseudo-locale verification across key screens in non-production
      await setThemeAndLocale(page, resolvedBase, "qps", "light", false);
      for (const route of ["/", "/login", "/signup"]) {
        await page.goto(route);
        const bodyText = await page.locator("body").innerText();
        expect(bodyText, `Pseudo-locale markers missing on ${route}`).toContain("[⟦");
      }

      // 1. Switch language to Telugu on Landing
      await setThemeAndLocale(page, resolvedBase, "en", "light", false);
      await page.goto("/");
      await page.getByTestId("lang-switch-te").first().click();
      await page.waitForFunction(() => document.documentElement.lang === "te");

      // 2. Log in (preserves Telugu language selection)
      await signInOnPage(page, email, password);
      await page.waitForFunction(() => document.documentElement.lang === "te");

      // Dismiss first-run 5-step onboarding on first login
      const tourDialog = page.getByTestId("first-run-onboarding-dialog");
      if (await tourDialog.isVisible()) {
        await page.getByTestId("onboarding-skip-btn").click();
        await expect(tourDialog).toBeHidden();
      }

      // 3. Search in Telugu UI
      await page.goto("/search");
      const searchInput = page.getByRole("textbox").first();
      await searchInput.fill("python");
      await searchInput.press("Enter");
      await expect(page.getByTestId(`search-result-${fixture.jobId}`)).toBeVisible({
        timeout: 15000,
      });

      // 4. Open job detail & Tailoring Panel (mock /tailor payload deterministically if offline)
      await page.route(`**/api/v1/jobs/${fixture.jobId}/tailor`, async (route) => {
        if (route.request().method() === "POST") {
          await route.fulfill({
            status: 200,
            contentType: "application/json",
            body: JSON.stringify({
              id: "doc-r5-qa",
              job_id: fixture.jobId,
              profile_id: "prof-r5-qa",
              profile_hash: "phash",
              job_hash: "jhash",
              prompt_version: "tailoring_v3",
              model: "synthetic-r5-qa",
              provider: "groq",
              cached: false,
              used_fallback: false,
              fallback_reason: null,
              ats_before: 75,
              ats_after: 92,
              ats_gain: 17,
              ats_alias_before: 80,
              ats_alias_after: 95,
              ats_alias_gain: 15,
              matched_count_before: 3,
              matched_count_after: 4,
              total_keywords_count: 4,
              alias_matched_count_before: 3,
              alias_matched_count_after: 4,
              ats_disclaimer: "Keyword proxy only.",
              no_improvement_possible: false,
              status_message: null,
              first_pass_failure_rate: 0,
              matched_keywords_before: ["Python", "FastAPI", "PostgreSQL"],
              missing_keywords_before: ["React"],
              matched_keywords_after: ["Python", "FastAPI", "PostgreSQL", "React"],
              missing_keywords_after: [],
              newly_matched_keywords: ["React"],
              alias_matched_keywords_before: ["Python", "FastAPI", "PostgreSQL"],
              alias_matched_keywords_after: ["Python", "FastAPI", "PostgreSQL", "React"],
              alias_missing_keywords_after: [],
              missing_required_after: [],
              missing_preferred_after: [],
              pool_remaining_tokens: 18500,
              pool_daily_limit: 20000,
              pool_reset_at: "2026-12-21T00:00:00+00:00",
              pool_exhausted: false,
              structured_resume: {
                full_name: "Ananya R5",
                contact_line: "ananya.r5@example.edu | Hyderabad, India",
                contact_fact_ids: ["contact:0"],
                relevant_skills: {
                  category_label: "Relevant skills",
                  skills: ["Python", "FastAPI", "PostgreSQL", "React"],
                  fact_ids: ["f1"],
                },
                summary_lines: [
                  {
                    section: "Summary",
                    text: "Built FastAPI service with PostgreSQL and React dashboard.",
                    fact_ids: ["f1"],
                    line_origin: "rewritten",
                    fallback_verbatim: false,
                  },
                ],
                skill_groups: [],
                experience_entries: [],
                project_entries: [],
                education_entries: [],
                certification_lines: [],
                achievement_lines: [],
              },
              resume_lines: [
                {
                  section: "Summary",
                  text: "Built FastAPI service with PostgreSQL and React dashboard.",
                  fact_ids: ["f1"],
                  line_origin: "rewritten",
                  fallback_verbatim: false,
                },
              ],
              cover_letter_body_lines: [
                {
                  section: "Cover Letter",
                  paragraph: 1,
                  text: "Excited to contribute Python and FastAPI backend experience.",
                  fact_ids: ["f1"],
                  line_origin: "rewritten",
                  fallback_verbatim: false,
                },
              ],
              cover_letter_greeting: "Dear Hiring Team,",
              cover_letter_closing: "Sincerely, Ananya R5",
              blocked_lines: [],
              facts: [
                {
                  fact_id: "f1",
                  category: "project",
                  title: "CampusQueue",
                  text: "Built FastAPI service with PostgreSQL.",
                  evidence: "Built FastAPI service with PostgreSQL.",
                },
              ],
              resume_markdown: "- Built FastAPI service with PostgreSQL and React dashboard.",
              resume_text: "Built FastAPI service with PostgreSQL and React dashboard.",
              cover_letter_full_text: "Excited to contribute Python and FastAPI backend experience.",
              created_at: new Date().toISOString(),
            }),
          });
        } else {
          await route.continue();
        }
      });

      await page.goto(`/jobs/${fixture.jobId}`);
      await expect(
        page
          .getByTestId("opportunity-detail-panel")
          .getByRole("heading", { name: "Python Backend Intern (R5 QA)" }),
      ).toBeVisible();
      const tailorBtn = page.getByTestId("tailor-generate-button");
      await expect(tailorBtn).toBeVisible();
      await tailorBtn.click();
      await expect(page.getByText("ఆంగ్లంలో రూపొందించబడింది").first()).toBeVisible({
        timeout: 15000,
      });

      // 5. Move tracker card stage
      await page.goto("/tracker");
      const stageSelect = page.locator(`#move-stage-${fixture.jobId}`);
      await expect(stageSelect).toBeVisible();
      await stageSelect.selectOption("applied");
      await expect(stageSelect).toHaveValue("applied");

      // 6. Enable cues in Settings, receive/listen to alert in Notifications with te-IN voice
      await page.goto("/settings");
      const cueSwitch = page.locator('button[role="switch"]').first();
      if ((await cueSwitch.getAttribute("aria-checked")) !== "true") {
        await cueSwitch.click();
      }

      await page.goto("/notifications");
      await page.getByRole("button", { name: /వినండి/i }).first().click();
      const spoken = await page.evaluate(
        () => (window as unknown as { __r5Spoken: Array<{ text: string; lang: string }> }).__r5Spoken,
      );
      expect(spoken.length).toBeGreaterThanOrEqual(1);
      expect(spoken[spoken.length - 1]?.lang).toBe("te-IN");
      expect(spoken[spoken.length - 1]?.text.length).toBeLessThanOrEqual(160);
      expect(spoken[spoken.length - 1]?.text).not.toContain("https://");

      // 7. Replay onboarding in Telugu
      await page.goto("/settings");
      await page.getByRole("button", { name: /గైడ్‌ను మళ్లీ చూడండి/i }).last().click();
      await expect(page.getByTestId("first-run-onboarding-dialog")).toBeVisible();
      await expect(page.getByTestId("onboarding-step-progress")).toContainText("1");

      await page.screenshot({
        path: `${ARTIFACT_DIR}/r5-e2e-telugu-onboarding.png`,
        fullPage: false,
      });

      expect(consoleErrors).toEqual([]);
    } finally {
      cleanupR5User(email, fixture.jobId, fixture.sourceId);
    }
  });
});
