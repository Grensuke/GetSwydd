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
  prompt_version: "tailoring_v3",
  model: "openai/gpt-oss-20b",
  provider: "groq",
  cached: false,
  used_fallback: false,
  fallback_reason: null,
  ats_before: 20.0,
  ats_after: 60.0,
  ats_gain: 40.0,
  ats_alias_before: 40.0,
  ats_alias_after: 60.0,
  ats_alias_gain: 20.0,
  matched_count_before: 1,
  matched_count_after: 3,
  total_keywords_count: 4,
  alias_matched_count_before: 2,
  alias_matched_count_after: 3,
  ats_disclaimer:
    "Keyword proxy only (required = 2 pts, preferred = 1 pt): primary score requires exact whole-word matches; secondary score includes canonical skill aliases.",
  no_improvement_possible: false,
  status_message: null,
  first_pass_failure_rate: 0.0,
  matched_keywords_before: ["Python"],
  missing_keywords_before: ["FastAPI", "PostgreSQL", "Kubernetes"],
  matched_keywords_after: ["Python", "FastAPI", "PostgreSQL"],
  missing_keywords_after: ["Kubernetes"],
  newly_matched_keywords: ["FastAPI", "PostgreSQL"],
  alias_matched_keywords_before: ["Python", "PostgreSQL"],
  alias_matched_keywords_after: ["Python", "FastAPI", "PostgreSQL"],
  alias_missing_keywords_after: ["Kubernetes"],
  missing_required_after: ["Kubernetes"],
  missing_preferred_after: [],
  pool_remaining_tokens: 18500,
  pool_daily_limit: 20000,
  pool_reset_at: "2026-12-20T00:00:00+00:00",
  pool_exhausted: false,
  structured_resume: {
    full_name: "Aarav Verma",
    contact_line: "aarav.verma@example.edu | Pune, India",
    contact_fact_ids: ["contact:0"],
    relevant_skills: {
      category_label: "Relevant skills for this role",
      skills: ["Python", "FastAPI", "PostgreSQL"],
      fact_ids: ["skill:0", "skill:1", "skill:2"],
    },
    summary_lines: [
      {
        section: "Summary",
        text: "B.Tech Computer Science at NIT Pune with confirmed experience in Python, FastAPI, PostgreSQL.",
        fact_ids: ["edu:0", "skill:0", "skill:1", "skill:2"],
        line_origin: "rewritten",
        fallback_verbatim: false,
      },
    ],
    skill_groups: [
      {
        category_label: "Languages",
        skills: ["Python"],
        fact_ids: ["skill:0"],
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
        tech_line: "Tech: Python, FastAPI, PostgreSQL",
        role_skills_line: "Skills used: Leadership",
        bullets: [
          {
            section: "Experience",
            text: "Implemented FastAPI microservices backed by PostgreSQL queries.",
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
    certification_lines: [
      {
        section: "Certifications",
        text: "AWS Certified Cloud Practitioner",
        fact_ids: ["cert:0"],
        line_origin: "verbatim",
        fallback_verbatim: true,
      },
    ],
    achievement_lines: [
      {
        section: "Achievements",
        text: "Winner at HackFest 2025",
        fact_ids: ["ach:0"],
        line_origin: "verbatim",
        fallback_verbatim: true,
      },
    ],
  },
  resume_lines: [
    {
      section: "Experience",
      text: "Implemented FastAPI microservices backed by PostgreSQL queries.",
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
      text: "During my Software Intern role at CampusPay, I implemented FastAPI microservices backed by PostgreSQL queries.",
      fact_ids: ["exp:0:0"],
      line_origin: "rewritten",
      fallback_verbatim: false,
    },
    {
      section: "Cover Letter",
      paragraph: 2,
      text: "My academic foundation includes B.Tech, Computer Science, NIT Pune, 2023-2027.",
      fact_ids: ["edu:0"],
      line_origin: "verbatim",
      fallback_verbatim: true,
    },
  ],
  cover_letter_closing: "Thank you for your time and consideration.\n\nSincerely,\nAarav Verma",
  cover_letter_full_text:
    "Dear NilaStack Hiring Team,\n\nDuring my Software Intern role at CampusPay, I implemented FastAPI microservices backed by PostgreSQL queries.\n\nSincerely,\nAarav Verma",
  resume_markdown: "# Aarav Verma\n\n## Skills\n- **Languages:** Python",
  resume_text: "Aarav Verma\n\nSKILLS\nLanguages: Python",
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
      fact_id: "contact:0",
      category: "contact",
      title: "Confirmed Candidate Profile",
      text: "Header details loaded from confirmed account profile.",
      evidence: "Inserted outside LLM prompts from confirmed account profile.",
    },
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
      title: "Skill: PostgreSQL",
      text: "PostgreSQL",
      evidence: "Inferred from bullet exp:0:0: Postgres queries",
    },
    {
      fact_id: "exp:0:0",
      category: "experience",
      title: "Software Intern at CampusPay",
      text: "Implemented FastAPI microservices backed by PostgreSQL queries.",
      evidence: "Implemented FastAPI microservices backed by PostgreSQL queries.",
    },
    {
      fact_id: "edu:0",
      category: "education",
      title: "NIT Pune",
      text: "B.Tech, Computer Science, NIT Pune, 2023-2027",
      evidence: "B.Tech, Computer Science, NIT Pune, 2023-2027",
    },
    {
      fact_id: "cert:0",
      category: "certification",
      title: "Certification",
      text: "AWS Certified Cloud Practitioner",
      evidence: "AWS Certified Cloud Practitioner",
    },
    {
      fact_id: "ach:0",
      category: "achievement",
      title: "Achievement",
      text: "Winner at HackFest 2025",
      evidence: "Winner at HackFest 2025",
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

  it("renders keyword coverage headlines, newly-matched chips, calculation popover, full block/item traceability chips, and DOCX/PDF exports", async () => {
    vi.spyOn(apiClient, "GET").mockResolvedValueOnce({
      data: {
        exists: false,
        document: null,
        daily_used: 1,
        daily_limit: 10,
        pool_remaining_tokens: 19000,
        pool_daily_limit: 20000,
        pool_reset_at: "2026-12-20T00:00:00+00:00",
        pool_exhausted: false,
      },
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

    expect(await screen.findByTestId("ats-before-value")).toHaveTextContent(
      "Your resume covers 1 of 4 job keywords",
    );
    expect(screen.getByTestId("ats-after-value")).toHaveTextContent(
      "Your resume covers 3 of 4 job keywords",
    );
    expect(screen.getByText("+40.0 pts")).toBeInTheDocument();
    expect(screen.getByText(/Literal match: 60.0% · Including aliases: 60.0%/)).toBeInTheDocument();

    // Newly matched highlighted chips + Missing weights
    expect(screen.getByTestId("newly-matched-chip-FastAPI")).toHaveTextContent("+ FastAPI");
    expect(screen.getByTestId("newly-matched-chip-PostgreSQL")).toHaveTextContent("+ PostgreSQL");
    expect(screen.getByTestId("missing-keywords-panel")).toHaveTextContent("Kubernetes");
    expect(screen.getByTestId("missing-keywords-panel")).toHaveTextContent("Required · 2 pts");

    // How is this calculated? popover
    fireEvent.click(screen.getByTestId("how-calculated-button"));
    expect(await screen.findByTestId("how-calculated-popover")).toHaveTextContent(
      "Required job keyword = 2 points",
    );

    // Block-level traceability chips on Contact, Relevant skills, Skills, Education, Certs, Achievements
    expect(screen.getByTestId("evidence-chip-block-Contact")).toHaveTextContent(
      "From your confirmed profile (1 fact)",
    );
    expect(screen.getByTestId("evidence-chip-block-RelevantSkills")).toBeInTheDocument();
    expect(screen.getByTestId("evidence-chip-block-Skills")).toBeInTheDocument();
    expect(screen.getByTestId("evidence-chip-block-Education")).toBeInTheDocument();
    expect(screen.getByTestId("evidence-chip-block-Certifications")).toBeInTheDocument();
    expect(screen.getByTestId("evidence-chip-block-Achievements")).toBeInTheDocument();

    // Open block-level RelevantSkills drawer & confirm inferred evidence renders
    fireEvent.click(screen.getByTestId("evidence-chip-block-RelevantSkills"));
    expect(await screen.findByTestId("evidence-drawer-block-RelevantSkills")).toHaveTextContent(
      "Inferred from bullet exp:0:0",
    );

    // Open item-level Experience chip
    fireEvent.click(screen.getByTestId("evidence-chip-resume-Experience-0"));
    await waitFor(() => {
      const drawer = screen.getByTestId("evidence-drawer-resume-Experience-0");
      expect(drawer).toHaveTextContent("exp:0:0");
    });

    // Tech vs Skills used separation
    expect(screen.getByTestId("tailored-resume-section")).toHaveTextContent(
      "Tech: Python, FastAPI, PostgreSQL",
    );
    expect(screen.getByTestId("tailored-resume-section")).toHaveTextContent(
      "Skills used: Leadership",
    );

    // Export button works
    fireEvent.click(screen.getByTestId("export-resume-pdf-button"));
    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        "/api/v1/jobs/job-2222/tailor/export?format=pdf&doc=resume",
        { credentials: "include" },
      );
    });
  });

  it("disables Regenerate and shows paused reset banner when tailoring token pool is exhausted", async () => {
    const pausedDoc: TailoredDocumentPublic = {
      ...SAMPLE_DOC,
      used_fallback: true,
      pool_exhausted: true,
      pool_remaining_tokens: 0,
      fallback_reason:
        "AI rewriting is paused until 05:30 IST (00:00 UTC). This draft reorganizes your confirmed facts.",
    };
    vi.spyOn(apiClient, "GET").mockResolvedValueOnce({
      data: {
        exists: true,
        document: pausedDoc,
        daily_used: 2,
        daily_limit: 10,
        pool_remaining_tokens: 0,
        pool_daily_limit: 20000,
        pool_reset_at: "2026-12-20T00:00:00+00:00",
        pool_exhausted: true,
      },
      error: undefined,
      response: new Response(null, { status: 200 }),
    } as never);

    render(<TailoringPanel jobId="job-2222" />);

    const banner = await screen.findByTestId("pool-exhausted-banner");
    expect(banner).toHaveTextContent("AI rewriting is paused until");
    expect(banner).toHaveTextContent("This draft reorganizes your confirmed facts.");
    const genBtn = screen.getByTestId("tailor-generate-button");
    expect(genBtn).toBeDisabled();
    expect(genBtn).toHaveTextContent("AI rewriting paused");
  });
});
