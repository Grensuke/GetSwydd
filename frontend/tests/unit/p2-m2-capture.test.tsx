import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CaptureWorkspace } from "@/components/capture-workspace";
import { OpportunityCard } from "@/components/opportunity-card";
import { OpportunityDetailPanel } from "@/components/opportunity-detail-panel";
import { SavedJobsWorkspace } from "@/components/saved-jobs-workspace";
import {
  MOCK_JOB_DETAIL,
  MOCK_MATCH_ITEMS,
  MOCK_SAVED_JOBS_RESPONSE,
} from "@/lib/mocks/matches-m7";

const postMock = vi.fn();

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: {
      ...actual.apiClient,
      POST: (...args: unknown[]) => postMock(...args),
    },
  };
});

describe("P2-M2 Student Capture UI, Null Link & Delete Controls", () => {
  beforeEach(() => {
    postMock.mockReset();
  });

  it("extracts editable preview with duplicate banner and confirms private capture", async () => {
    postMock
      .mockResolvedValueOnce({
        data: {
          title: "Backend Engineering Intern",
          company: "KaveriCloud",
          location: "Bengaluru",
          location_raw: "Bengaluru",
          is_remote: false,
          opportunity_type: "internship",
          apply_url: null,
          source_label: "Added by you",
          description_text: "Python FastAPI PostgreSQL backend internship in Bengaluru.",
          deadline: "2026-12-28",
          deadline_source: "llm_extracted",
          stipend_min: 30000,
          stipend_max: 35000,
          salary_min: null,
          salary_max: null,
          currency: "INR",
          compensation_period: "monthly",
          required_skills: ["Python", "FastAPI"],
          preferred_skills: [],
          min_grad_year: 2027,
          max_grad_year: 2027,
          min_experience_years: 0,
          used_llm: true,
          llm_fallback_reason: null,
          duplicate_match: null,
          preview_remaining_today: 29,
          captures_remaining_today: 10,
        },
        error: null,
        response: { ok: true, status: 200 },
      })
      .mockResolvedValueOnce({
        data: {
          job_id: "99999999-9999-4999-8999-999999999999",
          title: "Backend Engineering Intern",
          company: "KaveriCloud",
          source_label: "Added by you",
          visibility: "private",
          origin: "user_capture",
          matched_immediately: true,
          saved_to_tracker: true,
          already_existed: false,
          duplicate_kind: null,
          message: "Added privately to your GetSwydd workspace.",
          captures_remaining_today: 9,
        },
        error: null,
        response: { ok: true, status: 201 },
      });

    render(<CaptureWorkspace />);

    const textarea = screen.getByLabelText(/Posting text/i);
    fireEvent.change(textarea, {
      target: {
        value:
          "Role: Backend Engineering Intern at KaveriCloud Bengaluru. Build Python FastAPI APIs with PostgreSQL for 2027 students. Stipend Rs 30,000/month.",
      },
    });
    fireEvent.click(screen.getByRole("button", { name: /Extract & preview fields/i }));

    await waitFor(() => {
      expect(screen.getByTestId("capture-preview-form")).toBeInTheDocument();
    });
    expect(screen.getByDisplayValue("Backend Engineering Intern")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Save & match opening/i }));

    await waitFor(() => {
      expect(screen.getByTestId("capture-success-card")).toBeInTheDocument();
    });
    expect(screen.getByText(/View opening details/i)).toBeInTheDocument();
    expect(screen.queryByTestId("capture-filter-rejection-banner")).toBeNull();
  });

  it("shows friendly filter rejection reason with /settings link when capture does not match", async () => {
    postMock
      .mockResolvedValueOnce({
        data: {
          title: "Mumbai Backend Intern",
          company: "CoastLabs",
          location: "Mumbai",
          location_raw: "Mumbai",
          is_remote: false,
          opportunity_type: "internship",
          apply_url: null,
          source_label: "Added by you",
          description_text: "Python FastAPI backend internship in Mumbai.",
          deadline: null,
          deadline_source: "none",
          stipend_min: 30000,
          stipend_max: 35000,
          salary_min: null,
          salary_max: null,
          currency: "INR",
          compensation_period: "monthly",
          required_skills: ["Python", "FastAPI"],
          preferred_skills: [],
          min_grad_year: 2027,
          max_grad_year: 2027,
          min_experience_years: 0,
          used_llm: true,
          llm_fallback_reason: null,
          duplicate_match: null,
          preview_remaining_today: 28,
          captures_remaining_today: 9,
        },
        error: null,
        response: { ok: true, status: 200 },
      })
      .mockResolvedValueOnce({
        data: {
          job_id: "55555555-5555-4555-8555-555555555555",
          title: "Mumbai Backend Intern",
          company: "CoastLabs",
          source_label: "Added by you",
          visibility: "private",
          origin: "user_capture",
          matched_immediately: false,
          filter_rejection_reason: "location_mismatch",
          filter_rejection_message:
            "Filtered out by your preferred cities or remote settings.",
          saved_to_tracker: true,
          already_existed: false,
          duplicate_kind: null,
          message: "Added privately to your GetSwydd workspace.",
          captures_remaining_today: 8,
        },
        error: null,
        response: { ok: true, status: 201 },
      });

    render(<CaptureWorkspace />);

    fireEvent.change(screen.getByLabelText(/Posting text/i), {
      target: {
        value:
          "Mumbai Backend Intern at CoastLabs building Python FastAPI microservices for 2027 batch.",
      },
    });
    fireEvent.click(screen.getByRole("button", { name: /Extract & preview fields/i }));
    await waitFor(() => {
      expect(screen.getByTestId("capture-preview-form")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /Save & match opening/i }));

    await waitFor(() => {
      expect(screen.getByTestId("capture-filter-rejection-banner")).toBeInTheDocument();
    });
    expect(
      screen.getByText(/Filtered out by your preferred cities or remote settings\./i),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Update preferences/i })).toHaveAttribute(
      "href",
      "/settings",
    );
  });

  it("handles null apply_url gracefully and shows Delete opening only for private captures", () => {
    const nullLinkCaptureItem = {
      ...MOCK_MATCH_ITEMS[0]!,
      job: {
        ...MOCK_MATCH_ITEMS[0]!.job,
        apply_url: null,
        origin: "user_capture" as const,
        visibility: "private" as const,
        source_label: "Added by you",
      },
    };
    const privateDetail = {
      ...MOCK_JOB_DETAIL,
      job: nullLinkCaptureItem.job,
      match: nullLinkCaptureItem,
    };
    const sharedDetail = {
      ...MOCK_JOB_DETAIL,
      job: {
        ...MOCK_MATCH_ITEMS[0]!.job,
        visibility: "shared" as const,
      },
    };

    const { rerender } = render(
      <div>
        <OpportunityCard item={nullLinkCaptureItem} onStatusChange={vi.fn()} />
        <OpportunityDetailPanel
          detail={privateDetail}
          onStatusChange={vi.fn()}
          onDeleteCaptured={vi.fn()}
        />
      </div>,
    );

    expect(screen.queryByRole("link", { name: /Apply on company site/i })).toBeNull();
    expect(screen.getByText("No apply link saved")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Delete opening/i })).toBeInTheDocument();
    expect(screen.getAllByText(/Added by you/).length).toBeGreaterThanOrEqual(2);

    rerender(
      <OpportunityDetailPanel
        detail={sharedDetail}
        onStatusChange={vi.fn()}
        onDeleteCaptured={vi.fn()}
      />,
    );
    expect(screen.queryByRole("button", { name: /Delete opening/i })).toBeNull();
  });

  it("renders SavedJobsWorkspace filter rejection chip with /settings link and hides it on matched jobs", () => {
    const baseSaved = MOCK_SAVED_JOBS_RESPONSE.items[0]!;
    const nullPrivateSaved = {
      ...baseSaved,
      status: "saved" as const,
      user_status: "saved" as const,
      match_score: null,
      filter_rejection_reason: "location_mismatch",
      filter_rejection_message: "Filtered out by your preferred cities or remote settings.",
      job: {
        ...baseSaved.job,
        id: "77777777-7777-4777-8777-777777777777",
        title: "Null Link Saved Role",
        company: "NilaLabs",
        apply_url: null,
        origin: "user_capture" as const,
        visibility: "private" as const,
        source_label: "Added by you",
        is_active: true,
      },
    };
    const matchedSaved = {
      ...baseSaved,
      status: "saved" as const,
      user_status: "saved" as const,
      match_score: 78,
      filter_rejection_reason: null,
      filter_rejection_message: null,
      job: {
        ...baseSaved.job,
        id: "66666666-6666-4666-8666-666666666666",
        title: "Matched Captured Role",
        company: "RiverMesh Labs",
        origin: "user_capture" as const,
        visibility: "private" as const,
        source_label: "Added by you",
        is_active: true,
      },
    };

    render(<SavedJobsWorkspace initialItems={[nullPrivateSaved, matchedSaved]} />);

    const nullCard = screen.getByTestId("saved-job-card-77777777-7777-4777-8777-777777777777");
    expect(screen.getByText(/Null Link Saved Role/i)).toBeInTheDocument();
    expect(screen.getAllByText(/Added by you/i).length).toBeGreaterThanOrEqual(2);
    expect(within(nullCard).queryByRole("link", { name: /^Apply$/i })).toBeNull();
    expect(screen.getByRole("button", { name: /Delete Null Link Saved Role/i })).toBeInTheDocument();
    expect(
      screen.getByTestId("saved-filter-reason-77777777-7777-4777-8777-777777777777"),
    ).toHaveTextContent("Filtered out by your preferred cities or remote settings.");
    expect(screen.getByRole("link", { name: /Update preferences/i })).toHaveAttribute(
      "href",
      "/settings",
    );
    expect(
      screen.queryByTestId("saved-filter-reason-66666666-6666-4666-8666-666666666666"),
    ).toBeNull();
  });
});
