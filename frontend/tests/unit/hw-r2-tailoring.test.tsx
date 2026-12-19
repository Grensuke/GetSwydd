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
  prompt_version: "tailoring_v2",
  model: "openai/gpt-oss-20b",
  provider: "groq",
  cached: false,
  used_fallback: false,
  fallback_reason: null,
  ats_before: 40.0,
  ats_after: 80.0,
  ats_gain: 40.0,
  ats_disclaimer:
    "Keyword proxy only (required skill = 2x, preferred skill = 1x via taxonomy aliases), not a commercial ATS parser.",
  no_improvement_possible: false,
  status_message: null,
  first_pass_failure_rate: 0.0,
  matched_keywords_before: ["Python"],
  missing_keywords_before: ["FastAPI", "SQL", "Kubernetes"],
  matched_keywords_after: ["Python", "FastAPI", "SQL"],
  missing_keywords_after: ["Kubernetes"],
  missing_required_after: [],
  missing_preferred_after: ["Kubernetes"],
  structured_resume: {
    full_name: "Aarav Verma",
    contact_line: "aarav.verma@example.edu | Pune, India",
    summary_lines: [
      {
        section: "Summary",
        text: "Computer Science student focused on Python backend systems.",
        fact_ids: ["summary:0"],
        line_origin: "rewritten",
        fallback_verbatim: false,
      },
    ],
    skill_groups: [
      {
        category_label: "Languages",
        skills: ["Python", "SQL"],
        fact_ids: ["skill:0", "skill:2"],
      },
      {
        category_label: "Frameworks & Libraries",
        skills: ["FastAPI"],
        fact_ids: ["skill:1"],
      },
    ],
    experience_entries: [
      {
        entry_key: "exp:0",
        title_line: "Software Intern — CampusPay (2025-05 - 2025-07)",
        tech_line: "Tech: Python, FastAPI, SQL",
        bullets: [
          {
            section: "Experience",
            text: "Implemented FastAPI microservices backed by SQL queries.",
            fact_ids: ["exp:0:0"],
            line_origin: "rewritten",
            fallback_verbatim: false,
            entry_key: "exp:0",
          },
        ],
        fact_ids: ["exp:0:0"],
      },
    ],
    project_entries: [],
    education_entries: [
      {
        fact_id: "edu:0",
        text: "B.Tech, Computer Science, NIT Pune, 2023-2027",
      },
    ],
    certification_lines: [],
    achievement_lines: [],
  },
  resume_lines: [
    {
      section: "Skills",
      text: "Languages: Python, SQL",
      fact_ids: ["skill:0", "skill:2"],
      line_origin: "verbatim",
      fallback_verbatim: true,
    },
    {
      section: "Experience",
      text: "Implemented FastAPI microservices backed by SQL queries.",
      fact_ids: ["exp:0:0"],
      line_origin: "rewritten",
      fallback_verbatim: false,
    },
  ],
  cover_letter_greeting:
    "Dear NilaStack Hiring Team,\n\nI am applying for the Backend Intern position at NilaStack.",
  cover_letter_body_lines: [
    {
      section: "Cover Letter",
      paragraph: 1,
      text: "My confirmed technical background includes Python, FastAPI, and SQL.",
      fact_ids: ["skill:0", "skill:1", "skill:2"],
      line_origin: "rewritten",
      fallback_verbatim: false,
    },
  ],
  cover_letter_closing: "Thank you for your time and consideration.\n\nSincerely,\nAarav Verma",
  cover_letter_full_text:
    "Dear NilaStack Hiring Team,\n\nMy confirmed technical background includes Python, FastAPI, and SQL.\n\nSincerely,\nAarav Verma",
  resume_markdown: "# Aarav Verma\n\n## Skills\n- **Languages:** Python, SQL",
  resume_text: "Aarav Verma\n\nSKILLS\nLanguages: Python, SQL",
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
      fact_id: "skill:0",
      category: "skill",
      title: "Skill: Python",
      text: "Python",
      evidence: "Built APIs with Python",
    },
    {
      fact_id: "skill:1",
      category: "skill",
      title: "Skill: FastAPI",
      text: "FastAPI",
      evidence: "Built FastAPI service",
    },
    {
      fact_id: "skill:2",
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
    {
      fact_id: "summary:0",
      category: "summary",
      title: "Candidate Summary",
      text: "Computer Science student focused on Python backend systems.",
      evidence: "Computer Science student focused on Python backend systems.",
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

  it("tailors structured resume + cover letter, renders Rewritten/Blocked badges, toggles evidence, and exports DOCX/PDF", async () => {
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

    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(new Response(new Blob(["pdf-bytes"]), { status: 200 }));
    Object.defineProperty(URL, "createObjectURL", {
      writable: true,
      configurable: true,
      value: vi.fn().mockReturnValue("blob:demo"),
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      writable: true,
      configurable: true,
      value: vi.fn(),
    });

    render(<TailoringPanel jobId="job-2222" />);

    const btn = await screen.findByTestId("tailor-generate-button");
    fireEvent.click(btn);

    expect(await screen.findByTestId("ats-before-value")).toHaveTextContent("40.0%");
    expect(screen.getByTestId("ats-after-value")).toHaveTextContent("80.0%");
    expect(screen.getByText("+40.0 pts")).toBeInTheDocument();

    // Structured ATS layout sections and no retry-noise badge.
    expect(screen.queryByText(/Repaired on retry/i)).not.toBeInTheDocument();
    expect(screen.getAllByText("Rewritten").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByTestId("tailored-resume-section")).toHaveTextContent("Languages: Python, SQL");
    expect(screen.getByTestId("tailored-resume-section")).toHaveTextContent("Tech: Python, FastAPI, SQL");

    expect(screen.getByTestId("missing-keywords-panel")).toHaveTextContent(
      "Add only if you really have them",
    );
    expect(screen.getByTestId("missing-keywords-panel")).toHaveTextContent("Kubernetes");

    expect(screen.getByTestId("blocked-lines-panel")).toHaveTextContent("Blocked (1)");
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

    fireEvent.click(screen.getByTestId("export-resume-pdf-button"));
    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        "/api/v1/jobs/job-2222/tailor/export?format=pdf&doc=resume",
        { credentials: "include" },
      );
    });
    expect(screen.getByTestId("export-resume-docx-button")).toBeInTheDocument();
    expect(screen.getByTestId("export-cover-docx-button")).toBeInTheDocument();
    expect(screen.getByTestId("export-cover-pdf-button")).toBeInTheDocument();

    expect(screen.getByTestId("tailored-cover-letter-section")).toHaveTextContent(
      "Dear NilaStack Hiring Team",
    );
    expect(screen.getByTestId("tailored-cover-letter-section")).toHaveTextContent("Aarav Verma");
  });

  it("displays no-improvement notice when missing required skills block any gain", async () => {
    const poorDoc: TailoredDocumentPublic = {
      ...SAMPLE_DOC,
      ats_before: 10.0,
      ats_after: 10.0,
      ats_gain: 0.0,
      no_improvement_possible: true,
      status_message: "No improvement possible: you don't have these required skills",
      blocked_lines: [],
      structured_resume: {
        ...SAMPLE_DOC.structured_resume!,
        summary_lines: (SAMPLE_DOC.structured_resume?.summary_lines ?? []).map((l) => ({
          ...l,
          line_origin: "verbatim",
          fallback_verbatim: true,
        })),
        experience_entries: (SAMPLE_DOC.structured_resume?.experience_entries ?? []).map((e) => ({
          ...e,
          bullets: (e.bullets ?? []).map((b) => ({
            ...b,
            line_origin: "verbatim",
            fallback_verbatim: true,
          })),
        })),
      },
      resume_lines: SAMPLE_DOC.resume_lines.map((l) => ({
        ...l,
        line_origin: "verbatim",
        fallback_verbatim: true,
      })),
    };
    vi.spyOn(apiClient, "GET").mockResolvedValueOnce({
      data: { exists: true, document: poorDoc, daily_used: 1, daily_limit: 10 },
      error: undefined,
      response: new Response(null, { status: 200 }),
    } as never);

    render(<TailoringPanel jobId="job-2222" />);

    const banner = await screen.findByTestId("no-improvement-banner");
    expect(banner).toHaveTextContent("No improvement possible: you don't have these required skills");
    expect(screen.getAllByText("Verbatim").length).toBeGreaterThanOrEqual(1);
  });
});
