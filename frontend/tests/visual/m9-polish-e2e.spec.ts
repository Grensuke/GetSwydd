import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "fs";
import { resolve } from "path";

const FIXTURES_DIR = resolve(__dirname, "../.fixtures");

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

test.describe("M9 End-to-End Smoke, Export/Delete UI & Full Screen Polish", () => {
  test("public marketing, privacy, unsubscribe & styleguide screens pass polish and A11y", async ({
    page,
  }) => {
    test.setTimeout(180000);
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    for (const [slug, url] of [
      ["m9-home", "/"],
      ["m9-login", "/login"],
      ["m9-signup", "/signup"],
      ["m9-privacy", "/privacy"],
      ["m9-unsubscribe", "/unsubscribe?token=preview-token-check"],
      ["m9-styleguide", "/styleguide"],
    ] as const) {
      await page.goto(url, { waitUntil: "load" });
      await captureAndVerify(page, slug);
    }

    expect(consoleErrors).toEqual([]);
  });

  test("complete E2E journey: signup -> upload -> confirm -> match -> export -> wrong/valid delete", async ({
    page,
  }) => {
    test.setTimeout(240000);
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (
        msg.type() === "error" &&
        !msg.text().includes("401 (Unauthorized)") &&
        !msg.text().includes("Failed to load resource: the server responded with a status of 401")
      ) {
        consoleErrors.push(msg.text());
      }
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    const testEmail = `hero.m9.${Date.now()}@example.edu`;
    const testPassword = "M9Password!2026";

    // 1. Signup with consent
    await page.goto("/signup", { waitUntil: "load" });
    await page.getByLabel(/Full name/i).fill("Aarav Sharma");
    await page.getByLabel(/Email/i).fill(testEmail);
    await page.getByLabel("Password", { exact: true }).fill(testPassword);
    await page.getByRole("checkbox").click();
    await page.getByRole("button", { name: /Create account/i }).click();
    await page.waitForURL("**/dashboard");

    // 2. Upload resume -> parse reveal -> confirm profile
    await page.goto("/onboarding", { waitUntil: "load" });
    await page.waitForFunction(() => {
      const el = document.querySelector("#resume-file-input");
      return Boolean(el && Object.keys(el).some((key) => key.startsWith("__reactProps")));
    });
    await page
      .getByLabel("Choose resume file")
      .setInputFiles(resolve(FIXTURES_DIR, "sample-resume.pdf"));
    await expect(page.getByRole("button", { name: /View parsing reveal/i })).toBeVisible({
      timeout: 30000,
    });
    await captureAndVerify(page, "m9-onboarding");

    await page.goto("/profile", { waitUntil: "load" });
    await page.getByRole("button", { name: /Confirm & activate/i }).click();
    await expect(page.getByText("Active · Confirmed")).toBeVisible({ timeout: 20000 });
    await captureAndVerify(page, "m9-profile");

    // 3. Configure preferences & refresh dashboard matches -> save one job
    await page.goto("/settings", { waitUntil: "load" });
    const cityInput = page.getByLabel(/Preferred cities/i);
    await cityInput.fill("Bengaluru");
    await cityInput.press("Enter");
    await page.getByLabel(/Graduation year/i).fill("2027");
    await page.getByRole("button", { name: /Save preferences/i }).click();
    await expect(page.getByText("Bengaluru")).toBeVisible({ timeout: 10000 });

    await page.goto("/dashboard", { waitUntil: "load" });
    await page.getByRole("button", { name: /Refresh matches/i }).click();
    await expect(page.getByRole("button", { name: /^Refresh matches$/i })).toBeEnabled({
      timeout: 30000,
    });
    await captureAndVerify(page, "m9-dashboard");

    const saveBtn = page.getByRole("button", { name: /^Save$/i }).first();
    await expect(saveBtn).toBeVisible({ timeout: 10000 });
    await saveBtn.click();
    await expect(page.getByRole("button", { name: /^Saved$/i }).first()).toBeVisible({
      timeout: 10000,
    });

    await page.goto("/saved", { waitUntil: "load" });
    await expect(page.getByRole("tab", { name: /^Saved \(1\)/i })).toBeVisible();
    await captureAndVerify(page, "m9-saved");

    await page.goto("/notifications", { waitUntil: "load" });
    await captureAndVerify(page, "m9-notifications");

    // 4. Settings: visual sweep + Download JSON export + wrong/valid DELETE /me
    await page.goto("/settings", { waitUntil: "load" });
    await captureAndVerify(page, "m9-settings");

    // Capture pre-delete session cookies and verify /api/v1/me is 200 before erasure
    const preDeleteCookies = await page.context().cookies();
    const preAccessCookie = preDeleteCookies.find((c) => c.name === "access_token");
    expect(preAccessCookie?.value).toBeTruthy();
    const meBefore = await page.request.get("/api/v1/me");
    expect(meBefore.status()).toBe(200);

    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: /Download my data/i }).click(),
    ]);
    expect(download.suggestedFilename()).toMatch(/^getswydd-export-\d{4}-\d{2}-\d{2}\.json$/);
    const dlPath = await download.path();
    expect(dlPath).toBeTruthy();
    if (dlPath) {
      const exported = JSON.parse(readFileSync(dlPath, "utf-8")) as {
        user: { email: string; password_hash?: string };
        resumes: Array<{ original_filename: string }>;
      };
      expect(exported.user.email).toBe(testEmail);
      expect(exported.user.password_hash).toBeUndefined();
      expect(exported.resumes.length).toBeGreaterThanOrEqual(1);
    }

    // Wrong password shows error & does NOT delete
    await page.getByRole("button", { name: /Delete my account/i }).click();
    await page.getByLabel(/Current password/i).fill("WrongPass!999");
    await page.getByLabel(/Confirmation text/i).fill("DELETE");
    await page.getByRole("button", { name: /Permanently delete account/i }).click();
    await expect(page.getByText(/Incorrect password/i)).toBeVisible({ timeout: 10000 });

    // Correct password + DELETE removes user, clears cookies, and invalidates old session (401)
    await page.getByLabel(/Current password/i).fill(testPassword);
    await page.getByRole("button", { name: /Permanently delete account/i }).click();
    await page.waitForURL("**/signup");

    // Browser session now has cleared cookies -> 401 on API and redirect to /login on /dashboard
    const meAfterBrowser = await page.request.get("/api/v1/me");
    expect(meAfterBrowser.status()).toBe(401);

    // Explicitly replaying the old pre-delete access_token cookie MUST also return 401
    if (preAccessCookie?.value) {
      const meWithOldCookie = await page.request.get("/api/v1/me", {
        headers: { Cookie: `access_token=${preAccessCookie.value}` },
      });
      expect(meWithOldCookie.status()).toBe(401);
    }

    await page.goto("/dashboard", { waitUntil: "load" });
    await page.waitForURL("**/login**");

    expect(consoleErrors).toEqual([]);
  });
});
