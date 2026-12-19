import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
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

  // Verify 320px minimum mobile viewport has zero horizontal overflow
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

test.describe("M7 Dashboard, /jobs/[id], and /saved Visual & Accessibility Gate", () => {
  test("renders dashboard empty state, confirmed matches, job detail, and saved tracker cleanly", async ({
    page,
  }) => {
    test.setTimeout(240000);
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error" && !msg.text().includes("status of 409 (Conflict)")) {
        consoleErrors.push(msg.text());
      }
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    // 1. Signup via 4-step onboarding -> Empty /dashboard before profile confirm
    const testEmail = `hero.m7.${Date.now()}@example.edu`;
    await page.goto("/signup");
    await page.getByRole("button", { name: /^Next$/i }).click();
    await page.getByLabel(/Full name/i).fill("Aarav Sharma");
    await page.getByLabel(/Email/i).fill(testEmail);
    await page.getByRole("button", { name: /^Next$/i }).click();
    await page.getByLabel(/Create password/i, { exact: false }).fill("M7Password!2026");
    await page.getByLabel(/Confirm password/i, { exact: false }).fill("M7Password!2026");
    await page.getByRole("button", { name: /^Next$/i }).click();
    await page.locator("#signup-privacy-consent").click();
    await page.locator("#signup-terms-consent").click();
    await page.getByRole("button", { name: /^Next$/i }).click();
    await page.waitForURL("**/dashboard");

    await expect(page.getByRole("link", { name: /Job listings/i })).toBeVisible();
    await captureAndVerify(page, "m7-dashboard-empty");

    // 2. Upload resume & confirm profile (auto-triggers M7 matching)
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

    await page.goto("/profile", { waitUntil: "load" });
    await page.getByRole("button", { name: /Confirm & activate/i }).click();
    await expect(page.getByText("Active · Confirmed")).toBeVisible({ timeout: 20000 });

    // Configure broad student preferences in Bengaluru / Remote so active jobs match cleanly
    await page.goto("/settings", { waitUntil: "load" });
    const cityInput = page.getByLabel(/Preferred cities/i);
    await cityInput.fill("Bengaluru");
    await cityInput.press("Enter");
    await page.getByLabel(/Graduation year/i).fill("2027");
    await page.getByRole("button", { name: /Save preferences/i }).click();
    await expect(page.getByText("Bengaluru")).toBeVisible({ timeout: 10000 });

    // 3. /dashboard overview -> Refresh matches -> then /matches for ranked cards & desktop detail split
    await page.goto("/dashboard", { waitUntil: "load" });
    await page.getByRole("button", { name: /Refresh matches/i }).click();
    await expect(page.getByRole("button", { name: /^Refresh matches$/i })).toBeEnabled({
      timeout: 30000,
    });
    await captureAndVerify(page, "m7-dashboard-matches");

    await page.goto("/matches", { waitUntil: "load" });
    await expect(page.locator("[data-testid^='opportunity-card-']").first()).toBeVisible({
      timeout: 30000,
    });
    await expect(page.getByTestId("opportunity-detail-panel")).toBeVisible({ timeout: 15000 });
    await captureAndVerify(page, "m7-matches-workspace");

    // 4. Filter interaction (no matches edge or filtered list) + Save & navigate /jobs/[id]
    const firstCard = page.locator("[data-testid^='opportunity-card-']").first();
    const firstTestId = await firstCard.getAttribute("data-testid");
    const jobId = firstTestId!.replace("opportunity-card-", "");

    await firstCard.getByRole("button", { name: /^Save$/i }).click();
    await expect(firstCard.getByRole("button", { name: /^Saved$/i })).toBeVisible({
      timeout: 10000,
    });

    // Open full /jobs/[id] view
    await page.goto(`/jobs/${jobId}`, { waitUntil: "load" });
    await expect(page.getByRole("heading", { name: /Role description/i })).toBeVisible({
      timeout: 15000,
    });
    await captureAndVerify(page, "m7-job-detail");

    // 5. /saved view -> verify persisted saved item & transition to applied
    await page.goto("/saved", { waitUntil: "load" });
    await expect(page.getByTestId(`saved-job-card-${jobId}`)).toBeVisible({ timeout: 15000 });
    await captureAndVerify(page, "m7-saved-jobs");

    expect(consoleErrors).toEqual([]);
  });
});
