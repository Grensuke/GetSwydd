import fs from "node:fs";
import path from "node:path";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeBrowser } from "wxt/testing/fake-browser";

import { PopupApp, type ActiveTabSnapshot } from "@/entrypoints/popup/PopupApp";
import { normalizeCapturedText } from "@/lib/dom-extract";
import {
  matchFieldsDeterministically,
  mergeSemanticSuggestions,
  type ApplyKitPayloadData,
} from "@/lib/field-matcher";
import {
  detectFormFieldsSelfContained,
  writeFormFieldsSelfContained,
} from "@/lib/form-dom";
import { inspectAutofillTarget } from "@/lib/policy";
import { saveExtensionConnection } from "@/lib/storage";

const FIXTURES_DIR = path.resolve(__dirname, "../../backend/tests/fixtures/autofill_forms");

const SAMPLE_PAYLOAD: ApplyKitPayloadData = {
  site_family: "greenhouse",
  normalized_host: "boards.greenhouse.io",
  full_name: "Hero Sharma",
  first_name: "Hero",
  last_name: "Sharma",
  email: "hero.student@iitb.ac.in",
  education_summary: "B.Tech CSE, IIT Bombay, 2027",
  skills_summary: "Python, TypeScript, FastAPI, PostgreSQL",
  city: "Bengaluru",
  postal_code: "560038",
  work_authorization: "india_authorized",
  work_authorization_note: "Indian citizen; no visa sponsorship required.",
  notice_period_days: 0,
  earliest_join_date: "2026-06-01",
  willing_to_relocate: true,
  cgpa_scale_10: "8.92",
  linkedin_url: "https://linkedin.com/in/hero-sharma",
  github_url: "https://github.com/hero-sharma",
  portfolio_url: "https://hero.dev",
  phone: "+919876543210",
  mailing_address: "42 Indiranagar Hostel Block B",
  custom_answers: [
    {
      id: "qa-why",
      question_hash: "hash_why_01",
      question_label: "Why do you want to join our engineering team?",
      answer_text: "I love building reliable distributed backend systems.",
      last_confirmed_at: "2026-12-01T00:00:00Z",
    },
    {
      id: "qa-project",
      question_hash: "hash_proj_02",
      question_label: "Describe a challenging backend or distributed project you shipped",
      answer_text: "Built async FastAPI matcher with pgvector.",
      last_confirmed_at: "2026-12-01T00:00:00Z",
    },
  ],
  sensitive_included: true,
  required_consent_version: "v3-apply-kit-2026-12",
  undecipherable_fields: [],
};

describe("P2-M5 Extension Host Policy & Minimal Permissions", () => {
  it("restricts Scan & Fill to Greenhouse (direct + embedded), Lever, and Unstop only", () => {
    expect(inspectAutofillTarget("https://boards.greenhouse.io/acme/jobs/123", [], false)).toMatchObject({
      supported: true,
      siteFamily: "greenhouse",
      isEmbeddedGreenhouse: false,
    });
    expect(inspectAutofillTarget("https://job-boards.eu.greenhouse.io/acme/jobs/9", [], false)).toMatchObject({
      supported: true,
      siteFamily: "greenhouse",
    });
    expect(inspectAutofillTarget("https://jobs.lever.co/acme/abc", [], false)).toMatchObject({
      supported: true,
      siteFamily: "lever",
    });
    expect(inspectAutofillTarget("https://unstop.com/internships/role-1", [], false)).toMatchObject({
      supported: true,
      siteFamily: "unstop",
    });
    // Verified embedded Greenhouse iframe on employer page
    expect(
      inspectAutofillTarget(
        "https://careers.acme-india.example/apply",
        ["https://boards.greenhouse.io"],
        false,
      ),
    ).toMatchObject({
      supported: true,
      siteFamily: "greenhouse",
      isEmbeddedGreenhouse: true,
    });

    // Generic HTTPS without embedded Greenhouse is denied
    expect(inspectAutofillTarget("https://careers.randomcompany.com/apply", [], false).supported).toBe(false);
    // Refused scraped platforms denied even with frames
    expect(inspectAutofillTarget("https://www.linkedin.com/jobs/view/1", ["https://boards.greenhouse.io"], false).supported).toBe(false);
    expect(inspectAutofillTarget("https://www.naukri.com/job-listings-1", [], false).supported).toBe(false);
    expect(inspectAutofillTarget("https://internshala.com/internship/detail/1", [], false).supported).toBe(false);
    // Localhost allowed in dev, blocked in production
    expect(inspectAutofillTarget("http://127.0.0.1:4173/gh.html", [], true).supported).toBe(true);
    expect(inspectAutofillTarget("http://127.0.0.1:4173/gh.html", [], false).supported).toBe(false);
  });

  it("built chrome-mv3 bundle preserves activeTab+scripting+storage only and extension source never submits forms", () => {
    const outDir = path.resolve(__dirname, "../.output/chrome-mv3");
    if (fs.existsSync(outDir)) {
      const manifest = JSON.parse(fs.readFileSync(path.join(outDir, "manifest.json"), "utf8")) as {
        permissions?: string[];
        host_permissions?: string[];
        content_scripts?: unknown[];
      };
      expect(manifest.permissions).toEqual(["activeTab", "scripting", "storage"]);
      expect(manifest.host_permissions).toBeUndefined();
      expect(manifest.content_scripts).toBeUndefined();

      const files = fs.readdirSync(outDir, { recursive: true }) as string[];
      for (const rel of files.filter((f) => f.endsWith(".js"))) {
        const code = fs.readFileSync(path.join(outDir, rel), "utf8");
        expect(code).not.toContain("api/v2/public");
      }
    }

    const srcDir = path.resolve(__dirname, "../src");
    const srcFiles = fs.readdirSync(srcDir, { recursive: true }) as string[];
    for (const rel of srcFiles.filter((f) => /\.(ts|tsx)$/.test(f))) {
      const code = fs.readFileSync(path.join(srcDir, rel), "utf8");
      expect(code).not.toMatch(/\.submit\s*\(/);
      expect(code).not.toMatch(/\.requestSubmit\s*\(/);
    }
  });
});

describe("P2-M5 Form DOM Scanner, Safe Writer & 34 HTML Fixtures", () => {
  afterEach(() => {
    document.body.innerHTML = "";
  });

  it("writes only explicitly approved controls, dispatches events, and NEVER submits forms", () => {
    document.body.innerHTML = `
      <form id="app_form">
        <label for="fn">First Name</label>
        <input id="fn" name="first_name" type="text" />
        <label for="ro">Readonly Code</label>
        <input id="ro" name="code" type="text" readonly />
        <button id="submit_btn" type="submit">Submit</button>
      </form>
    `;
    const form = document.getElementById("app_form") as HTMLFormElement;
    const submitSpy = vi.fn((e: Event) => e.preventDefault());
    form.addEventListener("submit", submitSpy);
    const submitBtn = document.getElementById("submit_btn") as HTMLButtonElement;
    const btnClickSpy = vi.fn();
    submitBtn.addEventListener("click", btnClickSpy);

    const scan = detectFormFieldsSelfContained();
    expect(scan.fields.map((f) => f.domId)).toEqual(["fn"]);
    const fnFid = scan.fields[0]!.fieldId;

    const fnInput = document.getElementById("fn") as HTMLInputElement;
    const events: string[] = [];
    fnInput.addEventListener("input", () => events.push("input"));
    fnInput.addEventListener("change", () => events.push("change"));

    const summary = writeFormFieldsSelfContained([
      { fieldId: fnFid, value: "Hero" },
      { fieldId: "ro", value: "SHOULD_SKIP" },
    ]);
    expect(summary.filledIds).toEqual([fnFid]);
    expect(summary.skippedIds).toEqual(["ro"]);
    expect(fnInput.value).toBe("Hero");
    expect(events).toEqual(["input", "change"]);
    expect((document.getElementById("ro") as HTMLInputElement).value).toBe("");
    expect(submitSpy).not.toHaveBeenCalled();
    expect(btnClickSpy).not.toHaveBeenCalled();
  });

  it("evaluates JS detectFormFieldsSelfContained + matchFieldsDeterministically across all 34 HTML fixtures", () => {
    const manifest = JSON.parse(
      fs.readFileSync(path.join(FIXTURES_DIR, "manifest.json"), "utf8"),
    ) as Array<{
      file: string;
      site_family: "greenhouse" | "lever" | "unstop";
      expected_fields: Array<{ id: string; det: string | null; status?: string; review: boolean }>;
    }>;
    expect(manifest.length).toBe(34);

    for (const item of manifest) {
      const html = fs.readFileSync(path.join(FIXTURES_DIR, item.file), "utf8");
      const bodyMatch = html.match(/<body[^>]*>([\s\S]*?)<\/body>/i);
      document.body.innerHTML = bodyMatch ? bodyMatch[1]! : html;

      const scan = detectFormFieldsSelfContained();
      const mapped = matchFieldsDeterministically(scan.fields, item.site_family, SAMPLE_PAYLOAD);
      const byDomId = new Map(mapped.map((m) => [m.field.domId, m]));

      for (const exp of item.expected_fields) {
        const hit = byDomId.get(exp.id);
        expect(hit, `Missing ${exp.id} in ${item.file}`).toBeDefined();
        expect(hit?.suggestedKey, `Key mismatch in ${item.file}#${exp.id}`).toBe(exp.det);
        if (exp.status && exp.det === null) {
          expect(hit?.status, `Status mismatch in ${item.file}#${exp.id}`).toBe(exp.status);
        }
        if (exp.review && hit?.status === "matched") {
          expect(hit.approved).toBe(false);
          expect(hit.requiresReview).toBe(true);
        }
      }
    }
  });

  it("forces mandatory review & unapproved default on ALL AI suggestions even if backend sent requires_review=false", () => {
    document.body.innerHTML = `<form><label for="q_repo">Coding profile link</label><input id="q_repo" type="url" /></form>`;
    const scan = detectFormFieldsSelfContained();
    const fid = scan.fields[0]!.fieldId;
    const det = matchFieldsDeterministically(scan.fields, "greenhouse", SAMPLE_PAYLOAD);
    expect(det[0]?.status).toBe("unmatched");

    const merged = mergeSemanticSuggestions(
      det,
      [
        {
          field_id: fid,
          suggested_key: "github_url",
          status: "matched",
          match_source: "ai_semantic",
          confidence: 0.91,
          explanation: "Prompt requests coding repository profile URL.",
          requires_review: false, // Even if spoofed false, client forces true + approved=false!
          is_sensitive: false,
          is_high_risk: false,
        },
      ],
      SAMPLE_PAYLOAD,
    );

    expect(merged[0]?.suggestedKey).toBe("github_url");
    expect(merged[0]?.requiresReview).toBe(true);
    expect(merged[0]?.approved).toBe(false);
  });
});

describe("P2-M5 Popup UI Mandatory Approval, Storage Hygiene, Scope & Job-Exists Gate", () => {
  const fetchMock = vi.fn();

  afterEach(() => {
    cleanup();
    document.body.innerHTML = "";
  });

  beforeEach(() => {
    fakeBrowser.reset();
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  it("blocks Apply Kit tab scan when connected token lacks apply:read scope", async () => {
    await saveExtensionConnection({
      apiBaseUrl: "http://localhost:8000",
      appBaseUrl: "http://localhost:3000",
      token: "gsw_ext_caponly_1234567890",
      tokenPrefix: "gsw_ext_caponly_",
      userDisplayName: "Hero",
      scopes: ["capture:write"],
    });

    render(
      <PopupApp
        buildEnv={{ buildTarget: "local-dev" }}
        loadActiveTab={async () => ({
          tabId: 1,
          url: "https://boards.greenhouse.io/acme/jobs/1",
          scanLocally: async () => normalizeCapturedText("JD " + "x".repeat(90), "SDE", "page"),
        })}
      />,
    );

    await waitFor(() => expect(screen.getByTestId("mode-tab-autofill")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("mode-tab-autofill"));
    expect(screen.getByTestId("missing-apply-scope-banner")).toBeInTheDocument();
    expect(screen.queryByTestId("scan-form-fields-btn")).toBeNull();
  });

  it("requires explicit AI approval before fill, never saves PII to storage, and requires saved job before confirm", async () => {
    await saveExtensionConnection({
      apiBaseUrl: "http://localhost:8000",
      appBaseUrl: "http://localhost:3000",
      token: "gsw_ext_fullscope_1234567890",
      tokenPrefix: "gsw_ext_fullscop",
      userDisplayName: "Hero",
      scopes: ["capture:write", "apply:read", "apply:confirm"],
    });

    const writesSpy = vi.fn(async (batches) =>
      batches.map((b: { writes: Array<{ fieldId: string }> }) => ({
        frameOrigin: "https://boards.greenhouse.io",
        filledIds: b.writes.map((w) => w.fieldId),
        skippedIds: [],
      })),
    );

    const tab: ActiveTabSnapshot = {
      tabId: 9,
      url: "https://boards.greenhouse.io/acme/jobs/42",
      scanLocally: async () => normalizeCapturedText("x".repeat(120), "Role", "page"),
      scanFormFrames: async () => ({
        frameOrigins: ["https://boards.greenhouse.io", "https://thirdparty-captcha.example"],
        inaccessibleFrameOrigins: ["https://thirdparty-captcha.example"],
        frames: [
          {
            frameId: 0,
            frameOrigin: "https://boards.greenhouse.io",
            fields: [
              {
                fieldId: "first_name",
                frameOrigin: "https://boards.greenhouse.io",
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
                fieldId: "q_repo",
                frameOrigin: "https://boards.greenhouse.io",
                controlIndex: 1,
                tagName: "input",
                inputType: "url",
                name: "q_repo",
                domId: "q_repo",
                autocomplete: "",
                label: "Share your coding repos profile",
                surroundingQuestionText: "",
                placeholder: "",
                options: [],
                required: false,
                isEmpty: true,
              },
            ],
          },
        ],
      }),
      writeFormFields: writesSpy,
    };

    // 1) resolve (job_matched: false), 2) payload, 3) semantic-match
    fetchMock
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            supported: true,
            site_family: "greenhouse",
            blocked_reason: null,
            job_matched: false,
            job_id: null,
            job_title: null,
            company: null,
            apply_url: null,
            application_status: null,
            has_confirmed_profile: true,
            answers_configured: true,
            has_phone: true,
            has_mailing_address: true,
            custom_qa_count: 1,
            undecipherable_fields: [],
            required_consent_version: "v3-apply-kit-2026-12",
          }),
          { status: 200 },
        ),
      )
      .mockResolvedValueOnce(new Response(JSON.stringify(SAMPLE_PAYLOAD), { status: 200 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            site_family: "greenhouse",
            provider_used: "groq",
            cached: false,
            degraded_reason: null,
            suggestions: [
              {
                field_id: "q_repo",
                suggested_key: "github_url",
                status: "matched",
                match_source: "ai_semantic",
                confidence: 0.9,
                explanation: "Matches confirmed GitHub URL.",
                requires_review: true,
                is_sensitive: false,
                is_high_risk: false,
              },
            ],
          }),
          { status: 200 },
        ),
      );

    render(<PopupApp buildEnv={{ buildTarget: "local-dev" }} loadActiveTab={async () => tab} />);

    await waitFor(() => expect(screen.getByTestId("mode-tab-autofill")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("mode-tab-autofill"));
    fireEvent.click(screen.getByTestId("scan-form-fields-btn"));

    await waitFor(() => expect(screen.getByTestId("cross-origin-warning")).toBeInTheDocument());
    expect(screen.getByTestId("apply-resolve-summary")).toHaveTextContent(/not yet saved/i);

    fireEvent.click(screen.getByTestId("prepare-autofill-btn"));
    await waitFor(() => expect(screen.getByTestId("save-job-first-banner")).toBeInTheDocument());
    expect(screen.getByTestId("ai-suggest-btn")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("ai-suggest-btn"));
    await waitFor(() =>
      expect(screen.getByText(/AI suggestion — review required/i)).toBeInTheDocument(),
    );

    // Ensure chrome.storage.local NEVER holds decrypted PII values after loading payload
    const dumped = await chrome.storage.local.get(null);
    const serialized = JSON.stringify(dumped);
    expect(serialized).not.toContain("+919876543210");
    expect(serialized).not.toContain("42 Indiranagar");
    expect(serialized).not.toContain("I love building reliable");

    // AI field checkbox starts UNCHECKED
    const aiCheckbox = screen.getByTestId("approve-checkbox-q_repo") as HTMLInputElement;
    expect(aiCheckbox.checked).toBe(false);

    // Before approving AI suggestion, only deterministic first_name is approved (1 field)
    expect(screen.getByTestId("fill-approved-btn")).toHaveTextContent("Fill 1 approved field(s)");

    // Approve AI suggestion -> now 2 approved fields
    fireEvent.click(aiCheckbox);
    expect(screen.getByTestId("fill-approved-btn")).toHaveTextContent("Fill 2 approved field(s)");

    fireEvent.click(screen.getByTestId("fill-approved-btn"));
    await waitFor(() => expect(screen.getByTestId("fill-result-banner")).toBeInTheDocument());
    expect(writesSpy).toHaveBeenCalledTimes(1);
    expect(writesSpy.mock.calls[0]?.[0]).toEqual([
      {
        frameId: 0,
        writes: [
          { fieldId: "first_name", value: "Hero" },
          { fieldId: "q_repo", value: "https://github.com/hero-sharma" },
        ],
      },
    ]);

    // Decision #2: Job must exist before confirmation; confirm button MUST NOT exist while job_matched=false
    expect(screen.queryByTestId("confirm-submitted-btn")).toBeNull();
  });

  it("confirms submission with checked_keys and ai_approved_keys ONLY when job_matched=true and review ticked", async () => {
    await saveExtensionConnection({
      apiBaseUrl: "http://localhost:8000",
      appBaseUrl: "http://localhost:3000",
      token: "gsw_ext_confirmscope_1234567890",
      tokenPrefix: "gsw_ext_confirms",
      userDisplayName: "Hero",
      scopes: ["capture:write", "apply:read", "apply:confirm"],
    });

    const jobUuid = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
    const tab: ActiveTabSnapshot = {
      tabId: 10,
      url: "https://boards.greenhouse.io/acme/jobs/777",
      scanLocally: async () => normalizeCapturedText("x".repeat(120), "Role", "page"),
      scanFormFrames: async () => ({
        frameOrigins: ["https://boards.greenhouse.io"],
        inaccessibleFrameOrigins: [],
        frames: [
          {
            frameId: 0,
            frameOrigin: "https://boards.greenhouse.io",
            fields: [
              {
                fieldId: "first_name",
                frameOrigin: "https://boards.greenhouse.io",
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
                fieldId: "q_repo",
                frameOrigin: "https://boards.greenhouse.io",
                controlIndex: 1,
                tagName: "input",
                inputType: "url",
                name: "q_repo",
                domId: "q_repo",
                autocomplete: "",
                label: "Coding profile repos",
                surroundingQuestionText: "",
                placeholder: "",
                options: [],
                required: false,
                isEmpty: true,
              },
            ],
          },
        ],
      }),
    };

    fetchMock
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            supported: true,
            site_family: "greenhouse",
            blocked_reason: null,
            job_matched: true,
            job_id: jobUuid,
            job_title: "Backend Intern",
            company: "Acme Labs",
            apply_url: "https://boards.greenhouse.io/acme/jobs/777",
            application_status: null,
            has_confirmed_profile: true,
            answers_configured: true,
            has_phone: true,
            has_mailing_address: true,
            custom_qa_count: 0,
            undecipherable_fields: [],
            required_consent_version: "v3-apply-kit-2026-12",
          }),
          { status: 200 },
        ),
      )
      .mockResolvedValueOnce(new Response(JSON.stringify(SAMPLE_PAYLOAD), { status: 200 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            site_family: "greenhouse",
            provider_used: "groq",
            cached: false,
            degraded_reason: null,
            suggestions: [
              {
                field_id: "q_repo",
                suggested_key: "github_url",
                status: "matched",
                match_source: "ai_semantic",
                confidence: 0.9,
                explanation: "Matched github_url.",
                requires_review: true,
                is_sensitive: false,
                is_high_risk: false,
              },
            ],
          }),
          { status: 200 },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            job_id: jobUuid,
            application_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
            status: "applied",
            user_job_status: "applied",
            approval_log: {
              id: "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
              event_type: "extension_autofill_confirmed",
              consent_version: "v3-apply-kit-2026-12",
              checked_keys: ["first_name", "github_url"],
              confirmed_at: "2026-12-15T16:00:00Z",
            },
          }),
          { status: 200 },
        ),
      );

    render(<PopupApp buildEnv={{ buildTarget: "local-dev" }} loadActiveTab={async () => tab} />);
    await waitFor(() => expect(screen.getByTestId("mode-tab-autofill")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("mode-tab-autofill"));
    fireEvent.click(screen.getByTestId("scan-form-fields-btn"));
    await waitFor(() => expect(screen.getByTestId("prepare-autofill-btn")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("prepare-autofill-btn"));
    await waitFor(() => expect(screen.getByTestId("ai-suggest-btn")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("ai-suggest-btn"));
    await waitFor(() => expect(screen.getByTestId("approve-checkbox-q_repo")).toBeInTheDocument());

    fireEvent.click(screen.getByTestId("approve-checkbox-q_repo"));
    const confirmBtn = screen.getByTestId("confirm-submitted-btn") as HTMLButtonElement;
    expect(confirmBtn.disabled).toBe(true);

    fireEvent.click(screen.getByTestId("confirm-review-checkbox"));
    expect(confirmBtn.disabled).toBe(false);
    fireEvent.click(confirmBtn);

    await waitFor(() => expect(screen.getByTestId("submitted-confirmed-banner")).toBeInTheDocument());
    const lastCall = fetchMock.mock.calls[3];
    const reqBody = JSON.parse(String((lastCall?.[1] as RequestInit).body)) as {
      job_id: string;
      checked_keys: string[];
      ai_approved_keys: string[];
      confirmed_review: boolean;
    };
    expect(reqBody.job_id).toBe(jobUuid);
    expect(reqBody.confirmed_review).toBe(true);
    expect(reqBody.checked_keys).toEqual(["first_name", "github_url"]);
    expect(reqBody.ai_approved_keys).toEqual(["github_url"]);
  });

  it("keeps embedded cross-origin Greenhouse iframe manual-only and instructs opening direct tab when 0 top-frame fields exist", async () => {
    await saveExtensionConnection({
      apiBaseUrl: "http://localhost:8000",
      appBaseUrl: "http://localhost:3000",
      token: "gsw_ext_embedscope_1234567890",
      tokenPrefix: "gsw_ext_embedsco",
      userDisplayName: "Hero",
      scopes: ["capture:write", "apply:read", "apply:confirm"],
    });

    const tab: ActiveTabSnapshot = {
      tabId: 11,
      url: "https://careers.employer.example/apply",
      scanLocally: async () => normalizeCapturedText("x".repeat(120), "Careers", "page"),
      scanFormFrames: async () => ({
        frameOrigins: ["https://careers.employer.example", "https://boards.greenhouse.io"],
        inaccessibleFrameOrigins: ["https://boards.greenhouse.io"],
        frames: [
          {
            frameId: 0,
            frameOrigin: "https://careers.employer.example",
            fields: [],
          },
        ],
      }),
    };

    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          supported: true,
          site_family: "greenhouse",
          blocked_reason: null,
          job_matched: false,
          job_id: null,
          job_title: null,
          company: null,
          apply_url: null,
          application_status: null,
          has_confirmed_profile: true,
          answers_configured: true,
          has_phone: true,
          has_mailing_address: false,
          custom_qa_count: 0,
          undecipherable_fields: [],
          required_consent_version: "2026-12-15-v3",
        }),
        { status: 200 },
      ),
    );

    render(<PopupApp buildEnv={{ buildTarget: "local-dev" }} loadActiveTab={async () => tab} />);
    await waitFor(() => expect(screen.getByTestId("mode-tab-autofill")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("mode-tab-autofill"));
    fireEvent.click(screen.getByTestId("scan-form-fields-btn"));

    await waitFor(() => expect(screen.getByTestId("cross-origin-warning")).toBeInTheDocument());
    expect(screen.getByTestId("cross-origin-warning")).toHaveTextContent(
      /Open any embedded Greenhouse form in its own tab to autofill/i,
    );
    expect(screen.getByTestId("prepare-autofill-btn")).toBeDisabled();
  });
});
