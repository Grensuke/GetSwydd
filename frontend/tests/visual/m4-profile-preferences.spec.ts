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

test.describe("M4 Profile review, onboarding reveal, preferences & visual QA gate", () => {
  test("end-to-end upload -> reveal -> evidence review -> confirm -> preferences + visual QA", async ({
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

    const testEmail = `hero.m4.${Date.now()}@example.edu`;
    await page.goto("/signup");
    await page.getByLabel(/Full name/i).fill("Rohan Kulkarni");
    await page.getByLabel(/Email/i).fill(testEmail);
    await page.getByLabel("Password", { exact: true }).fill("M4Password!2026");
    await page.getByRole("checkbox").click();
    await page.getByRole("button", { name: /Create account/i }).click();
    await page.waitForURL("**/dashboard");

    // 1. /profile empty state + visual QA
    await page.goto("/profile", { waitUntil: "load" });
    await expect(page.getByText("No structured profile yet")).toBeVisible();
    await captureAndVerify(page, "m4-profile-empty");

    // 2. Onboarding Step 1 -> upload PDF -> reveal Step 2
    await page.goto("/onboarding", { waitUntil: "load" });
    await page.waitForFunction(() => {
      const el = document.querySelector("#resume-file-input");
      return Boolean(el && Object.keys(el).some((key) => key.startsWith("__reactProps")));
    });
    const fileInput = page.getByLabel("Choose resume file");
    await fileInput.setInputFiles(resolve(FIXTURES_DIR, "sample-resume.pdf"));
    await expect(page.getByRole("button", { name: /View parsing reveal/i })).toBeVisible({
      timeout: 30000,
    });

    await page.getByRole("button", { name: /View parsing reveal/i }).click();
    await expect(page.getByText(/We found \d+ skills across/i)).toBeVisible();
    await captureAndVerify(page, "m4-onboarding-reveal");

    // 3. /profile two-pane review & evidence highlight + custom skill + confirm
    await page.goto("/profile", { waitUntil: "load" });
    await expect(page.getByText("Unconfirmed draft")).toBeVisible();

    const firstAccept = page.locator("button[aria-label^='Accept skill ']").first();
    await firstAccept.click();

    // Verify desktop evidence highlight mark renders cleanly
    await expect(page.getByTestId("evidence-highlight-mark")).toBeVisible();

    // Add custom unmapped skill & verify unsaved-changes guard on navigation link
    const skillInput = page.getByLabel("Add skill from taxonomy or custom");
    await skillInput.fill("pgvector");
    await skillInput.press("Enter");
    await expect(page.getByText("Unsaved changes")).toBeVisible();

    await captureAndVerify(page, "m4-profile-draft");

    // Verify unsaved-changes dialog blocks navigation until user stays
    await page.getByRole("link", { name: "Settings" }).click();
    await expect(page.getByText("Discard unsaved changes?")).toBeVisible();
    await page.getByRole("button", { name: /Keep editing/i }).click();
    await expect(page.getByText("Discard unsaved changes?")).not.toBeVisible();

    // Save draft then Confirm & activate
    await page.getByRole("button", { name: /Save draft/i }).click();
    await expect(page.getByText("Unsaved changes")).not.toBeVisible({ timeout: 10000 });

    await page.getByRole("button", { name: /Confirm & activate/i }).click();
    await expect(page.getByText("Active · Confirmed")).toBeVisible({ timeout: 15000 });

    // Edit confirmed v1 -> creates draft v2, then remove draft v2 from Versions modal while keeping v1 active
    await page.getByRole("tab", { name: /Summary & Roles/i }).click();
    await page.getByLabel("Professional summary").fill("Updated summary creating draft v2.");
    await page.getByRole("button", { name: /Save draft/i }).click();
    await expect(page.getByText("Unconfirmed draft")).toBeVisible({ timeout: 10000 });

    await page.getByRole("button", { name: /Versions \(2\)/i }).click();
    await expect(page.getByText("Profile version history")).toBeVisible();
    await expect(
      page.getByRole("button", { name: /Active profile v1 cannot be deleted/i }),
    ).toBeDisabled();
    await page.getByRole("button", { name: /Delete version v2/i }).click();
    await expect(page.getByText(/Delete profile version v2\?/i)).toBeVisible();
    await page.getByRole("button", { name: /^Delete v2$/i }).click();
    await expect(page.getByRole("button", { name: /Versions \(1\)/i })).toBeVisible({
      timeout: 10000,
    });
    await expect(page.getByText("Active · Confirmed")).toBeVisible();

    // 4. Settings & Preferences (city alias canonicalization + Remote guard + save)
    await page.goto("/settings", { waitUntil: "load" });
    await expect(page.getByText(/Job matching & digest preferences/i)).toBeVisible();

    const cityInput = page.getByLabel(/Preferred cities/i);
    await cityInput.fill("Remote");
    await cityInput.press("Enter");
    await expect(page.getByText(/Use the 'Open to remote' toggle/i)).toBeVisible();

    await cityInput.fill("Bangalore");
    await cityInput.press("Enter");
    await page.getByLabel(/Min monthly stipend/i).fill("25000");
    await page.getByLabel(/Graduation year/i).fill("2027");

    await page.getByRole("button", { name: /Save preferences/i }).click();
    await expect(page.getByText("Bengaluru")).toBeVisible({ timeout: 10000 });

    await captureAndVerify(page, "m4-settings");

    expect(consoleErrors).toEqual([]);
  });
});
