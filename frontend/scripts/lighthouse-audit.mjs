import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { chromium } from "@playwright/test";

const BASE_URL = process.env.PLAYWRIGHT_BASE_URL || "http://127.0.0.1:3100";

function runLighthouseForUrl(url, outFile, chromePath, workDir, cookieHeader = null) {
  const args = [
    "--yes",
    "lighthouse@13.7.0",
    url,
    "--output=json",
    `--output-path=${outFile}`,
    `--chrome-path=${chromePath}`,
    "--chrome-flags=--headless=new --no-sandbox --disable-gpu",
    "--only-categories=performance,accessibility,best-practices",
    "--quiet",
  ];
  if (cookieHeader) {
    const hdrPath = join(workDir, "extra-headers.json");
    writeFileSync(hdrPath, JSON.stringify({ Cookie: cookieHeader }), "utf-8");
    args.push(`--extra-headers=${hdrPath}`);
  }
  const cmd = process.platform === "win32" ? "npx.cmd" : "npx";
  execFileSync(cmd, args, {
    stdio: "inherit",
    shell: process.platform === "win32",
  });

  const report = JSON.parse(readFileSync(outFile, "utf-8"));
  const cats = report.categories || {};
  const perf = Math.round((cats.performance?.score ?? 0) * 100);
  const a11y = Math.round((cats.accessibility?.score ?? 0) * 100);
  const bp = Math.round((cats["best-practices"]?.score ?? 0) * 100);
  const cls = Number(report.audits?.["cumulative-layout-shift"]?.numericValue ?? 0);
  const lcpMs = Math.round(report.audits?.["largest-contentful-paint"]?.numericValue ?? 0);
  return { perf, a11y, bp, cls, lcpMs };
}

async function createEphemeralSessionCookie() {
  const email = `lh.audit.${Date.now()}@example.edu`;
  const password = "LighthousePass!2026";
  const signupRes = await fetch(`${BASE_URL}/api/v1/auth/signup`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Requested-With": "GetSwydd",
    },
    body: JSON.stringify({
      email,
      password,
      full_name: "Lighthouse Auditor",
      consent_accepted: true,
    }),
  });
  if (!signupRes.ok) {
    throw new Error(`Signup for Lighthouse failed: ${signupRes.status}`);
  }
  const setCookies = signupRes.headers.getSetCookie ? signupRes.headers.getSetCookie() : [];
  const cookieHeader = setCookies
    .map((c) => c.split(";")[0])
    .filter(Boolean)
    .join("; ");
  return { email, password, cookieHeader };
}

async function cleanupEphemeralUser(cookieHeader, password) {
  await fetch(`${BASE_URL}/api/v1/me`, {
    method: "DELETE",
    headers: {
      "Content-Type": "application/json",
      "X-Requested-With": "GetSwydd",
      Cookie: cookieHeader,
    },
    body: JSON.stringify({ password, confirmation: "DELETE" }),
  });
}

async function main() {
  const chromePath = chromium.executablePath();
  const workDir = mkdtempSync(join(tmpdir(), "getswydd-lh-"));
  let session = null;
  let failed = false;

  try {
    session = await createEphemeralSessionCookie();
    const targets = [
      { label: "landing (/)", url: `${BASE_URL}/`, cookie: null },
      { label: "login (/login)", url: `${BASE_URL}/login`, cookie: null },
      {
        label: "dashboard (/dashboard)",
        url: `${BASE_URL}/dashboard`,
        cookie: session.cookieHeader || null,
      },
    ];

    for (let i = 0; i < targets.length; i += 1) {
      const target = targets[i];
      const metrics = runLighthouseForUrl(
        target.url,
        join(workDir, `report-${i}.json`),
        chromePath,
        workDir,
        target.cookie,
      );
      console.log(
        `[Lighthouse] ${target.label}: Perf=${metrics.perf}, A11y=${metrics.a11y}, BestPractices=${metrics.bp}, CLS=${metrics.cls.toFixed(4)}, LCP=${metrics.lcpMs}ms`,
      );
      if (metrics.perf < 90 || metrics.a11y < 95 || metrics.bp < 95 || metrics.cls >= 0.1) {
        console.error(
          `[Lighthouse] FAILED thresholds on ${target.label} (need Perf>=90, A11y>=95, BP>=95, CLS<0.1)`,
        );
        failed = true;
      }
    }
  } finally {
    if (session?.cookieHeader) {
      await cleanupEphemeralUser(session.cookieHeader, session.password).catch(() => {});
    }
    rmSync(workDir, { recursive: true, force: true });
  }

  if (failed) {
    process.exit(1);
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
