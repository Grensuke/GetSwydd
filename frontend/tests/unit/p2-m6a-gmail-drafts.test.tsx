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

import { GmailDraftSection } from "@/components/gmail-draft-section";
import { apiClient, type GmailDraftStateResponse } from "@/lib/api-client";

const mockApi = apiClient as unknown as {
  GET: ReturnType<typeof vi.fn>;
  POST: ReturnType<typeof vi.fn>;
};

const INITIAL_DRAFT: GmailDraftStateResponse = {
  job_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
  application_id: null,
  dispatch_id: null,
  dispatch_status: null,
  recipient_email: "",
  recipient_source: "manual_typed",
  recipient_unverified: true,
  recipient_warnings: [
    "Unverified recipient address: manually typed email addresses are not verified.",
  ],
  duplicate_recipient_matches: [],
  same_recipient_policy: "warn",
  same_recipient_cooldown_days: 14,
  same_recipient_blocked: false,
  subject: "Application for Backend Intern - Hero",
  body_text: "Dear Hiring Team,\nApplying for Backend Intern at Razorpay.",
  attach_resume: false,
  attachment: null,
  available_resume: {
    resume_id: "11111111-1111-4111-8111-111111111111",
    filename: "hero_cv.pdf",
    content_type: "application/pdf",
    size_bytes: 2048,
    content_sha256: "f".repeat(64),
  },
  payload_hmac_sha256: null,
  open_in_gmail_url:
    "https://mail.google.com/mail/?view=cm&fs=1&su=Application+for+Backend+Intern+-+Hero",
  compose_body_truncated: false,
  enable_gmail_send: false,
  required_consent_version: "2026-12-15-v3",
  approved_at: null,
  approval_logs: [],
};

describe("P2-M6a GmailDraftSection", () => {
  beforeEach(() => {
    mockApi.GET.mockReset();
    mockApi.POST.mockReset();
  });

  it("defaults attach_resume off, warns on unverified/duplicate recipient, previews file size/hash, and logs gmail_send_approved", async () => {
    const approvedSpy = vi.fn();

    mockApi.GET.mockResolvedValueOnce({
      data: INITIAL_DRAFT,
      error: undefined,
      response: new Response(null, { status: 200 }),
    });

    const preparedState: GmailDraftStateResponse = {
      ...INITIAL_DRAFT,
      dispatch_id: "22222222-2222-4222-8222-222222222222",
      dispatch_status: "prepared",
      recipient_email: "talent@razorpay.com",
      recipient_unverified: true,
      recipient_warnings: [
        "Unverified recipient address: manually typed email addresses are not verified.",
        "Recipient domain differs from posting host.",
      ],
      duplicate_recipient_matches: [
        {
          job_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
          job_title: "Platform Intern",
          company: "Other Co",
          status: "approved",
          created_at: "2026-12-15T12:00:00Z",
          message: "Already contacted within 14 days.",
        },
      ],
      attach_resume: true,
      attachment: {
        resume_id: "11111111-1111-4111-8111-111111111111",
        filename: "hero_cv.pdf",
        content_type: "application/pdf",
        size_bytes: 2048,
        content_sha256: "e".repeat(64),
      },
      payload_hmac_sha256: "d".repeat(64),
      open_in_gmail_url:
        "https://mail.google.com/mail/?view=cm&fs=1&to=talent%40razorpay.com",
    };

    const approvedState: GmailDraftStateResponse = {
      ...preparedState,
      dispatch_status: "approved",
      approved_at: "2026-12-16T08:00:00Z",
    };

    mockApi.POST.mockResolvedValueOnce({
      data: preparedState,
      error: undefined,
      response: new Response(null, { status: 200 }),
    });
    mockApi.POST.mockResolvedValueOnce({
      data: approvedState,
      error: undefined,
      response: new Response(null, { status: 200 }),
    });

    render(<GmailDraftSection jobId={INITIAL_DRAFT.job_id} onDraftApproved={approvedSpy} />);

    await waitFor(() => {
      expect(screen.getByText(/Unverified recipient address/i)).toBeInTheDocument();
    });

    // Attach resume defaults STRICTLY OFF
    const attachBox = screen.getByRole("checkbox", { name: /Attach my active resume/i });
    expect(attachBox).not.toBeChecked();
    expect(screen.getByText(/hero_cv\.pdf/i)).toBeInTheDocument();
    expect(screen.getByText(/2\.0 KB/i)).toBeInTheDocument();

    // Open in Gmail is always available
    const gmailLink = screen.getByRole("link", { name: /Open in Gmail/i });
    expect(gmailLink).toHaveAttribute(
      "href",
      expect.stringContaining("https://mail.google.com/mail/?"),
    );

    // Edit recipient and opt-in resume attachment -> Prepare
    fireEvent.change(screen.getByLabelText(/Recipient email/i), {
      target: { value: "talent@razorpay.com" },
    });
    fireEvent.click(attachBox);
    fireEvent.click(screen.getByRole("button", { name: /Prepare & freeze email draft/i }));

    await waitFor(() => {
      expect(screen.getByText(/Verified attachment locked into approval hash/i)).toBeInTheDocument();
      expect(screen.getByText(/Platform Intern at Other Co/i)).toBeInTheDocument();
    });

    // Approve requires review + unverified ack + duplicate ack
    fireEvent.click(screen.getByRole("button", { name: /Approve email payload/i }));
    expect(mockApi.POST).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("checkbox", { name: /I reviewed recipient/i }));
    fireEvent.click(screen.getByRole("checkbox", { name: /I verified this manually typed/i }));
    fireEvent.click(screen.getByRole("checkbox", { name: /I reviewed the prior draft/i }));
    fireEvent.click(screen.getByRole("button", { name: /Approve email payload/i }));

    await waitFor(() => {
      expect(screen.getByText(/Approved \(not sent yet\)/i)).toBeInTheDocument();
      expect(approvedSpy).toHaveBeenCalledTimes(1);
    });
  });
});
