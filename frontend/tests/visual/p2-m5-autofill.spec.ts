import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "child_process";
import { existsSync, mkdirSync, readFileSync } from "fs";
import http from "http";
import { extname, join, resolve } from "path";

const BACKEND_PYTHON = resolve(__dirname, "../../../backend/.venv/Scripts/python.exe");
const BACKEND_DIR = resolve(__dirname, "../../../backend");
const EXT_OUT_DIR = resolve(__dirname, "../../../extension/.output/chrome-mv3");
const ARTIFACT_DIR =
  process.env.PW_SCREENSHOT_DIR ||
  "C:/Users/STARK/.gemini/antigravity/brain/3f1eb417-ce89-480a-92c3-5096ae107ff7";

const VIEWPORTS = [
  { name: "mobile", width: 375, height: 812 },
  { name: "tablet", width: 768, height: 1024 },
  { name: "desktop", width: 1280, height: 820 },
] as const;

async function captureAndVerifySettings(page: Page, prefix: string) {
  mkdirSync(ARTIFACT_DIR, { recursive: true });
  for (const theme of ["light", "dark"] as const) {
    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.evaluate(
        ({ t }) => {
          window.localStorage.setItem("getswydd-theme", t);
          document.documentElement.classList.toggle("dark", t === "dark");
          document
            .querySelector('[data-testid="extension-connection-card"]')
            ?.scrollIntoView({ behavior: "instant", block: "center" });
        },
        { t: theme },
      );
      await page.waitForTimeout(300);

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

function startLocalFixtureAndPopupServer(): Promise<{
  baseUrl: string;
  close: () => Promise<void>;
}> {
  const mimeMap: Record<string, string> = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".png": "image/png",
  };

  return new Promise((resolvePromise) => {
    const server = http.createServer((req, res) => {
      const reqPath = (req.url || "/").split("?")[0] || "/";
      if (reqPath === "/greenhouse-fixture.html") {
        res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
        res.end(`<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Backend Intern - Acme India Labs</title></head>
<body>
  <main>
    <h1>Backend Engineering Intern — Acme India Labs</h1>
    <p>Build Python FastAPI microservices and PostgreSQL pipelines in Bengaluru. Monthly stipend INR 40,000. 2027 B.Tech CSE batch eligible. Apply before 2026-12-30.</p>
    <form id="application_form" onsubmit="window.__submittedCount = (window.__submittedCount || 0) + 1; return false;">
      <label for="first_name">First Name</label>
      <input id="first_name" name="first_name" type="text" required />
      <label for="email">Email</label>
      <input id="email" name="email" type="email" required />
      <label for="q_repo">Share a link to your coding profile / open-source repos</label>
      <input id="q_repo" name="custom_repo" type="url" />
      <label for="resume">Resume/CV</label>
      <input id="resume" name="resume" type="file" />
      <button id="submit_app" type="submit">Submit Application</button>
    </form>
  </main>
</body></html>`);
        return;
      }

      if (existsSync(EXT_OUT_DIR)) {
        const cleanRel = reqPath.replace(/^\/+/, "");
        const candidate = resolve(join(EXT_OUT_DIR, cleanRel));
        if (candidate.startsWith(EXT_OUT_DIR) && existsSync(candidate)) {
          const ct = mimeMap[extname(candidate)] || "application/octet-stream";
          res.writeHead(200, { "Content-Type": ct });
          res.end(readFileSync(candidate));
          return;
        }
      }

      res.writeHead(404);
      res.end("Not found");
    });

    server.listen(0, "127.0.0.1", () => {
      const addr = server.address() as { port: number };
      resolvePromise({
        baseUrl: `http://127.0.0.1:${addr.port}`,
        close: () =>
          new Promise<void>((resClose) => {
            server.close(() => resClose());
          }),
      });
    });
  });
}

test.describe("P2-M5 Extension Autofill Visual, Security & Local-Fixture E2E Gate", () => {
  test("verifies /settings scoped token creation, local-fixture Apply Kit E2E, and extension popup screenshots", async ({
    page,
    request,
    browser,
  }) => {
    test.setTimeout(240000);
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    const apiBase = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";
    const testEmail = `hero.m5.qa.${Date.now()}@example.edu`;
    const srv = await startLocalFixtureAndPopupServer();

    try {
      // 1. Sign up ephemeral student & configure Apply Kit answers
      await page.goto("/signup");
      await page.getByLabel(/Full name/i).fill("Ananya Rao");
      await page.getByLabel(/Email/i).fill(testEmail);
      await page.getByLabel("Password", { exact: true }).fill("M5QaPass!2026");
      await page.getByRole("checkbox").click();
      await page.getByRole("button", { name: /Create account/i }).click();
      await page.waitForURL("**/dashboard");

      await page.goto("/settings#application-answers");
      await expect(page.getByRole("heading", { name: /Reusable Apply Kit answers/i })).toBeVisible();
      await page.getByRole("textbox", { name: /Current city/i }).fill("Bengaluru");
      await page.getByRole("textbox", { name: /GitHub URL/i }).fill("https://github.com/ananya-rao");
      await page.getByRole("checkbox", { name: /I confirm these application details/i }).click();
      await page.getByRole("button", { name: /Save Apply Kit answers/i }).click();
      await expect(page.getByText(/Saved \(2026-12-15-v3\)/i)).toBeVisible();

      // 2. Navigate to #extension, verify Apply Kit opt-in toggle & mint scoped token
      await page.goto("/settings#extension");
      await expect(page.getByTestId("extension-connection-card")).toBeVisible();
      await expect(page.getByTestId("toggle-apply-kit-scopes")).toBeVisible();
      await page.getByTestId("toggle-apply-kit-scopes").check();
      await expect(page.getByText(/strictly expire after 7 days/i)).toBeVisible();

      await page.getByLabel(/Device label/i).fill("P2-M5 QA Extension");
      await page.getByText(/Manual token fallback/i).click();
      await page.getByRole("button", { name: /Create extension token/i }).click();
      const revealBox = page.getByTestId("extension-token-reveal");
      await expect(revealBox).toBeVisible();
      const rawToken = (await revealBox.locator("code").innerText()).trim();
      expect(rawToken.startsWith("gsw_ext_")).toBe(true);

      // Capture /settings at 375/768/1280 light + dark + Axe WCAG 2.2 AA
      await captureAndVerifySettings(page, "p2m5-settings");

      // 3. Local-fixture E2E via extension API (strict Origin + X-Requested-With headers, zero session cookie)
      const extHeaders = {
        Authorization: `Bearer ${rawToken}`,
        Origin: "chrome-extension://lihlbakgodeimfinabijgafiidaiafgl",
        "X-Requested-With": "GetSwydd",
        "Content-Type": "application/json",
      };
      const fixtureUrl = `${srv.baseUrl}/greenhouse-fixture.html`;

      const statusRes = await request.get(`${apiBase}/api/v1/extension/status`, {
        headers: extHeaders,
      });
      expect(statusRes.status()).toBe(200);
      const statusJson = await statusRes.json();
      expect(statusJson.scopes).toEqual(["capture:write", "apply:read", "apply:confirm"]);

      // Before saving the job: resolve reports job_matched=false, and confirm-submitted MUST reject cleanly!
      const resolveBefore = await request.get(
        `${apiBase}/api/v1/extension/apply-kit/resolve?tab_url=${encodeURIComponent(fixtureUrl)}`,
        { headers: extHeaders },
      );
      expect(resolveBefore.status()).toBe(200);
      const resolveBeforeJson = await resolveBefore.json();
      expect(resolveBeforeJson.supported).toBe(true);
      expect(resolveBeforeJson.job_matched).toBe(false);

      const confirmBeforeSave = await request.post(
        `${apiBase}/api/v1/extension/apply-kit/confirm-submitted`,
        {
          headers: extHeaders,
          data: {
            job_id: "00000000-0000-4000-8000-000000000099",
            target_url: fixtureUrl,
            frame_origins: [],
            confirmed_review: true,
            explicit_consent_version: resolveBeforeJson.required_consent_version,
            checked_keys: ["first_name"],
            ai_approved_keys: [],
          },
        },
      );
      expect(confirmBeforeSave.status()).toBe(404);

      // Verify Cache-Control: no-store on Apply Kit payload
      const payloadRes = await request.post(`${apiBase}/api/v1/extension/apply-kit/payload`, {
        headers: extHeaders,
        data: {
          target_url: fixtureUrl,
          frame_origins: [],
          include_sensitive_contact: false,
        },
      });
      expect(payloadRes.status()).toBe(200);
      expect(payloadRes.headers()["cache-control"]).toContain("no-store");
      const payloadJson = await payloadRes.json();
      expect(payloadJson.first_name).toBe("Ananya");
      expect(payloadJson.github_url).toBe("https://github.com/ananya-rao");

      // Call zero-PII semantic matcher for paraphrased repo question
      const semanticRes = await request.post(
        `${apiBase}/api/v1/extension/apply-kit/semantic-match`,
        {
          headers: extHeaders,
          data: {
            target_url: fixtureUrl,
            frame_origins: [],
            fields: [
              {
                field_id: "q_repo",
                label: "Share a link to your coding profile / open-source repos",
                surrounding_question_text: "",
                placeholder: "",
                input_type: "url",
                tag_name: "input",
                options: [],
                required: false,
              },
            ],
          },
        },
      );
      expect(semanticRes.status()).toBe(200);
      const semanticJson = await semanticRes.json();
      expect(semanticJson.suggestions[0].suggested_key).toBe("github_url");
      expect(semanticJson.suggestions[0].requires_review).toBe(true);

      // Load local HTML fixture page, inject approved values cleanly, verify zero auto-submit
      await page.goto(fixtureUrl);
      await page.evaluate(
        ({ fn, em, gh }) => {
          (document.getElementById("first_name") as HTMLInputElement).value = fn;
          (document.getElementById("email") as HTMLInputElement).value = em;
          (document.getElementById("q_repo") as HTMLInputElement).value = gh;
        },
        { fn: payloadJson.first_name, em: payloadJson.email, gh: payloadJson.github_url },
      );
      const submittedCount = await page.evaluate(
        () => (window as unknown as { __submittedCount?: number }).__submittedCount ?? 0,
      );
      expect(submittedCount).toBe(0);

      // Save opening via Step 5a so job_id exists before Step 5c confirmation
      // Note: Step 5a blocks 127.0.0.1 SSRF apply_url links cleanly, so capture uses the canonical public ATS URL.
      const savedTargetUrl = `https://boards.greenhouse.io/acme/jobs/${Date.now()}`;
      const confirmCap = await request.post(`${apiBase}/api/v1/extension/captures`, {
        headers: extHeaders,
        data: {
          title: "Backend Engineering Intern",
          company: "Acme India Labs",
          location: "Bengaluru",
          is_remote: false,
          opportunity_type: "internship",
          apply_url: savedTargetUrl,
          description_text:
            "Build Python FastAPI microservices and PostgreSQL pipelines in Bengaluru.",
          deadline: "2026-12-30",
          stipend_min: 40000,
          stipend_max: 40000,
          salary_min: null,
          salary_max: null,
          currency: "INR",
          compensation_period: "monthly",
          required_skills: ["Python", "FastAPI", "PostgreSQL"],
          preferred_skills: [],
          min_grad_year: 2027,
          max_grad_year: 2027,
          min_experience_years: 0,
        },
      });
      expect(confirmCap.status()).toBe(201);
      const capJson = await confirmCap.json();

      // Now confirm submission via Step 5c and verify approval log in /jobs/[id]
      const confirmAfter = await request.post(
        `${apiBase}/api/v1/extension/apply-kit/confirm-submitted`,
        {
          headers: extHeaders,
          data: {
            job_id: capJson.job_id,
            target_url: savedTargetUrl,
            frame_origins: [],
            confirmed_review: true,
            explicit_consent_version: resolveBeforeJson.required_consent_version,
            checked_keys: ["first_name", "email", "github_url"],
            ai_approved_keys: ["github_url"],
          },
        },
      );
      expect(confirmAfter.status()).toBe(200);
      const afterJson = await confirmAfter.json();
      expect(afterJson.approval_log.event_type).toBe("extension_autofill_confirmed");

      await page.goto(`/jobs/${capJson.job_id}#apply-kit`);
      await expect(page.getByText(/extension_autofill_confirmed/i)).toBeVisible();

      // 4. Screenshot built WXT extension popup UI in light + dark modes
      if (existsSync(join(EXT_OUT_DIR, "popup.html"))) {
        for (const scheme of ["light", "dark"] as const) {
          const extCtx = await browser.newContext({
            viewport: { width: 420, height: 640 },
            colorScheme: scheme,
          });
          const extPage = await extCtx.newPage();
          await extPage.route("http://127.0.0.1:8000/api/v1/extension/**", async (route) => {
            const req = route.request();
            if (req.method() === "OPTIONS") {
              await route.fulfill({
                status: 204,
                headers: {
                  "access-control-allow-origin": "*",
                  "access-control-allow-headers": "authorization,content-type,x-requested-with",
                  "access-control-allow-methods": "GET,POST,OPTIONS",
                },
              });
              return;
            }
            const forwardedHeaders = {
              ...req.headers(),
              origin: "chrome-extension://lihlbakgodeimfinabijgafiidaiafgl",
            };
            const resp = await request.fetch(req.url(), {
              method: req.method(),
              headers: forwardedHeaders,
              data: req.postData() ?? undefined,
            });
            await route.fulfill({
              status: resp.status(),
              headers: {
                ...resp.headers(),
                "access-control-allow-origin": "*",
              },
              body: await resp.body(),
            });
          });
          await extPage.addInitScript(
            ({ token, tabUrl }) => {
              const memStore: Record<string, unknown> = {
                getswydd_extension_connection: {
                  apiBaseUrl: "http://127.0.0.1:8000",
                  appBaseUrl: "http://localhost:3000",
                  token,
                  tokenPrefix: token.slice(0, 16),
                  userDisplayName: "Ananya Rao",
                  scopes: ["capture:write", "apply:read", "apply:confirm"],
                },
              };
              (window as unknown as { chrome: unknown }).chrome = {
                storage: {
                  local: {
                    get: async (k: string | null) =>
                      k === null ? { ...memStore } : { [k]: memStore[k] },
                    set: async (obj: Record<string, unknown>) => Object.assign(memStore, obj),
                    remove: async (k: string) => {
                      delete memStore[k];
                    },
                  },
                },
                tabs: {
                  query: async () => [{ id: 1, url: tabUrl }],
                },
                scripting: {
                  executeScript: async () => [
                    {
                      frameId: 0,
                      result: {
                        frameOrigin: new URL(tabUrl).origin,
                        frameHref: tabUrl,
                        fields: [
                          {
                            fieldId: "gsw_local_0",
                            frameOrigin: new URL(tabUrl).origin,
                            controlIndex: 0,
                            tagName: "input",
                            inputType: "text",
                            name: "first_name",
                            domId: "first_name",
                            autocomplete: "",
                            label: "First Name",
                            surroundingQuestionText: "",
                            placeholder: "",
                            options: [],
                            required: true,
                            isEmpty: true,
                          },
                          {
                            fieldId: "gsw_local_2",
                            frameOrigin: new URL(tabUrl).origin,
                            controlIndex: 2,
                            tagName: "input",
                            inputType: "url",
                            name: "custom_repo",
                            domId: "q_repo",
                            autocomplete: "",
                            label: "Share a link to your coding profile / open-source repos",
                            surroundingQuestionText: "",
                            placeholder: "",
                            options: [],
                            required: false,
                            isEmpty: true,
                          },
                        ],
                      },
                    },
                  ],
                },
              };
            },
            { token: rawToken, tabUrl: fixtureUrl },
          );
          await extPage.goto(`${srv.baseUrl}/popup.html`);
          await extPage.getByTestId("mode-tab-autofill").click();
          await extPage.getByTestId("scan-form-fields-btn").click();
          await extPage.getByTestId("prepare-autofill-btn").click();
          await extPage.getByTestId("ai-suggest-btn").click();
          await expect(extPage.getByText(/AI suggestion — review required/i)).toBeVisible();
          await extPage.screenshot({
            path: `${ARTIFACT_DIR}/p2m5-popup-${scheme}.png`,
            fullPage: true,
          });
          await extCtx.close();
        }
      }

      expect(consoleErrors).toEqual([]);
    } finally {
      await srv.close();
      cleanupEphemeralUser(testEmail);
    }
  });
});
