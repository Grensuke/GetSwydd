import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { TailoringPanel } from "@/components/tailoring-panel";
import { apiClient, type TailoredDocumentPublic } from "@/lib/api-client";

const SAMPLE_DOC: TailoredDocumentPublic = {
  id: "doc-1111",
  job_id: "job-2222",
  profile_id: "prof-3333",
  profile_hash: "phash",
  job_hash: "jhash",
  prompt_version: "tailoring_v1",
  model: "openai/gpt-oss-20b",
  provider: "groq",
  cached: false,
  used_fallback: false,
  fallback_reason: null,
  ats_before: 40.0,
  ats_after: 80.0,
  ats_gain: 40.0,
  ats_disclaimer: "Keyword proxy only (required skill = 2x, preferred skill = 1x via taxonomy aliases), not a commercial ATS parser.",
  matched_keywords_before: ["Python"],
  missing_keywords_before: ["FastAPI", "SQL", "Kubernetes"],
  matched_keywords_after: ["Python", "FastAPI", "SQL"],
  missing_keywords_after: ["Kubernetes"],
  missing_required_after: [],
  missing_preferred_after: ["Kubernetes"],
  resume_lines: [
    {
      section: "Skills",
      text: "Confirmed Relevant Skills: Python, FastAPI, SQL",
      fact_ids: ["skill:0:python", "skill:1:fastapi", "skill:2:sql"],
      repaired_from_retry: false,
      fallback_verbatim: false,
    },
    {
      section: "Experience",
      text: "Implemented FastAPI microservices backed by SQL queries.",
      fact_ids: ["exp:0:0"],
      repaired_from_retry: true,
      fallback_verbatim: false,
    },
  ],
  cover_letter_greeting: "Dear NilaStack Hiring Team,\n\nPlease consider my application.",
  cover_letter_body_lines: [
    {
      section: "Cover Letter",
      text: "My confirmed technical background includes Python, FastAPI, and SQL.",
      fact_ids: ["skill:0:python", "skill:1:fastapi", "skill:2:sql"],
      repaired_from_retry: false,
      fallback_verbatim: false,
    },
  ],
  cover_letter_closing: "Sincerely,\nAarav Verma",
  cover_letter_full_text: "Dear NilaStack Hiring Team,\n\nMy confirmed technical background includes Python, FastAPI, and SQL.\n\nSincerely,\nAarav Verma",
  resume_markdown: "# Aarav Verma\n\n## Skills\n- Confirmed Relevant Skills: Python, FastAPI, SQL",
  resume_text: "Aarav Verma\n\nSKILLS\n* Confirmed Relevant Skills: Python, FastAPI, SQL",
  blocked_lines: [
    {
      section: "Projects",
      original_text: "Architected Kubernetes clusters at scale.",
      fact_ids: ["proj:0"],
      reason_codes: ["UNSUPPORTED_SKILL", "UNSUPPORTED_STRONG_CLAIM_VERB"],
      reason_messages: [
        "Skill 'Kubernetes' is missing from cited confirmed facts.",
        "Strong claim verb 'architected' is unsupported by cited facts.",
      ],
      resolution: "replaced_with_verbatim_fact",
    },
  ],
  facts: [
    {
      fact_id: "skill:0:python",
      category: "skill",
      title: "Skill: Python",
      text: "Python",
      evidence: "Built APIs with Python",
    },
    {
      fact_id: "skill:1:fastapi",
      category: "skill",
      title: "Skill: FastAPI",
      text: "FastAPI",
      evidence: "Built FastAPI service",
    },
    {
      fact_id: "skill:2:sql",
      category: "skill",
      title: "Skill: SQL",
      text: "SQL",
      evidence: "Confirmed SQL queries",
    },
    {
      fact_id: "exp:0:0",
      category: "experience",
      title: "Software Intern at CampusPay",
      text: "Implemented FastAPI microservices backed by SQL queries.",
      evidence: "Implemented FastAPI microservices backed by SQL queries.",
    },
  ],
  created_at: "2026-12-19T00:00:00Z",
  updated_at: "2026-12-19T00:00:00Z",
};

describe("HW-R2 TailoringPanel on /jobs/[id]", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("tailors grounded resume + cover letter, toggles evidence chips, and displays blocked reasons & missing skills", async () => {
    vi.spyOn(apiClient, "GET").mockResolvedValueOnce({
      data: { exists: false, document: null, daily_used: 1, daily_limit: 10 },
      error: undefined,
      response: new Response(null, { status: 200 }),
    } as never);

    vi.spyOn(apiClient, "POST").mockResolvedValueOnce({
      data: SAMPLE_DOC,
      error: undefined,
      response: new Response(null, { status: 200 }),
    } as never);

    render(<TailoringPanel jobId="job-2222" />);

    const btn = await screen.findByTestId("tailor-generate-button");
    fireEvent.click(btn);

    expect(await screen.findByTestId("ats-before-value")).toHaveTextContent("40.0%");
    expect(screen.getByTestId("ats-after-value")).toHaveTextContent("80.0%");
    expect(screen.getByText("+40.0 pts")).toBeInTheDocument();

    expect(screen.getByTestId("missing-keywords-panel")).toHaveTextContent(
      "Add only if you really have them",
    );
    expect(screen.getByTestId("missing-keywords-panel")).toHaveTextContent("Kubernetes");

    expect(screen.getByTestId("blocked-lines-panel")).toHaveTextContent("UNSUPPORTED_SKILL");
    expect(screen.getByTestId("blocked-lines-panel")).toHaveTextContent(
      "Replaced with verbatim fact",
    );

    const chip = screen.getByTestId("evidence-chip-resume-Experience-0");
    fireEvent.click(chip);
    await waitFor(() => {
      const drawer = screen.getByTestId("evidence-drawer-resume-Experience-0");
      expect(drawer).toHaveTextContent("exp:0:0");
      expect(drawer).toHaveTextContent("Implemented FastAPI microservices backed by SQL queries.");
    });

    expect(screen.getByTestId("tailored-cover-letter-section")).toHaveTextContent(
      "Dear NilaStack Hiring Team",
    );
    expect(screen.getByTestId("tailored-cover-letter-section")).toHaveTextContent("Aarav Verma");
  });
});
