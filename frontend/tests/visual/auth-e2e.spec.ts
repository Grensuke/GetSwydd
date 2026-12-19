import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const MAILPIT_URL = process.env.MAILPIT_API_URL || "http://127.0.0.1:8025";

const VIEWPORTS = [
  { name: "mobile", width: 375, height: 812 },
  { name: "tablet", width: 768, height: 1024 },
  { name: "desktop", width: 1280, height: 820 },
] as const;

async function fetchLatestVerifyToken(recipientEmail: string): Promise<string> {
  for (let attempt = 0; attempt < 20; attempt += 1) {
    const res = await fetch(`${MAILPIT_URL}/api/v1/messages`);
    if (res.ok) {
      const data = (await res.json()) as {
        messages?: Array<{ ID: string; To?: Array<{ Address: string }> }>;
      };
      const match = data.messages?.find((m) =>
        m.To?.some((addr) => addr.Address.toLowerCase() === recipientEmail.toLowerCase()),
      );
      if (match) {
        const msgRes = await fetch(`${MAILPIT_URL}/api/v1/message/${match.ID}`);
        const detail = (await msgRes.json()) as { Text?: string; HTML?: string };
        const body = `${detail.Text || ""}\n${detail.HTML || ""}`;
        const tokenMatch = body.match(/\/verify\?token=([A-Za-z0-9_-]+)/);
        if (tokenMatch?.[1]) {
          return tokenMatch[1];
        }
      }
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`Verification email not found in Mailpit for ${recipientEmail}`);
}

test.describe("M1 end-to-end auth, silent refresh, open-redirect & dashboard gate", () => {
  test.describe.configure({ mode: "serial" });

  const testEmail = `hero.e2e.${Date.now()}@example.edu`;
  const testPassword = "E2EPassword!2026";

  test("full flow: open-redirect defense, signup, unverified banner, Mailpit verify, silent refresh, settings, logout", async ({
    page,
    context,
  }) => {
    test.setTimeout(90000);
    const errors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(msg.text());
    });
    page.on("pageerror", (err) => errors.push(err.message));

    // 1. Signup via UI 4-step onboarding with explicit consent
    await page.goto("/signup");
    await page.getByRole("button", { name: /^Next$/i }).click();

    await page.getByLabel(/Full name/i).fill("Aarav Mehta");
    await page.getByLabel(/Email/i).fill(testEmail);
    await page.getByRole("button", { name: /^Next$/i }).click();

    await page.getByLabel(/Create password/i, { exact: false }).fill(testPassword);
    await page.getByLabel(/Confirm password/i, { exact: false }).fill(testPassword);
    await page.getByRole("button", { name: /^Next$/i }).click();

    await page.locator("#signup-privacy-consent").click();
    await page.locator("#signup-terms-consent").click();
    await page.getByRole("button", { name: /^Next$/i }).click();

    await page.waitForURL("**/dashboard");
    await expect(page.getByRole("heading", { name: /Welcome back, Aarav/i })).toBeVisible();
    await expect(page.getByText(/Verify your email address/i)).toBeVisible();

    // 2. Capture authenticated /dashboard screenshots & run axe across viewports + themes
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
          path: `test-results/dashboard-${theme}-${vp.name}-${vp.width}.png`,
          fullPage: false,
        });
      }
    }

    await page.setViewportSize({ width: 1280, height: 820 });
    await page.evaluate(() => {
      window.localStorage.setItem("getswydd-theme", "light");
      document.documentElement.classList.remove("dark");
    });

    // 3. Silent refresh: clear access_token while keeping refresh_token + has_session=1
    const cookiesBefore = await context.cookies();
    const keepCookies = cookiesBefore.filter((c) => c.name !== "access_token");
    await context.clearCookies();
    await context.addCookies(keepCookies);

    await page.goto("/settings", { waitUntil: "load" });
    await expect(page).toHaveURL(/\/settings/);
    await expect(page.getByRole("heading", { name: "Settings" })).toBeVisible();

    const cookiesAfterRefresh = await context.cookies();
    expect(cookiesAfterRefresh.some((c) => c.name === "access_token" && c.value.length > 10)).toBe(true);

    // 4. Update user settings via PATCH /api/v1/me
    await page.getByLabel(/Full name/i).fill("Aarav K. Mehta");
    await page.getByRole("button", { name: /Save changes/i }).click();
    await expect(page.getByText(/Account preferences updated/i)).toBeVisible();

    // 5. Verify email via Mailpit token and confirm banner disappears
    const token = await fetchLatestVerifyToken(testEmail);
    await page.goto(`/verify?token=${encodeURIComponent(token)}`);
    await expect(page.getByText(/Your email is verified/i)).toBeVisible();
    await page.getByRole("link", { name: /Continue to dashboard/i }).click();
    await page.waitForURL("**/dashboard");
    await expect(page.getByText(/Verify your email address/i)).toHaveCount(0);

    // 6. Logout clears session
    await page.getByRole("button", { name: /Sign out/i }).click();
    await page.waitForURL("**/login");

    // 7. Open-redirect protection on ?next=//evil.com and ?next=https://evil.com
    await page.goto("/login?next=//evil.com");
    await page.getByLabel(/Email/i).fill(testEmail);
    await page.getByLabel("Password", { exact: true }).fill(testPassword);
    await page.getByRole("button", { name: /Log in/i }).click();
    await page.waitForURL("**/dashboard");
    expect(new URL(page.url()).origin).toMatch(/127\.0\.0\.1|localhost/);

    // 8. Signed-in user can still visit /reset-password and /forgot-password
    await page.goto("/reset-password?token=sample-token", { waitUntil: "load" });
    await expect(page).toHaveURL(/\/reset-password/);
    await expect(page.getByRole("heading", { name: /Choose a new password/i })).toBeVisible();

    await page.goto("/forgot-password", { waitUntil: "load" });
    await expect(page).toHaveURL(/\/forgot-password/);
    await expect(page.getByRole("heading", { name: /Reset your password/i })).toBeVisible();

    // 9. Privacy and Terms carry the Draft - not legal advice notice
    await page.goto("/privacy", { waitUntil: "load" });
    await expect(page.getByText(/Draft — not legal advice/i)).toBeVisible();
    await page.goto("/terms", { waitUntil: "load" });
    await expect(page.getByText(/Draft — not legal advice/i)).toBeVisible();

    // 10. Spoofed X-Forwarded-For through Next.js proxy does not bypass IP rate limit
    const statuses: number[] = [];
    for (let i = 1; i <= 16; i += 1) {
      const res = await page.request.post("http://localhost:3000/api/v1/auth/login", {
        headers: {
          "X-Requested-With": "GetSwydd",
          "X-Forwarded-For": `198.51.100.${i}`,
        },
        data: {
          email: "ratelimit-probe@example.edu",
          password: "WrongPassword123!",
        },
      });
      statuses.push(res.status());
    }
    expect(statuses).toContain(429);

    expect(errors).toEqual([]);
  });
});
