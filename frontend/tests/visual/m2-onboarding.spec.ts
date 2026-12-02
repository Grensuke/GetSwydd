import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { resolve } from "path";

const FIXTURES_DIR = resolve(__dirname, "../.fixtures");

const VIEWPORTS = [
  { name: "mobile", width: 375, height: 812 },
  { name: "tablet", width: 768, height: 1024 },
  { name: "desktop", width: 1280, height: 820 },
] as const;

async function captureVisualMatrix(page: Page, prefix: string) {
  for (const theme of ["light", "dark"] as const) {
    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.evaluate((t) => {
        window.localStorage.setItem("getswydd-theme", t);
        document.documentElement.classList.toggle("dark", t === "dark");
      }, theme);
      await page.waitForTimeout(200);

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
  await page.setViewportSize({ width: 1280, height: 820 });
  await page.evaluate(() => {
    window.localStorage.setItem("getswydd-theme", "light");
    document.documentElement.classList.remove("dark");
  });
}

test.describe("M2 resume upload, extraction, reactivation & visual gate", () => {
  test("upload PDF/DOCX, preserve active on failure, reactivate inactive duplicate, and pass visual QA", async ({
    page,
  }) => {
    test.setTimeout(180000);
    const errors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error" && !msg.text().includes("status of 409 (Conflict)")) {
        errors.push(msg.text());
      }
    });
    page.on("pageerror", (err) => errors.push(err.message));

    const testEmail = `hero.m2.${Date.now()}@example.edu`;
    await page.goto("/signup");
    await page.getByLabel(/Full name/i).fill("Aarav Sharma");
    await page.getByLabel(/Email/i).fill(testEmail);
    await page.getByLabel("Password", { exact: true }).fill("M2Password!2026");
    await page.getByRole("checkbox").click();
    await page.getByRole("button", { name: /Create account/i }).click();
    await page.waitForURL("**/dashboard");

    await page.goto("/onboarding", { waitUntil: "load" });
    await expect(page.getByText("No resume uploaded yet")).toBeVisible();

    // 0. Visual & Axe QA on empty /onboarding state
    await captureVisualMatrix(page, "onboarding-empty");

    // 1. Hold extraction polling in processing state to capture processing matrix deterministically
    let holdProcessing = true;
    await page.route("**/api/v1/resumes**", async (route) => {
      const req = route.request();
      if (holdProcessing && req.method() === "GET") {
        const res = await route.fetch();
        const body = await res.json();
        if (Array.isArray(body)) {
          await route.fulfill({
            response: res,
            json: body.map((item) => ({ ...item, status: "parsing", is_active: false })),
          });
          return;
        }
        await route.fulfill({
          response: res,
          json: { ...body, status: "parsing", is_active: false, extracted_text: null },
        });
        return;
      }
      await route.continue();
    });

    await page.locator("#resume-file-input").setInputFiles(resolve(FIXTURES_DIR, "linked-resume.pdf"));
    await expect(page.getByText(/Extracting text cleanly/i)).toBeVisible({ timeout: 15000 });
    await captureVisualMatrix(page, "onboarding-processing");

    // Release hold so real backend extracted state loads
    holdProcessing = false;
    await page.unroute("**/api/v1/resumes**");
    await expect(page.getByLabel("Extracted resume text preview")).toContainText("AARAV SHARMA", {
      timeout: 15000,
    });
    await expect(page.getByText(/Extracted hyperlinks/i)).toBeVisible({ timeout: 10000 });
    await expect(
      page.getByRole("link", { name: "https://github.com/aarav-sharma/kaveri-upi" }),
    ).toBeVisible();

    // 2. Capture responsive & light/dark screenshots + Axe check on populated parsed /onboarding
    await captureVisualMatrix(page, "onboarding");

    // 3. Encrypted PDF fails cleanly with friendly copy & Reference: RESUME_ENCRYPTED; capture failed matrix
    await page.locator("#resume-file-input").setInputFiles(resolve(FIXTURES_DIR, "encrypted-resume.pdf"));
    await expect(page.getByText("This PDF is password-protected", { exact: true })).toBeVisible({
      timeout: 15000,
    });
    await expect(page.getByText("Reference: RESUME_ENCRYPTED")).toBeVisible({ timeout: 15000 });
    await captureVisualMatrix(page, "onboarding-failed");

    // Re-uploading failed PDF must NOT offer Reactivate
    await page.locator("#resume-file-input").setInputFiles(resolve(FIXTURES_DIR, "encrypted-resume.pdf"));
    await expect(page.getByText(/Existing version found \(v2\)/i)).toBeVisible({ timeout: 10000 });
    await expect(page.getByRole("button", { name: /Reactivate/i })).toHaveCount(0);
    await page.getByRole("button", { name: "Dismiss" }).click();

    // 4. Upload valid DOCX -> becomes active v3
    await page.locator("#resume-file-input").setInputFiles(resolve(FIXTURES_DIR, "sample-resume.docx"));
    await expect(page.getByLabel("Extracted resume text preview")).toContainText("Priya Verma", {
      timeout: 15000,
    });

    // 5. Re-uploading v1 PDF triggers Reactivate v1 banner; capture duplicate-banner matrix then activate
    await page.locator("#resume-file-input").setInputFiles(resolve(FIXTURES_DIR, "linked-resume.pdf"));
    await expect(page.getByRole("button", { name: /Reactivate v1/i })).toBeVisible({ timeout: 10000 });
    await captureVisualMatrix(page, "onboarding-duplicate");
    await page.getByRole("button", { name: /Reactivate v1/i }).click();
    await expect(page.getByLabel("Extracted resume text preview")).toContainText("AARAV SHARMA", {
      timeout: 10000,
    });

    // 6. Verify Dashboard reflects active resume state
    await page.goto("/dashboard", { waitUntil: "load" });
    await expect(page.getByText("Active resume ready")).toBeVisible();
    await expect(page.getByText(/linked-resume\.pdf/)).toBeVisible();

    expect(errors).toEqual([]);
  });
});
