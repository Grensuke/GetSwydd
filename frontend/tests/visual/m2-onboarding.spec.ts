import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { resolve } from "path";

const FIXTURES_DIR = resolve(__dirname, "../.fixtures");

const VIEWPORTS = [
  { name: "mobile", width: 375, height: 812 },
  { name: "tablet", width: 768, height: 1024 },
  { name: "desktop", width: 1280, height: 820 },
] as const;

test.describe("M2 resume upload, extraction, reactivation & visual gate", () => {
  test("upload PDF/DOCX, preserve active on failure, reactivate inactive duplicate, and pass visual QA", async ({
    page,
  }) => {
    test.setTimeout(90000);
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

    // 1. Upload valid PDF fixture
    await page.locator("#resume-file-input").setInputFiles(resolve(FIXTURES_DIR, "sample-resume.pdf"));
    await expect(page.getByLabel("Extracted resume text preview")).toContainText("AARAV SHARMA", {
      timeout: 15000,
    });

    // 2. Capture responsive & light/dark screenshots + Axe check on populated /onboarding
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

        const axeResults = await new AxeBuilder({ page })
          .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
          .analyze();
        expect(axeResults.violations).toEqual([]);

        await page.screenshot({
          path: `test-results/onboarding-${theme}-${vp.name}-${vp.width}.png`,
          fullPage: false,
        });
      }
    }

    await page.setViewportSize({ width: 1280, height: 820 });
    await page.evaluate(() => {
      window.localStorage.setItem("getswydd-theme", "light");
      document.documentElement.classList.remove("dark");
    });

    // 3. Encrypted PDF fails cleanly with friendly error copy and Reference: RESUME_ENCRYPTED
    await page.locator("#resume-file-input").setInputFiles(resolve(FIXTURES_DIR, "encrypted-resume.pdf"));
    await expect(page.getByText("This PDF is password-protected")).toBeVisible({ timeout: 15000 });
    await expect(page.getByText("Reference: RESUME_ENCRYPTED")).toBeVisible({ timeout: 15000 });

    // 4. Upload valid DOCX -> becomes active v3
    await page.locator("#resume-file-input").setInputFiles(resolve(FIXTURES_DIR, "sample-resume.docx"));
    await expect(page.getByLabel("Extracted resume text preview")).toContainText("Priya Verma", {
      timeout: 15000,
    });

    // 5. Re-uploading v1 PDF triggers Reactivate v1 banner and activates it on click
    await page.locator("#resume-file-input").setInputFiles(resolve(FIXTURES_DIR, "sample-resume.pdf"));
    await expect(page.getByRole("button", { name: /Reactivate v1/i })).toBeVisible({ timeout: 10000 });
    await page.getByRole("button", { name: /Reactivate v1/i }).click();
    await expect(page.getByLabel("Extracted resume text preview")).toContainText("AARAV SHARMA", {
      timeout: 10000,
    });

    // 6. Verify Dashboard reflects active resume state
    await page.goto("/dashboard", { waitUntil: "load" });
    await expect(page.getByText("Active resume ready")).toBeVisible();
    await expect(page.getByText(/sample-resume\.pdf/)).toBeVisible();

    expect(errors).toEqual([]);
  });
});
