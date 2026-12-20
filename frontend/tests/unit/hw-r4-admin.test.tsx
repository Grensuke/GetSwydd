import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("sonner", () => ({
  Toaster: () => null,
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

const mockPush = vi.fn();
const mockRefresh = vi.fn();
vi.mock("next/navigation", () => ({
  usePathname: () => "/admin",
  useRouter: () => ({ push: mockPush, refresh: mockRefresh }),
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

import { AdminWorkspace } from "@/components/admin-workspace";
import { AppShell } from "@/components/app-shell";
import { FlagJobButton } from "@/components/flag-job-button";
import { Providers } from "@/components/providers";
import {
  apiClient,
  type AdminAuditLogListResponse,
  type AdminFlagListResponse,
  type AdminOverviewResponse,
  type UserPublic,
} from "@/lib/api-client";

const mockApi = apiClient as unknown as {
  GET: ReturnType<typeof vi.fn>;
  POST: ReturnType<typeof vi.fn>;
};

const ADMIN_USER: UserPublic = {
  id: "11111111-1111-4111-8111-111111111111",
  email: "moderator@example.com",
  full_name: "System Moderator",
  timezone: "Asia/Kolkata",
  role: "admin",
  ui_language: "en",
  email_verified: true,
  consent_version: "2026-12-01-v3",
  consent_at: "2026-12-01T10:00:00Z",
  created_at: "2026-12-01T10:00:00Z",
};

const OVERVIEW: AdminOverviewResponse = {
  total_shared_jobs: 540,
  active_shared_jobs: 520,
  inactive_shared_jobs: 20,
  open_flags_count: 1,
  resolved_flags_count: 4,
  total_candidates: 18,
  total_admins: 1,
  jobs_by_source: [
    { source_kind: "greenhouse", source_label: "Greenhouse", active_count: 295, inactive_count: 5 },
  ],
  recent_pipeline_runs: [],
};

const FLAGS: AdminFlagListResponse = {
  total: 1,
  items: [
    {
      id: "ffffffff-ffff-4fff-8fff-ffffffffffff",
      job_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
      job_title: "SWE Intern",
      company: "Synthetic Labs",
      source_kind: "greenhouse",
      source_label: "Greenhouse",
      apply_url: "https://boards.greenhouse.io/synthetic/jobs/101",
      job_is_active: true,
      reason: "broken_link",
      details_sanitized: "Apply form returns 404.",
      status: "open",
      resolution_action: null,
      resolution_note: null,
      reviewed_at: null,
      created_at: "2026-12-19T09:00:00Z",
    },
  ],
};

const AUDIT_LOGS: AdminAuditLogListResponse = {
  total: 1,
  items: [
    {
      id: "99999999-9999-4999-8999-999999999999",
      user_id: ADMIN_USER.id,
      event: "job.flagged",
      meta_json: { job_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", reason: "broken_link" },
      created_at: "2026-12-19T09:00:00Z",
    },
  ],
};

describe("R4 FlagJobButton, AppShell nav & AdminWorkspace", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("shows FlagJobButton only on shared jobs and hides it on private captures", () => {
    const { rerender } = render(
      <FlagJobButton jobId="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa" visibility="private" />,
    );
    expect(screen.queryByRole("button", { name: /Report listing issue/i })).not.toBeInTheDocument();

    rerender(<FlagJobButton jobId="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa" visibility="shared" />);
    expect(screen.getByRole("button", { name: /Report listing issue/i })).toBeInTheDocument();
  });

  it("submits a shared job flag via dialog", async () => {
    mockApi.POST.mockResolvedValueOnce({
      data: { id: "flag-1", status: "open" },
      error: null,
      response: { ok: true, status: 201 },
    });

    render(<FlagJobButton jobId="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa" visibility="shared" />);

    fireEvent.click(screen.getByRole("button", { name: /Report listing issue/i }));
    fireEvent.change(screen.getByLabelText(/Optional details/i), {
      target: { value: "Dead link" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Submit report/i }));

    await waitFor(() => {
      expect(mockApi.POST).toHaveBeenCalledWith("/api/v1/jobs/{job_id}/flag", {
        params: { path: { job_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa" } },
        body: { reason: "expired", details: "Dead link" },
      });
    });
  });

  it("renders Tracker and Admin links in AppShell for admin user while keeping Alerts untouched", () => {
    render(
      <Providers>
        <AppShell initialUser={ADMIN_USER} initialUnreadCount={2}>
          <div>Child</div>
        </AppShell>
      </Providers>,
    );

    expect(screen.getAllByRole("link", { name: /Tracker/i }).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByRole("link", { name: /Alerts/i }).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByRole("link", { name: /Admin/i }).length).toBeGreaterThanOrEqual(1);
  });

  it("renders AdminWorkspace restricted view for candidate and resolves flags for admin", async () => {
    const restrictedView = render(<AdminWorkspace restricted />);
    expect(screen.getByText(/Admin access required/i)).toBeInTheDocument();
    restrictedView.unmount();

    const firstFlag = FLAGS.items[0]!;
    mockApi.POST.mockResolvedValueOnce({
      data: { ...firstFlag, status: "resolved", job_is_active: false },
      error: null,
      response: { ok: true, status: 200 },
    });
    mockApi.GET.mockImplementation(async (path: string) => {
      if (path === "/api/v1/admin/overview") {
        return { data: OVERVIEW, error: null, response: { ok: true, status: 200 } };
      }
      if (path === "/api/v1/admin/audit-logs") {
        return { data: AUDIT_LOGS, error: null, response: { ok: true, status: 200 } };
      }
      return { data: { items: [], total: 0 }, error: null, response: { ok: true, status: 200 } };
    });

    render(
      <AdminWorkspace
        initialOverview={OVERVIEW}
        initialFlags={FLAGS}
        initialAuditLogs={AUDIT_LOGS}
      />,
    );

    expect(screen.getByText(/Zero-PII boundary active/i)).toBeInTheDocument();
    expect(screen.getByText("SWE Intern")).toBeInTheDocument();
    expect(screen.getByText("job.flagged")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Deactivate job/i }));
    await waitFor(() => {
      expect(mockApi.POST).toHaveBeenCalledWith("/api/v1/admin/flags/{flag_id}/resolve", {
        params: { path: { flag_id: firstFlag.id } },
        body: { action: "deactivate_job", note: null },
      });
    });
  });
});
