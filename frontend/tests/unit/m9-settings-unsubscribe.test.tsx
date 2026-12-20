import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const replaceMock = vi.fn();
const refreshMock = vi.fn();
let currentSearchParams = new URLSearchParams("token=unsubcheck");

vi.mock("sonner", () => ({
  Toaster: () => null,
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: replaceMock, refresh: refreshMock, push: vi.fn() }),
  useSearchParams: () => currentSearchParams,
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

import { SettingsForm } from "@/components/settings-form";
import { UnsubscribePanel } from "@/components/unsubscribe-panel";
import { apiClient, type UserPublic } from "@/lib/api-client";

const mockApi = apiClient as unknown as {
  GET: ReturnType<typeof vi.fn>;
  POST: ReturnType<typeof vi.fn>;
  DELETE: ReturnType<typeof vi.fn>;
};

const TEST_USER: UserPublic = {
  id: "11111111-1111-4111-8111-111111111111",
  email: "hero@example.com",
  full_name: "Hero Student",
  timezone: "Asia/Kolkata",
  role: "candidate",
  ui_language: "en",
  email_verified: true,
  consent_version: "2026-12-01-v2",
  consent_at: "2026-12-01T10:00:00Z",
  created_at: "2026-12-01T10:00:00Z",
};

function renderWithQuery(ui: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return { client, ...render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>) };
}

describe("M9 Settings export, account delete & safe unsubscribe", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    currentSearchParams = new URLSearchParams("token=unsubcheck");
    URL.createObjectURL = vi.fn(() => "blob:mock-export");
    URL.revokeObjectURL = vi.fn();
  });

  it("downloads portable JSON export when clicking Download my data (JSON)", async () => {
    mockApi.GET.mockResolvedValueOnce({
      data: {
        exported_at: "2026-12-06T08:00:00Z",
        user: { id: TEST_USER.id, email: TEST_USER.email },
        preferences: null,
        resumes: [],
        profiles: [],
        job_statuses: [],
        matches: [],
        notifications: [],
      },
      response: { ok: true, status: 200 },
    });

    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    renderWithQuery(<SettingsForm initialUser={TEST_USER} />);

    fireEvent.click(screen.getByRole("button", { name: /Download my data/i }));

    await waitFor(() => {
      expect(mockApi.GET).toHaveBeenCalledWith("/api/v1/me/export");
      expect(clickSpy).toHaveBeenCalledTimes(1);
    });
    clickSpy.mockRestore();
  });

  it("requires password and DELETE confirmation before erasing account and surfaces wrong-password error", async () => {
    mockApi.DELETE.mockResolvedValueOnce({
      error: { error: { code: "INVALID_CREDENTIALS", message: "Incorrect password." } },
      response: { ok: false, status: 401 },
    }).mockResolvedValueOnce({
      data: { message: "Deleted" },
      response: { ok: true, status: 200 },
    });

    const { client } = renderWithQuery(<SettingsForm initialUser={TEST_USER} />);
    client.setQueryData(["me"], TEST_USER);

    fireEvent.click(screen.getByRole("button", { name: /Delete my account/i }));

    const pwInput = screen.getByLabelText(/Current password/i);
    const confirmInput = screen.getByLabelText(/Confirmation text/i);
    fireEvent.change(pwInput, { target: { value: "WrongPass" } });
    fireEvent.change(confirmInput, { target: { value: "DELETE" } });
    fireEvent.click(screen.getByRole("button", { name: /Permanently delete account/i }));

    expect(await screen.findByText("Incorrect password.")).toBeInTheDocument();
    expect(replaceMock).not.toHaveBeenCalled();

    fireEvent.change(pwInput, { target: { value: "StrongPass#123" } });
    fireEvent.click(screen.getByRole("button", { name: /Permanently delete account/i }));

    await waitFor(() => {
      expect(mockApi.DELETE).toHaveBeenLastCalledWith("/api/v1/me", {
        body: { password: "StrongPass#123", confirmation: "DELETE" },
      });
      expect(replaceMock).toHaveBeenCalledWith("/signup");
    });
    expect(client.getQueryData(["me"])).toBeUndefined();
  });

  it("never mutates on GET /unsubscribe render and POSTs only on explicit button click", async () => {
    mockApi.POST.mockResolvedValueOnce({
      data: { message: "Email notifications have been turned off." },
      response: { ok: true, status: 200 },
    });

    render(<UnsubscribePanel />);
    expect(mockApi.POST).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: /Unsubscribe from emails/i }));

    await waitFor(() => {
      expect(mockApi.POST).toHaveBeenCalledWith("/api/v1/notifications/unsubscribe", {
        params: { query: { token: "unsubcheck" } },
      });
    });
    expect(await screen.findByText(/Email notifications have been turned off/i)).toBeInTheDocument();
  });

  it("shows missing-token alert when /unsubscribe has no token query param", () => {
    currentSearchParams = new URLSearchParams("");
    render(<UnsubscribePanel />);
    expect(screen.getByText(/Missing unsubscribe token/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Unsubscribe from emails/i })).toBeNull();
  });
});
