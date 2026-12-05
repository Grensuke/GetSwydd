import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("sonner", () => ({
  toast: {
    loading: vi.fn(),
    success: vi.fn(),
    error: vi.fn(),
  },
}));

vi.mock("@/lib/api-client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api-client")>();
  return {
    ...actual,
    apiClient: {
      GET: vi.fn(),
      POST: vi.fn(),
      PUT: vi.fn(),
      PATCH: vi.fn(),
      DELETE: vi.fn(),
    },
  };
});

import { MatchesDashboard } from "@/components/matches-dashboard";
import { OpportunityCard } from "@/components/opportunity-card";
import { OpportunityDetailPanel } from "@/components/opportunity-detail-panel";
import { SavedJobsWorkspace } from "@/components/saved-jobs-workspace";
import { apiClient } from "@/lib/api-client";
import {
  formatCompensation,
  formatDeadlineInfo,
  getSafeExternalUrl,
} from "@/lib/job-format";
import {
  MOCK_JOB_DETAIL,
  MOCK_MATCH_ITEMS,
  MOCK_MATCH_LIST_RESPONSE,
  MOCK_SAVED_JOBS_RESPONSE,
} from "@/lib/mocks/matches-m7";

const mockApi = apiClient as unknown as {
  GET: ReturnType<typeof vi.fn>;
  POST: ReturnType<typeof vi.fn>;
  PUT: ReturnType<typeof vi.fn>;
};

describe("job-format helpers", () => {
  it("formats Indian stipend and LPA ranges cleanly", () => {
    expect(formatCompensation(MOCK_MATCH_ITEMS[0]!.job)).toBe("₹35,000 – ₹45,000/mo");
    expect(formatCompensation(MOCK_MATCH_ITEMS[2]!.job)).toBe("₹9–12 LPA (Est.)");
  });

  it("computes IST deadline days remaining and rejects unknown dates", () => {
    expect(formatDeadlineInfo(null, "unknown", "2026-12-05")).toEqual({
      daysRemaining: null,
      confidence: "none",
    });
    expect(formatDeadlineInfo("2026-12-08", "explicit", "2026-12-05")).toMatchObject({
      daysRemaining: 3,
      confidence: "high",
    });
  });

  it("blocks non-http external apply links", () => {
    expect(getSafeExternalUrl("javascript:alert(1)")).toBeNull();
    expect(getSafeExternalUrl("https://boards.greenhouse.io/razorpay/jobs/101")).toBe(
      "https://boards.greenhouse.io/razorpay/jobs/101",
    );
  });
});

describe("OpportunityCard and OpportunityDetailPanel", () => {
  it("renders LLM reasons, red flags, and descriptions strictly as plain text without HTML injection", () => {
    const xssItem = {
      ...MOCK_MATCH_ITEMS[2]!,
      semantic_score: null,
      reasons: ['<img src=x onerror="alert(1)">Strong Python match'],
      red_flags: ['<script>alert("xss")</script>1+ yrs required'],
    };
    const xssDetail = {
      ...MOCK_JOB_DETAIL,
      description_text: '<script>window.pwn=1</script>Build FastAPI services.',
      match: xssItem,
    };

    const { container } = render(
      <div>
        <OpportunityCard item={xssItem} onStatusChange={vi.fn()} />
        <OpportunityDetailPanel detail={xssDetail} onStatusChange={vi.fn()} />
      </div>,
    );

    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getAllByText(/Strong Python match/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/Skill-only/i)).toBeInTheDocument();
    expect(screen.getAllByText(/AI explanation available tomorrow/i).length).toBeGreaterThan(0);
  });

  it("never shows Apply soon badge when job deadline is unknown", () => {
    const unknownDeadlineApplySoon = {
      ...MOCK_MATCH_ITEMS[0]!,
      priority: "apply_soon" as const,
      job: {
        ...MOCK_MATCH_ITEMS[0]!.job,
        deadline: null,
        deadline_source: "none",
      },
    };
    render(<OpportunityCard item={unknownDeadlineApplySoon} onStatusChange={vi.fn()} />);
    expect(screen.queryByText(/^Apply soon$/i)).toBeNull();
    expect(screen.getByText(/^Good fit$/i)).toBeInTheDocument();
  });
});

describe("MatchesDashboard", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockApi.GET.mockResolvedValue({
      data: MOCK_JOB_DETAIL,
      error: undefined,
      response: new Response(null, { status: 200 }),
    });
  });

  it("separates Tier 1 AI-reviewed matches above Tier 2 deterministic matches", () => {
    render(
      <MatchesDashboard
        firstName="Aarav"
        emailVerified={true}
        hasConfirmedProfile={true}
        hasDraftProfile={false}
        activeResumeFilename="aarav_resume.pdf"
        initialMatches={MOCK_MATCH_LIST_RESPONSE}
      />,
    );

    expect(screen.getByText(/Tier 1 · AI-reviewed shortlist \(2\)/i)).toBeInTheDocument();
    expect(
      screen.getByText(/Tier 2 · Deterministic skill & semantic matches \(1\)/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/14 newly ingested roles awaiting semantic indexing/i)).toBeInTheDocument();
  });

  it("starts async background refresh, polls status, and reloads matches", async () => {
    mockApi.POST.mockResolvedValueOnce({
      data: { run_id: "run-999", status: "queued", trigger: "manual_refresh" },
      error: undefined,
      response: new Response(null, { status: 202 }),
    });
    mockApi.GET.mockImplementation(async (path: string) => {
      if (path === "/api/v1/matches/refresh/{run_id}") {
        return {
          data: {
            ...MOCK_MATCH_LIST_RESPONSE.latest_run,
            id: "run-999",
            status: "success",
            passed_filter: 3,
          },
          error: undefined,
          response: new Response(null, { status: 200 }),
        };
      }
      if (path === "/api/v1/matches") {
        return {
          data: MOCK_MATCH_LIST_RESPONSE,
          error: undefined,
          response: new Response(null, { status: 200 }),
        };
      }
      return {
        data: MOCK_JOB_DETAIL,
        error: undefined,
        response: new Response(null, { status: 200 }),
      };
    });

    render(
      <MatchesDashboard
        firstName="Aarav"
        emailVerified={true}
        hasConfirmedProfile={true}
        hasDraftProfile={false}
        activeResumeFilename="aarav_resume.pdf"
        initialMatches={MOCK_MATCH_LIST_RESPONSE}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /Refresh matches/i }));

    await waitFor(() => {
      expect(mockApi.POST).toHaveBeenCalledWith("/api/v1/matches/refresh");
      expect(mockApi.GET).toHaveBeenCalledWith("/api/v1/matches/refresh/{run_id}", {
        params: { path: { run_id: "run-999" } },
      });
    });
  });

  it("removes dismissed jobs cleanly from the ranked feed", async () => {
    mockApi.PUT.mockResolvedValueOnce({
      data: {
        job_id: MOCK_MATCH_ITEMS[0]!.job_id,
        status: "dismissed",
        updated_at: "2026-12-05T08:00:00Z",
      },
      error: undefined,
      response: new Response(null, { status: 200 }),
    });

    render(
      <MatchesDashboard
        firstName="Aarav"
        emailVerified={true}
        hasConfirmedProfile={true}
        hasDraftProfile={false}
        activeResumeFilename="aarav_resume.pdf"
        initialMatches={MOCK_MATCH_LIST_RESPONSE}
      />,
    );

    fireEvent.click(
      screen.getByRole("button", { name: `Dismiss ${MOCK_MATCH_ITEMS[0]!.job.title}` }),
    );

    await waitFor(() => {
      expect(screen.queryByTestId(`opportunity-card-${MOCK_MATCH_ITEMS[0]!.job_id}`)).toBeNull();
    });
  });
});

describe("SavedJobsWorkspace", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders closed applied roles and supports status updates", async () => {
    const savedId = MOCK_SAVED_JOBS_RESPONSE.items[0]!.job.id;
    mockApi.PUT.mockResolvedValueOnce({
      data: { job_id: savedId, status: "applied", updated_at: "2026-12-05T09:00:00Z" },
      error: undefined,
      response: new Response(null, { status: 200 }),
    });

    render(<SavedJobsWorkspace initialItems={MOCK_SAVED_JOBS_RESPONSE.items} />);

    expect(screen.getByText(/Listing closed/i)).toBeInTheDocument();
    expect(screen.getByText(/Swiggy Instamart/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Mark applied/i }));
    await waitFor(() => {
      expect(mockApi.PUT).toHaveBeenCalledWith("/api/v1/jobs/{job_id}/status", {
        params: { path: { job_id: savedId } },
        body: { status: "applied" },
      });
    });
  });
});
