import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mockPush = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({
    push: mockPush,
    replace: vi.fn(),
    refresh: vi.fn(),
  }),
}));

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
import { PoolListingsWorkspace } from "@/components/pool-listings-workspace";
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

describe("MatchesDashboard Bento Overview", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders CSS counter metrics, bento tile hrefs with accessible names, and search routing", () => {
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

    expect(screen.getByText(/All Pool matches/i)).toBeInTheDocument();
    expect(screen.getByTestId("hero-all-pool-matches")).toContainElement(
      screen.getByRole("img", { name: "3" }),
    );
    expect(screen.getByRole("img", { name: "2" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "89%" })).toBeInTheDocument();

    const jobListingsTile = screen.getByRole("link", {
      name: /Job listings\s+3 matching openings/i,
    });
    expect(jobListingsTile).toHaveAttribute("href", "/matches");

    const alertsTile = screen.getByRole("link", {
      name: /Alerts\s+Deadlines and new matches/i,
    });
    expect(alertsTile).toHaveAttribute("href", "/notifications");

    const resumeTile = screen.getByRole("link", {
      name: /Upload resume\s+Current: aarav_resume\.pdf/i,
    });
    expect(resumeTile).toHaveAttribute("href", "/onboarding");

    // Empty search submission is disabled/ignored; non-empty search trims and pushes to /search?q=
    const searchInput = screen.getByPlaceholderText(
      'Try "Python internships in Bengaluru above 15k remote"',
    );
    const searchSubmit = screen.getByRole("button", { name: /Search jobs/i });
    const searchForm = screen.getByRole("search");

    expect(searchSubmit).toBeDisabled();
    fireEvent.change(searchInput, { target: { value: "   " } });
    fireEvent.submit(searchForm);
    expect(mockPush).not.toHaveBeenCalled();

    fireEvent.change(searchInput, { target: { value: "  FastAPI intern Bengaluru  " } });
    expect(searchSubmit).toBeEnabled();
    fireEvent.click(searchSubmit);
    expect(mockPush).toHaveBeenCalledWith("/search?q=FastAPI%20intern%20Bengaluru");
  });

  it("renders CSS counter final value immediately when prefers-reduced-motion is enabled", () => {
    const origMatchMedia = window.matchMedia;
    window.matchMedia = vi.fn().mockImplementation((query: string) => ({
      matches: query.includes("reduce"),
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }));

    try {
      render(
        <MatchesDashboard
          firstName="Aarav"
          emailVerified={true}
          hasConfirmedProfile={true}
          hasDraftProfile={false}
          activeResumeFilename={null}
          initialMatches={MOCK_MATCH_LIST_RESPONSE}
        />,
      );

      expect(screen.getByTestId("hero-all-pool-matches")).toContainElement(
        screen.getByRole("img", { name: "3" }),
      );
      expect(
        screen.getByRole("link", { name: /Upload resume\s+Add your resume/i }),
      ).toHaveAttribute("href", "/onboarding");
    } finally {
      window.matchMedia = origMatchMedia;
    }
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
      return {
        data: MOCK_MATCH_LIST_RESPONSE,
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

  it("renders alert banner with Try again button on feed error", async () => {
    mockApi.GET.mockResolvedValueOnce({
      data: MOCK_MATCH_LIST_RESPONSE,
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
        initialMatches={null}
        initialErrorMessage="Could not load your matches right now."
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent("Could not load your matches right now.");
    fireEvent.click(screen.getByRole("button", { name: /Try again/i }));

    await waitFor(() => {
      expect(mockApi.GET).toHaveBeenCalledWith("/api/v1/matches", {
        params: { query: { limit: 20, offset: 0 } },
      });
    });
  });
});

describe("PoolListingsWorkspace (/matches)", () => {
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
      <PoolListingsWorkspace
        hasConfirmedProfile={true}
        hasDraftProfile={false}
        initialMatches={MOCK_MATCH_LIST_RESPONSE}
      />,
    );

    expect(screen.getByText(/Tier 1 · AI-reviewed shortlist \(2\)/i)).toBeInTheDocument();
    expect(
      screen.getByText(/Tier 2 · Deterministic skill & semantic matches \(1\)/i),
    ).toBeInTheDocument();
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
