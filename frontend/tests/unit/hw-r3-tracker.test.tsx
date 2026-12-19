import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("sonner", () => ({
  Toaster: () => null,
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

vi.mock("next/navigation", () => ({
  usePathname: () => "/tracker",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }),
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

import { InterviewPrepPanel } from "@/components/interview-prep-panel";
import { TrackerWorkspace } from "@/components/tracker-workspace";
import {
  apiClient,
  type InterviewPrepResponse,
  type TrackerAnalyticsResponse,
  type TrackerBoardResponse,
  type TrackerCardPublic,
} from "@/lib/api-client";

const mockApi = apiClient as unknown as {
  GET: ReturnType<typeof vi.fn>;
  PATCH: ReturnType<typeof vi.fn>;
};

const APPLIED_CARD: TrackerCardPublic = {
  job_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
  title: "Backend Intern (Python)",
  company: "Synthetic Cloud Labs",
  location: "Bengaluru, India",
  is_remote: false,
  opportunity_type: "internship",
  apply_url: "https://boards.greenhouse.io/synthetic/jobs/101",
  source_kind: "greenhouse",
  source_label: "Greenhouse",
  deadline: "2027-01-15",
  is_active: true,
  stage: "applied",
  no_reply_badge: true,
  days_since_applied: 16,
  applied_at: "2026-12-01T08:00:00Z",
  stage_updated_at: "2026-12-01T08:00:00Z",
  reminder_interval_days: 7,
  last_reminded_at: null,
  next_reminder_at: "2026-12-26T08:00:00Z",
  has_cached_interview_prep: false,
  history: [
    {
      id: "11111111-1111-4111-8111-111111111111",
      from_stage: "saved",
      to_stage: "applied",
      at: "2026-12-01T08:00:00Z",
    },
  ],
};

const INITIAL_BOARD: TrackerBoardResponse = {
  no_reply_threshold_days: 14,
  columns: [
    { stage: "saved", label: "Saved", count: 0 },
    { stage: "applied", label: "Applied", count: 1 },
    { stage: "interview", label: "Interview", count: 0 },
    { stage: "offer", label: "Offer", count: 0 },
    { stage: "rejected", label: "Rejected", count: 0 },
  ],
  cards: [APPLIED_CARD],
};

const INITIAL_ANALYTICS: TrackerAnalyticsResponse = {
  total_applied: 3,
  total_responses: 1,
  overall_response_rate_pct: 33.3,
  small_sample_threshold: 5,
  small_sample_note: "Rates based on fewer than 5 applications per source can shift quickly.",
  sources: [
    {
      source_key: "greenhouse",
      source_label: "Greenhouse",
      applied_count: 3,
      responses_count: 1,
      response_rate_pct: 33.3,
      small_sample: true,
    },
  ],
};

const PREP_RESPONSE: InterviewPrepResponse = {
  id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
  job_id: APPLIED_CARD.job_id,
  profile_id: "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
  job_title: APPLIED_CARD.title,
  company: APPLIED_CARD.company,
  model: "deterministic-bank",
  provider: "question_bank",
  cached: false,
  used_fallback: true,
  fallback_reason: "dev_fake_mode",
  required_skills: ["Python", "PostgreSQL"],
  questions: [
    {
      question: "How did you structure database transactions in your Python project?",
      category: "technical",
      why_asked: "Checks real SQL concurrency and error-handling experience.",
      key_points: ["Explain connection pooling", "Cite transaction rollback behavior"],
      fact_ids: ["proj:api"],
      origin: "question_bank",
    },
  ],
  facts: [
    {
      fact_id: "proj:api",
      category: "project",
      title: "API Gateway",
      text: "Built async FastAPI service with PostgreSQL pooling.",
      evidence: "FastAPI + PostgreSQL connection pool",
    },
  ],
  created_at: "2026-12-19T10:00:00Z",
  updated_at: "2026-12-19T10:00:00Z",
};

describe("R3 TrackerWorkspace & InterviewPrepPanel", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders exactly 5 Kanban columns, derived No reply (>14d) badge, and per-source analytics", () => {
    render(
      <TrackerWorkspace initialBoard={INITIAL_BOARD} initialAnalytics={INITIAL_ANALYTICS} />,
    );

    expect(screen.getByTestId("tracker-column-saved")).toBeInTheDocument();
    expect(screen.getByTestId("tracker-column-applied")).toBeInTheDocument();
    expect(screen.getByTestId("tracker-column-interview")).toBeInTheDocument();
    expect(screen.getByTestId("tracker-column-offer")).toBeInTheDocument();
    expect(screen.getByTestId("tracker-column-rejected")).toBeInTheDocument();
    expect(screen.queryByTestId("tracker-column-no_reply")).not.toBeInTheDocument();

    expect(screen.getByText(/No reply \(>14d\)/i)).toBeInTheDocument();
    expect(screen.getByText("Small sample (<5)")).toBeInTheDocument();
    expect(screen.getAllByText("Greenhouse").length).toBeGreaterThanOrEqual(2);
  });

  it("moves a card via keyboard/mobile Move to selector and updates reminder interval", async () => {
    const movedCard: TrackerCardPublic = {
      ...APPLIED_CARD,
      stage: "interview",
      no_reply_badge: false,
      reminder_interval_days: null,
    };
    mockApi.PATCH.mockResolvedValueOnce({
      data: { ...APPLIED_CARD, reminder_interval_days: 3 },
      error: null,
      response: { ok: true, status: 200 },
    });
    mockApi.PATCH.mockResolvedValueOnce({
      data: movedCard,
      error: null,
      response: { ok: true, status: 200 },
    });
    mockApi.GET.mockResolvedValue({
      data: INITIAL_ANALYTICS,
      error: null,
      response: { ok: true, status: 200 },
    });

    render(
      <TrackerWorkspace initialBoard={INITIAL_BOARD} initialAnalytics={INITIAL_ANALYTICS} />,
    );

    const reminderSelect = screen.getByLabelText(`Follow-up reminder for ${APPLIED_CARD.title}`);
    fireEvent.change(reminderSelect, { target: { value: "3" } });

    await waitFor(() => {
      expect(mockApi.PATCH).toHaveBeenCalledWith("/api/v1/tracker/{job_id}", {
        params: { path: { job_id: APPLIED_CARD.job_id } },
        body: { reminder_interval_days: 3, update_reminder: true },
      });
    });

    const stageSelect = screen.getByLabelText(`Move stage for ${APPLIED_CARD.title}`);
    fireEvent.change(stageSelect, { target: { value: "interview" } });

    await waitFor(() => {
      expect(mockApi.PATCH).toHaveBeenCalledWith("/api/v1/tracker/{job_id}", {
        params: { path: { job_id: APPLIED_CARD.job_id } },
        body: { stage: "interview", update_reminder: false },
      });
    });
  });

  it("loads InterviewPrepPanel questions and reveals cited confirmed profile fact", async () => {
    mockApi.GET.mockResolvedValueOnce({
      data: PREP_RESPONSE,
      error: null,
      response: { ok: true, status: 200 },
    });

    render(<InterviewPrepPanel jobId={APPLIED_CARD.job_id} />);

    fireEvent.click(screen.getByRole("button", { name: /Load interview prep/i }));

    await waitFor(() => {
      expect(
        screen.getByText("How did you structure database transactions in your Python project?"),
      ).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /API Gateway/i }));
    expect(
      screen.getByText("Built async FastAPI service with PostgreSQL pooling."),
    ).toBeInTheDocument();
  });
});
