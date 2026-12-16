import fs from "node:fs";
import path from "node:path";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fakeBrowser } from "wxt/testing/fake-browser";

import { PopupApp, type ActiveTabSnapshot } from "@/entrypoints/popup/PopupApp";
import {
  extractFromDocument,
  MAX_CAPTURE_CHARS,
  normalizeCapturedText,
} from "@/lib/dom-extract";
import { inspectTabUrl } from "@/lib/policy";
import { resolveApiBaseUrl, resolveAppBaseUrl, validateProdHttpsOrigin } from "@/lib/server-url";
import { saveExtensionConnection } from "@/lib/storage";
import {
  validateExtensionAllowedOrigins,
  validateProdOriginValue,
} from "../scripts/verify-prod-config.mjs";

describe("P2-M3 Server URL Lock & Origin Validation", () => {
  it("allows only localhost/127.0.0.1 in dev builds and locks production builds to build-time origin", () => {
    expect(resolveApiBaseUrl(undefined, { buildTarget: "local-dev" })).toEqual({
      ok: true,
      url: "http://localhost:8000",
      locked: false,
    });
    expect(resolveApiBaseUrl("http://127.0.0.1:8010/", { buildTarget: "local-dev" })).toEqual({
      ok: true,
      url: "http://127.0.0.1:8010",
      locked: false,
    });

    // Reject arbitrary https or LAN hosts even in dev builds.
    for (const bad of [
      "https://evil.example",
      "https://getswydd.example.com",
      "http://192.168.1.5:8000",
      "http://user:pass@localhost:8000",
      "javascript:alert(1)",
    ]) {
      expect(resolveApiBaseUrl(bad, { buildTarget: "local-dev" }).ok).toBe(false);
    }

    // Production builds lock API URL at build time and ignore/refuse runtime overrides.
    const prodEnv = {
      buildTarget: "production",
      prodApiUrl: "https://api.getswydd.example/v1",
      prodAppUrl: "https://getswydd.example",
    };
    expect(resolveApiBaseUrl(undefined, prodEnv)).toEqual({
      ok: true,
      url: "https://api.getswydd.example",
      locked: true,
    });
    expect(resolveApiBaseUrl("http://localhost:8000", prodEnv).ok).toBe(false);
    expect(resolveApiBaseUrl("https://evil.example", prodEnv).ok).toBe(false);
    expect(resolveAppBaseUrl("https://api.getswydd.example", prodEnv)).toBe(
      "https://getswydd.example",
    );
  });

  it("hides editable server URL input in production builds", async () => {
    fakeBrowser.reset();
    render(
      <PopupApp
        buildEnv={{
          buildTarget: "production",
          prodApiUrl: "https://api.getswydd.example",
          prodAppUrl: "https://getswydd.example",
        }}
        loadActiveTab={async () => ({
          tabId: 1,
          url: "https://unstop.com/internships/backend-1",
          scanLocally: async () =>
            normalizeCapturedText("x".repeat(120), "Backend Intern", "page"),
        })}
      />,
    );

    await waitFor(() => {
      expect(screen.getByTestId("connect-view")).toBeInTheDocument();
    });
    expect(screen.queryByLabelText(/Local dev API URL/i)).toBeNull();
    expect(screen.getByText("https://api.getswydd.example")).toBeInTheDocument();
  });
});

describe("P2-M3 DOM Extractor, Platform Policy & Bundle Checks", () => {
  it("prefers non-trivial selection, falls back to main container, and caps at 15,000 chars", () => {
    document.body.innerHTML = `
      <nav>Navigation noise ignored</nav>
      <main>Backend Engineering Intern at Acme Labs Bengaluru. Build Python FastAPI APIs and PostgreSQL schemas for 2027 BTech batch students.</main>
      <footer>Copyright noise</footer>
    `;
    const mainScan = extractFromDocument(document, "");
    expect(mainScan.captureMode).toBe("page");
    expect(mainScan.text).toContain("Backend Engineering Intern");
    expect(mainScan.text).not.toContain("Navigation noise ignored");

    const selScan = extractFromDocument(
      document,
      "Selected Python FastAPI internship snippet >= 20 chars",
    );
    expect(selScan.captureMode).toBe("selection");
    expect(selScan.text).toContain("Selected Python FastAPI");

    const longScan = normalizeCapturedText("A".repeat(20_000), "Huge JD", "page");
    expect(longScan.charCount).toBe(MAX_CAPTURE_CHARS);
    expect(longScan.truncated).toBe(true);
  });

  it("blocks refused platforms locally and derives Source: Unstop cleanly", () => {
    for (const blocked of [
      "https://internshala.com/internship/detail/sde-1",
      "https://www.naukri.com/job-listings-123",
      "https://www.linkedin.com/jobs/view/999",
      "chrome://extensions",
    ]) {
      expect(inspectTabUrl(blocked).allowed).toBe(false);
    }

    const unstop = inspectTabUrl("https://unstop.com/internships/backend-42");
    expect(unstop.allowed).toBe(true);
    expect(unstop.domain).toBe("unstop.com");
    expect(unstop.sourceLabel).toBe("Source: Unstop");
  });

  it("built chrome-mv3 manifest & bundle have minimal permissions and zero listing-site fetch calls", () => {
    const outDir = path.resolve(__dirname, "../.output/chrome-mv3");
    if (!fs.existsSync(outDir)) {
      return;
    }
    const manifest = JSON.parse(fs.readFileSync(path.join(outDir, "manifest.json"), "utf8")) as {
      permissions?: string[];
      host_permissions?: string[];
      content_scripts?: unknown[];
      key?: string;
      content_security_policy?: { extension_pages?: string };
    };
    expect(manifest.permissions).toEqual(["activeTab", "scripting", "storage"]);
    expect(manifest.host_permissions).toBeUndefined();
    expect(manifest.content_scripts).toBeUndefined();
    expect(manifest.key).toBeTruthy();
    expect(manifest.content_security_policy?.extension_pages).not.toContain("unsafe-eval");

    const files = fs.readdirSync(outDir, { recursive: true }) as string[];
    const jsFiles = files.filter((f) => f.endsWith(".js"));
    expect(jsFiles.length).toBeGreaterThan(0);
    for (const rel of jsFiles) {
      const code = fs.readFileSync(path.join(outDir, rel), "utf8");
      expect(code).not.toContain("eval(");
      expect(code).not.toContain("api/v2/public");
      expect(code).not.toContain("https://unstop.com");
      expect(code).not.toContain("https://internshala.com");
      expect(code).not.toContain("https://naukri.com");
      expect(code).not.toContain("https://www.linkedin.com");
    }
  });
});

describe("P2-M3 Popup Two-Step Explicit Scan, No Bookmark Toggle & Error States", () => {
  const fetchMock = vi.fn();

  beforeEach(async () => {
    fakeBrowser.reset();
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
    await saveExtensionConnection({
      apiBaseUrl: "http://localhost:8000",
      appBaseUrl: "http://localhost:3000",
      token: "gsw_ext_testtoken_1234567890",
      tokenPrefix: "gsw_ext_testtoke",
      userDisplayName: "Hero Student",
      scopes: ["capture:write", "apply:read", "apply:confirm"],
    });
  });

  function makeTab(url: string, text: string): ActiveTabSnapshot {
    return {
      tabId: 7,
      url,
      scanLocally: async () => normalizeCapturedText(text, "Unstop Listing", "page"),
    };
  }

  it("performs ZERO network calls on Scan this page and sends ONLY on Send for preview", async () => {
    const postingText =
      "Distributed Backend Intern at RiverMesh Labs Bengaluru. Stipend Rs 35,000/month. Skills: Python, FastAPI, PostgreSQL. <script>window.__extXss=1</script>";

    fetchMock
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            title: "Distributed Backend Intern",
            company: "RiverMesh Labs",
            location: "Bengaluru",
            location_raw: "Bengaluru",
            is_remote: false,
            opportunity_type: "internship",
            apply_url: "https://unstop.com/internships/rivermesh-456",
            source_label: "Source: Unstop",
            description_text: postingText,
            deadline: "2026-12-28",
            deadline_source: "llm_extracted",
            stipend_min: 35000,
            stipend_max: 35000,
            salary_min: null,
            salary_max: null,
            currency: "INR",
            compensation_period: "monthly",
            required_skills: ["Python", "FastAPI", "PostgreSQL"],
            preferred_skills: [],
            min_grad_year: 2027,
            max_grad_year: 2027,
            min_experience_years: 0,
            used_llm: true,
            llm_fallback_reason: null,
            duplicate_match: null,
            preview_remaining_today: 29,
            captures_remaining_today: 10,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            job_id: "88888888-8888-4888-8888-888888888888",
            title: "Distributed Backend Intern",
            company: "RiverMesh Labs",
            source_label: "Source: Unstop",
            visibility: "private",
            origin: "user_capture",
            matched_immediately: true,
            saved_to_tracker: false,
            already_existed: false,
            duplicate_kind: null,
            message: "Added privately to your GetSwydd workspace.",
            captures_remaining_today: 9,
          }),
          { status: 201, headers: { "Content-Type": "application/json" } },
        ),
      );

    const { container } = render(
      <PopupApp
        buildEnv={{ buildTarget: "local-dev" }}
        loadActiveTab={async () =>
          makeTab("https://unstop.com/internships/rivermesh-456", postingText)
        }
      />,
    );

    await waitFor(() => {
      expect(screen.getByTestId("scan-step-view")).toBeInTheDocument();
    });
    expect(screen.getByTestId("active-domain-badge")).toHaveTextContent("unstop.com");

    // Step A: Click "Scan this page" -> strictly local DOM inspection, ZERO network requests.
    fireEvent.click(screen.getByRole("button", { name: /Scan this page/i }));

    await waitFor(() => {
      expect(screen.getByTestId("local-scan-summary")).toBeInTheDocument();
    });
    expect(fetchMock).toHaveBeenCalledTimes(0);
    expect(screen.getByTestId("scan-char-count")).toHaveTextContent(`${postingText.length}`);
    expect(screen.getByTestId("scan-excerpt")).toHaveTextContent("<script>window.__extXss=1</script>");
    expect(container.querySelector("script")).toBeNull();

    // Step B: Click "Send for preview" -> sends POST /api/v1/extension/captures/preview.
    fireEvent.click(screen.getByRole("button", { name: /Send for preview/i }));

    await waitFor(() => {
      expect(screen.getByTestId("edit-preview-view")).toBeInTheDocument();
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [previewUrl, previewInit] = fetchMock.mock.calls[0]!;
    expect(previewUrl).toBe("http://localhost:8000/api/v1/extension/captures/preview");
    expect((previewInit as RequestInit).credentials).toBe("omit");
    expect((previewInit as RequestInit).headers).toMatchObject({
      Authorization: "Bearer gsw_ext_testtoken_1234567890",
      "X-Requested-With": "GetSwydd",
    });

    // No bookmark toggle in P2-M3 scope.
    expect(screen.queryByText(/Bookmark in Saved/i)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /Save to GetSwydd/i }));
    await waitFor(() => {
      expect(screen.getByTestId("saved-success-view")).toBeInTheDocument();
    });
    expect(screen.queryByTestId("ext-filter-rejection-banner")).toBeNull();
    expect(screen.getByRole("link", { name: /Open in GetSwydd/i })).toHaveAttribute(
      "href",
      "http://localhost:3000/jobs/88888888-8888-4888-8888-888888888888",
    );
  });

  it("displays friendly filter rejection notice with preferences link on unmatched capture", async () => {
    const postingText =
      "Low Stipend Intern at SmallOrg Bengaluru. Python FastAPI PostgreSQL stipend Rs 5,000/month for 2027 batch.";
    fetchMock
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            title: "Low Stipend Intern",
            company: "SmallOrg",
            location: "Bengaluru",
            location_raw: "Bengaluru",
            is_remote: false,
            opportunity_type: "internship",
            apply_url: "https://unstop.com/internships/smallorg-1",
            source_label: "Source: Unstop",
            description_text: postingText,
            deadline: null,
            deadline_source: "none",
            stipend_min: 5000,
            stipend_max: 5000,
            salary_min: null,
            salary_max: null,
            currency: "INR",
            compensation_period: "monthly",
            required_skills: ["Python", "FastAPI", "PostgreSQL"],
            preferred_skills: [],
            min_grad_year: 2027,
            max_grad_year: 2027,
            min_experience_years: 0,
            used_llm: true,
            llm_fallback_reason: null,
            duplicate_match: null,
            preview_remaining_today: 29,
            captures_remaining_today: 10,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            job_id: "44444444-4444-4444-8444-444444444444",
            title: "Low Stipend Intern",
            company: "SmallOrg",
            source_label: "Source: Unstop",
            visibility: "private",
            origin: "user_capture",
            matched_immediately: false,
            filter_rejection_reason: "stipend_below_min",
            filter_rejection_message:
              "Filtered out because the stipend is below your minimum INR preference.",
            saved_to_tracker: false,
            already_existed: false,
            duplicate_kind: null,
            message: "Added privately to your GetSwydd workspace.",
            captures_remaining_today: 9,
          }),
          { status: 201, headers: { "Content-Type": "application/json" } },
        ),
      );

    render(
      <PopupApp
        buildEnv={{ buildTarget: "local-dev" }}
        loadActiveTab={async () => makeTab("https://unstop.com/internships/smallorg-1", postingText)}
      />,
    );

    await waitFor(() => {
      expect(screen.getByTestId("scan-step-view")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /Scan this page/i }));
    await waitFor(() => {
      expect(screen.getByTestId("local-scan-summary")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /Send for preview/i }));
    await waitFor(() => {
      expect(screen.getByTestId("edit-preview-view")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /Save to GetSwydd/i }));

    await waitFor(() => {
      expect(screen.getByTestId("ext-filter-rejection-banner")).toBeInTheDocument();
    });
    expect(screen.getByTestId("ext-filter-rejection-banner")).toHaveTextContent(
      "Filtered out because the stipend is below your minimum INR preference.",
    );
    expect(screen.getByRole("link", { name: /Update preferences/i })).toHaveAttribute(
      "href",
      "http://localhost:3000/settings",
    );
  });

  it("handles 429 quota limits and 401 token revocation cleanly", async () => {
    const postingText =
      "Backend Developer Intern at TestOrg Pune. Build Python FastAPI APIs and SQL services for 2027 batch.";
    fetchMock
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            error: {
              code: "RATE_LIMIT_EXCEEDED",
              message: "Daily preview limit of 30 reached.",
            },
          }),
          { status: 429, headers: { "Content-Type": "application/json" } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            error: {
              code: "EXTENSION_TOKEN_REVOKED",
              message: "This extension token has been revoked.",
            },
          }),
          { status: 401, headers: { "Content-Type": "application/json" } },
        ),
      );

    render(
      <PopupApp
        buildEnv={{ buildTarget: "local-dev" }}
        loadActiveTab={async () => makeTab("https://unstop.com/jobs/pune-1", postingText)}
      />,
    );

    await waitFor(() => {
      expect(screen.getByTestId("scan-step-view")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Scan this page/i }));
    await waitFor(() => {
      expect(screen.getByTestId("local-scan-summary")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Send for preview/i }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/Daily preview limit of 30/i);
    });

    // Retry returns 401 revoked -> clears storage and returns user to Connect view cleanly.
    fireEvent.click(screen.getByRole("button", { name: /Send for preview/i }));
    await waitFor(() => {
      expect(screen.getByTestId("connect-view")).toBeInTheDocument();
    });
    expect(screen.getByRole("alert")).toHaveTextContent(/revoked/i);
  });
});

describe("P2-M7 Pairing Flow & Prod Origin Config Guard", () => {
  it("exchanges an 8-character pairing code without session cookies and keeps manual paste toggle", async () => {
    cleanup();
    fakeBrowser.reset();
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            token: {
              id: "11111111-1111-4111-8111-111111111111",
              name: "Paired Browser",
              token_prefix: "gsw_ext_pair",
              scopes: ["capture:write"],
              expires_at: "2026-12-30T10:00:00Z",
            },
            raw_token: "gsw_ext_paired_token_secret_value",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            connected: true,
            user_display_name: "Hero Student",
            scopes: ["capture:write"],
            token_prefix: "gsw_ext_pair",
            expires_at: "2026-12-30T10:00:00Z",
            preview_remaining_today: 30,
            captures_remaining_today: 10,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );

    render(
      <PopupApp
        buildEnv={{ buildTarget: "local-dev" }}
        loadActiveTab={async () => ({
          tabId: 1,
          url: "https://unstop.com/internships/pair-test-1",
          scanLocally: async () => normalizeCapturedText("x".repeat(120), "Pair Test", "page"),
        })}
      />,
    );

    await waitFor(() => {
      expect(screen.getByTestId("pairing-code-input")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("toggle-connect-mode"));
    expect(screen.getByLabelText(/Extension token/i)).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("toggle-connect-mode"));

    fireEvent.change(screen.getByTestId("pairing-code-input"), {
      target: { value: "ABCD-EF23" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Connect extension/i }));

    await waitFor(() => {
      expect(screen.getByTestId("scan-step-view")).toBeInTheDocument();
    });
    expect(fetchSpy).toHaveBeenCalledTimes(2);
    expect(fetchSpy.mock.calls[0]?.[0]).toBe("http://localhost:8000/api/v1/extension/pair/exchange");
  });

  it("enforces https, rejects localhost and wildcards in production build config", () => {
    expect(validateProdHttpsOrigin("https://localhost:8000")).toBeNull();
    expect(validateProdHttpsOrigin("https://*.example.com")).toBeNull();
    expect(validateProdHttpsOrigin("https://api.example.com")).toBe("https://api.example.com");

    expect(validateProdOriginValue("VITE_GETSWYDD_API_URL", "https://api.example.com")).toBe(
      "https://api.example.com",
    );
    expect(() => validateProdOriginValue("VITE_GETSWYDD_API_URL", "http://app.example.com")).toThrow();
    expect(() => validateProdOriginValue("VITE_GETSWYDD_API_URL", "https://localhost:8000")).toThrow();
    expect(() => validateProdOriginValue("VITE_GETSWYDD_API_URL", "https://*.example.com")).toThrow();

    expect(
      validateExtensionAllowedOrigins("chrome-extension://lihlbakgodeimfinabijgafiidaiafgl"),
    ).toEqual(["chrome-extension://lihlbakgodeimfinabijgafiidaiafgl"]);
    expect(() => validateExtensionAllowedOrigins("chrome-extension://*")).toThrow();
    expect(() => validateExtensionAllowedOrigins("https://app.example.com")).toThrow();
  });
});
