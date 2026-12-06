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
  usePathname: () => "/notifications",
  useRouter: () => ({ replace: vi.fn(), refresh: vi.fn() }),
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

import { AppShell } from "@/components/app-shell";
import { NotificationsCenter } from "@/components/notifications-center";
import { Providers } from "@/components/providers";
import { apiClient, type NotificationPublic, type UserPublic } from "@/lib/api-client";
import { MOCK_NOTIFICATION_LIST_RESPONSE, MOCK_NOTIFICATIONS } from "@/lib/mocks/notifications-m8";
import { groupNotificationsByDay } from "@/lib/notification-format";

const mockApi = apiClient as unknown as {
  GET: ReturnType<typeof vi.fn>;
  POST: ReturnType<typeof vi.fn>;
};

const TEST_USER: UserPublic = {
  id: "11111111-1111-4111-8111-111111111111",
  email: "hero@example.edu",
  full_name: "Hero Student",
  timezone: "Asia/Kolkata",
  email_verified: true,
  consent_version: "v1",
  consent_at: "2026-12-01T00:00:00Z",
  created_at: "2026-12-01T00:00:00Z",
};

describe("notification-format", () => {
  it("groups notifications cleanly by Today, Yesterday, and earlier IST dates", () => {
    const now = new Date("2026-12-06T12:00:00Z"); // 17:30 IST on Dec 6
    const groups = groupNotificationsByDay(MOCK_NOTIFICATIONS, "Asia/Kolkata", now);
    expect(groups.map((g) => g.label)).toEqual(["Today", "Yesterday"]);
    expect(groups[0]?.items).toHaveLength(2);
    expect(groups[1]?.items).toHaveLength(1);
  });
});

describe("NotificationsCenter & AppShell unread badge", () => {
  beforeEach(() => {
    mockApi.GET.mockReset();
    mockApi.POST.mockReset();
  });

  it("renders plain text safely without executing XSS scripts and strips javascript URLs", () => {
    const xssItem: NotificationPublic = {
      id: "99999999-9999-4999-8999-999999999999",
      job_id: null,
      kind: "new_strong_match",
      channel: "inapp",
      status: "sent",
      payload_json: {
        title: "Intern <script>window.__xss=1</script>",
        company: "Acme Corp",
        final_score: 64,
        priority: "good_fit",
        reasons: ["Python match <img src=x onerror=alert(1)>"],
        apply_url: "javascript:alert(1)",
      },
      scheduled_for: "2026-12-06T03:00:00Z",
      sent_at: "2026-12-06T03:00:00Z",
      read_at: null,
      created_at: "2026-12-06T03:00:00Z",
    };

    const { container } = render(
      <NotificationsCenter
        initialData={{
          items: [xssItem],
          total: 1,
          unread_count: 1,
          limit: 30,
          offset: 0,
          has_more: false,
        }}
        initialErrorStatus={null}
      />,
    );

    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(screen.queryByRole("link", { name: /Apply directly/i })).toBeNull();
    expect(screen.getByText(/Listing closed or removed/i)).toBeInTheDocument();
    expect(screen.getByText(/Intern <script>window\.__xss=1<\/script>/)).toBeInTheDocument();
  });

  it("marks one read and marks all read optimistically while syncing AppShell badges", async () => {
    mockApi.POST.mockResolvedValueOnce({
      data: {
        notification: { ...MOCK_NOTIFICATIONS[0]!, read_at: "2026-12-06T06:30:00Z" },
        unread_count: 1,
      },
      error: undefined,
      response: new Response(null, { status: 200 }),
    });
    mockApi.POST.mockResolvedValueOnce({
      data: { marked_count: 1, unread_count: 0 },
      error: undefined,
      response: new Response(null, { status: 200 }),
    });

    render(
      <Providers>
        <AppShell initialUser={TEST_USER} initialUnreadCount={2}>
          <NotificationsCenter
            initialData={MOCK_NOTIFICATION_LIST_RESPONSE}
            initialErrorStatus={null}
            timezone="Asia/Kolkata"
            emailVerified
          />
        </AppShell>
      </Providers>,
    );

    expect(screen.getByTestId("sidebar-unread-badge")).toHaveTextContent("2");
    expect(screen.getByTestId("mobile-unread-badge")).toHaveTextContent("2");

    const markButtons = screen.getAllByRole("button", { name: /Mark read/i });
    fireEvent.click(markButtons[0]!);

    await waitFor(() => {
      expect(screen.getByTestId("sidebar-unread-badge")).toHaveTextContent("1");
    });

    fireEvent.click(screen.getByRole("button", { name: /Mark all read/i }));

    await waitFor(() => {
      expect(screen.queryByTestId("sidebar-unread-badge")).toBeNull();
      expect(screen.queryByTestId("mobile-unread-badge")).toBeNull();
    });
  });

  it("renders error banner and retries on API reload", async () => {
    mockApi.GET.mockResolvedValueOnce({
      data: MOCK_NOTIFICATION_LIST_RESPONSE,
      error: undefined,
      response: new Response(null, { status: 200 }),
    });

    render(
      <NotificationsCenter
        initialData={null}
        initialErrorStatus={503}
        timezone="Asia/Kolkata"
        emailVerified={false}
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent(/Could not load alerts/i);
    fireEvent.click(screen.getByRole("button", { name: /Try again/i }));

    await waitFor(() => {
      expect(screen.getByText(/Software Engineer Intern \(Backend Platforms\)/i)).toBeVisible();
    });
  });

  it("syncs AppShell unread badge when NotificationsCenter mounts after soft navigation", async () => {
    mockApi.GET.mockResolvedValueOnce({
      data: { ...MOCK_NOTIFICATION_LIST_RESPONSE, unread_count: 3 },
      error: undefined,
      response: new Response(null, { status: 200 }),
    });

    render(
      <Providers>
        <AppShell initialUser={TEST_USER} initialUnreadCount={0}>
          <NotificationsCenter
            initialData={{ ...MOCK_NOTIFICATION_LIST_RESPONSE, unread_count: 3 }}
            initialErrorStatus={null}
            timezone="Asia/Kolkata"
            emailVerified
          />
        </AppShell>
      </Providers>,
    );

    await waitFor(() => {
      expect(screen.getByTestId("sidebar-unread-badge")).toHaveTextContent("3");
      expect(screen.getByTestId("mobile-unread-badge")).toHaveTextContent("3");
    });
  });
});
