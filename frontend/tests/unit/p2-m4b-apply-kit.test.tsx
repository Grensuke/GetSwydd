import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("sonner", () => ({
  Toaster: () => null,
  toast: {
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
      PUT: vi.fn(),
      POST: vi.fn(),
      DELETE: vi.fn(),
    },
  };
});

import { ApplicationAnswersCard } from "@/components/application-answers-card";
import { ApplyKitPanel } from "@/components/apply-kit-panel";
import { apiClient, type ApplicationAnswersPublic, type ApplyKitResponse } from "@/lib/api-client";

const mockApi = apiClient as unknown as {
  GET: ReturnType<typeof vi.fn>;
  PUT: ReturnType<typeof vi.fn>;
  POST: ReturnType<typeof vi.fn>;
};

const EMPTY_ANSWERS: ApplicationAnswersPublic = {
  configured: false,
  phone: null,
  mailing_address: null,
  city: null,
  postal_code: null,
  work_authorization: null,
  work_authorization_note: null,
  notice_period_days: null,
  earliest_join_date: null,
  willing_to_relocate: null,
  cgpa_scale_10: null,
  linkedin_url: null,
  github_url: null,
  portfolio_url: null,
  custom_answers: [],
  consent_version: null,
  required_consent_version: "2026-12-15-v3",
  consent_at: null,
  last_confirmed_at: null,
  undecipherable_fields: [],
};

const BASE_KIT: ApplyKitResponse = {
  job_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
  job_title: "Backend Intern (Campus Notice)",
  company: "Stealth Systems",
  apply_url: null,
  source_attribution: null,
  source_label: "Added by you",
  deadline: "2026-12-30",
  has_confirmed_profile: true,
  answers_configured: true,
  required_consent_version: "2026-12-15-v3",
  undecipherable_fields: [],
  checklist: [
    {
      key: "full_name",
      label: "Full name",
      category: "profile",
      value: "Aarav Mehta",
      is_sensitive: false,
      is_missing: false,
      fix_path: "/profile",
    },
    {
      key: "phone",
      label: "Phone number",
      category: "contact_and_logistics",
      value: "+91 98765 43210",
      is_sensitive: true,
      is_missing: false,
      fix_path: "/settings#application-answers",
    },
    {
      key: "custom_qa:q1",
      label: "Why backend systems?",
      category: "custom_qa",
      value: "Built queues with FastAPI and Postgres.",
      is_sensitive: true,
      is_missing: false,
      fix_path: null,
    },
  ],
  application: null,
  approval_logs: [],
};

describe("P2-M4b ApplicationAnswersCard & ApplyKitPanel", () => {
  beforeEach(() => {
    mockApi.GET.mockReset();
    mockApi.PUT.mockReset();
    mockApi.POST.mockReset();
    Object.assign(navigator, {
      clipboard: { writeText: vi.fn().mockResolvedValue(undefined) },
    });
  });

  it("enforces consent checkbox, adds custom Q&A, and saves encrypted answers", async () => {
    mockApi.GET.mockResolvedValueOnce({
      data: EMPTY_ANSWERS,
      error: undefined,
      response: new Response(null, { status: 200 }),
    });
    mockApi.PUT.mockResolvedValueOnce({
      data: {
        ...EMPTY_ANSWERS,
        configured: true,
        phone: "+91 98765 43210",
        city: "Bengaluru",
        consent_version: "2026-12-15-v3",
        custom_answers: [
          {
            id: "qa-1",
            question_hash: "12345678",
            question_label: "Why this team?",
            answer_text: "Low-latency infra experience.",
            last_confirmed_at: "2026-12-15T10:00:00Z",
          },
        ],
      },
      error: undefined,
      response: new Response(null, { status: 200 }),
    });

    render(<ApplicationAnswersCard />);

    await waitFor(() => {
      expect(screen.getByText(/Not configured/i)).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText(/Phone number/i), {
      target: { value: "+91 98765 43210" },
    });
    fireEvent.change(screen.getByLabelText(/Current city/i), {
      target: { value: "Bengaluru" },
    });

    fireEvent.click(screen.getByRole("button", { name: /Add Q&A/i }));
    fireEvent.change(screen.getByLabelText(/Question 1/i), {
      target: { value: "Why this team?" },
    });
    fireEvent.change(screen.getByLabelText(/Reusable answer 1/i), {
      target: { value: "Low-latency infra experience." },
    });

    // Submitting without consent must block locally
    fireEvent.click(screen.getByRole("button", { name: /Save Apply Kit answers/i }));
    expect(
      screen.getByText(/Please tick the Apply Kit encryption & privacy consent checkbox/i),
    ).toBeInTheDocument();
    expect(mockApi.PUT).not.toHaveBeenCalled();

    // Check consent and save
    fireEvent.click(screen.getByRole("checkbox", { name: /I confirm these application details/i }));
    fireEvent.click(screen.getByRole("button", { name: /Save Apply Kit answers/i }));

    await waitFor(() => {
      expect(mockApi.PUT).toHaveBeenCalledTimes(1);
      expect(screen.getByText(/Saved \(2026-12-15-v3\)/i)).toBeInTheDocument();
    });
  });

  it("renders key-loss alert when undecipherable_fields is present", async () => {
    mockApi.GET.mockResolvedValueOnce({
      data: {
        ...EMPTY_ANSWERS,
        configured: true,
        consent_version: "2026-12-15-v3",
        undecipherable_fields: ["phone", "mailing_address"],
      },
      error: undefined,
      response: new Response(null, { status: 200 }),
    });

    render(<ApplicationAnswersCard />);
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/phone, mailing_address/i);
    });
  });

  it("handles null apply_url, copies fields, marks applied with HMAC log, and supports undo", async () => {
    const syncSpy = vi.fn();
    mockApi.GET.mockImplementation(async (path: string) => {
      if (path.endsWith("/gmail")) {
        return {
          data: null,
          error: undefined,
          response: new Response(null, { status: 200 }),
        };
      }
      return {
        data: BASE_KIT,
        error: undefined,
        response: new Response(null, { status: 200 }),
      };
    });

    const submittedKit: ApplyKitResponse = {
      ...BASE_KIT,
      application: {
        id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
        job_id: BASE_KIT.job_id,
        profile_id: null,
        resume_id: null,
        status: "submitted",
        provider_kind: "guided_form",
        target_apply_url: null,
        answers_snapshot_json: { checked_keys: ["phone"], cover_note: "Done" },
        approved_at: "2026-12-15T10:05:00Z",
        submitted_at: "2026-12-15T10:05:00Z",
        cancelled_at: null,
        created_at: "2026-12-15T10:05:00Z",
        updated_at: "2026-12-15T10:05:00Z",
      },
      approval_logs: [
        {
          id: "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
          application_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
          event_type: "manual_applied_confirmation",
          profile_id: null,
          resume_id: null,
          target_apply_url: null,
          payload_hmac_sha256: "a".repeat(64),
          explicit_consent_version: "2026-12-15-v3",
          note: "Campus portal",
          approved_at: "2026-12-15T10:05:00Z",
        },
      ],
    };

    const undoneKit: ApplyKitResponse = {
      ...submittedKit,
      application: {
        ...submittedKit.application!,
        status: "draft",
        submitted_at: null,
      },
      approval_logs: [
        ...(submittedKit.approval_logs ?? []),
        {
          id: "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
          application_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
          event_type: "manual_applied_undone",
          profile_id: null,
          resume_id: null,
          target_apply_url: null,
          payload_hmac_sha256: "b".repeat(64),
          explicit_consent_version: "2026-12-15-v3",
          note: "Need update",
          approved_at: "2026-12-15T10:06:00Z",
        },
      ],
    };

    mockApi.POST.mockResolvedValueOnce({
      data: submittedKit,
      error: undefined,
      response: new Response(null, { status: 200 }),
    });
    mockApi.POST.mockResolvedValueOnce({
      data: undoneKit,
      error: undefined,
      response: new Response(null, { status: 200 }),
    });

    render(<ApplyKitPanel jobId={BASE_KIT.job_id} onUserStatusSynced={syncSpy} />);

    await waitFor(() => {
      expect(screen.getByText(/No apply link saved/i)).toBeInTheDocument();
    });

    // Copy phone field
    fireEvent.click(screen.getByRole("button", { name: /Copy Phone number/i }));
    await waitFor(() => {
      expect(navigator.clipboard.writeText).toHaveBeenCalledWith("+91 98765 43210");
    });

    // Requires explicit confirmation checkbox before mark-applied API call
    fireEvent.click(screen.getByRole("button", { name: /Mark as applied/i }));
    expect(
      screen.getByText(/Tick the confirmation box first to verify you reviewed and submitted\./i),
    ).toBeInTheDocument();
    expect(mockApi.POST).not.toHaveBeenCalled();

    // Confirm and Mark as applied
    fireEvent.click(screen.getByRole("checkbox", { name: /I reviewed my details/i }));
    fireEvent.click(screen.getByRole("button", { name: /Mark as applied/i }));

    await waitFor(() => {
      expect(screen.getByText(/Recorded as applied/i)).toBeInTheDocument();
      expect(screen.getByText(/Marked as applied/i)).toBeInTheDocument();
      expect(syncSpy).toHaveBeenCalledWith("applied");
    });

    // Undo mark-as-applied preserves history and appends undo event
    fireEvent.click(screen.getByRole("button", { name: /Undo mark as applied/i }));
    fireEvent.change(screen.getByLabelText(/Reason \(appends a new undo event/i), {
      target: { value: "Need update" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Confirm undo/i }));

    await waitFor(() => {
      expect(screen.getByText(/Mark-as-applied undone/i)).toBeInTheDocument();
      expect(syncSpy).toHaveBeenCalledWith("saved");
    });
  });
});
