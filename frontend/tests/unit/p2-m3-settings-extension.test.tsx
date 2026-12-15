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
      POST: vi.fn(),
      DELETE: vi.fn(),
    },
  };
});

import { ExtensionConnectionCard } from "@/components/extension-connection-card";
import { apiClient, type ExtensionTokenPublic } from "@/lib/api-client";

const mockApi = apiClient as unknown as {
  GET: ReturnType<typeof vi.fn>;
  POST: ReturnType<typeof vi.fn>;
  DELETE: ReturnType<typeof vi.fn>;
};

const ACTIVE_TOKEN: ExtensionTokenPublic = {
  id: "11111111-1111-4111-8111-111111111111",
  name: "Laptop Chrome",
  token_prefix: "gsw_ext_demo1234",
  scopes: ["capture:write"],
  created_at: "2026-12-14T10:00:00Z",
  expires_at: "2027-03-14T10:00:00Z",
  last_used_at: null,
  revoked_at: null,
  is_active: true,
};

describe("ExtensionConnectionCard in Settings", () => {
  beforeEach(() => {
    mockApi.GET.mockReset();
    mockApi.POST.mockReset();
    mockApi.DELETE.mockReset();
  });

  it("creates, reveals once, lists, and revokes an extension token cleanly", async () => {
    mockApi.GET.mockResolvedValueOnce({
      data: { items: [], max_active_tokens: 5 },
      error: undefined,
      response: new Response(null, { status: 200 }),
    });
    mockApi.POST.mockResolvedValueOnce({
      data: {
        token: ACTIVE_TOKEN,
        raw_token: "gsw_ext_secret_once_only_token_value",
      },
      error: undefined,
      response: new Response(null, { status: 201 }),
    });
    mockApi.DELETE.mockResolvedValueOnce({
      data: {
        ...ACTIVE_TOKEN,
        revoked_at: "2026-12-14T10:05:00Z",
        is_active: false,
      },
      error: undefined,
      response: new Response(null, { status: 200 }),
    });

    render(<ExtensionConnectionCard />);

    await waitFor(() => {
      expect(screen.getByText(/No extension tokens issued yet/i)).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText(/Device label/i), {
      target: { value: "Laptop Chrome" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Create extension token/i }));

    await waitFor(() => {
      expect(screen.getByTestId("extension-token-reveal")).toHaveTextContent(
        "gsw_ext_secret_once_only_token_value",
      );
    });
    expect(mockApi.POST).toHaveBeenCalledWith("/api/v1/extension-tokens", {
      body: { name: "Laptop Chrome", scopes: ["capture:write"], expires_days: 90 },
    });
    expect(screen.getByText(/Laptop Chrome/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Disconnect & revoke Laptop Chrome/i }));

    await waitFor(() => {
      expect(screen.getByText("Revoked")).toBeInTheDocument();
    });
    expect(screen.queryByRole("button", { name: /Disconnect & revoke Laptop Chrome/i })).toBeNull();
  });

  it("allows opting into Apply Kit scopes with 30-day default and optional 90-day lifetime", async () => {
    mockApi.GET.mockResolvedValueOnce({
      data: { items: [], max_active_tokens: 5 },
      error: undefined,
      response: new Response(null, { status: 200 }),
    });
    mockApi.POST.mockResolvedValueOnce({
      data: {
        token: {
          ...ACTIVE_TOKEN,
          scopes: ["capture:write", "apply:read", "apply:confirm"],
        },
        raw_token: "gsw_ext_applykit_secret_token_value",
      },
      error: undefined,
      response: new Response(null, { status: 201 }),
    });

    render(<ExtensionConnectionCard />);
    await waitFor(() => {
      expect(screen.getByTestId("toggle-apply-kit-scopes")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("toggle-apply-kit-scopes"));
    const expirySelect = screen.getByTestId("apply-kit-expiry-select") as HTMLSelectElement;
    expect(expirySelect.value).toBe("30");

    fireEvent.change(expirySelect, { target: { value: "90" } });
    fireEvent.click(screen.getByRole("button", { name: /Create extension token/i }));

    await waitFor(() => {
      expect(screen.getByTestId("extension-token-reveal")).toHaveTextContent(
        "gsw_ext_applykit_secret_token_value",
      );
    });
    expect(mockApi.POST).toHaveBeenCalledWith("/api/v1/extension-tokens", {
      body: {
        name: "Chrome Extension",
        scopes: ["capture:write", "apply:read", "apply:confirm"],
        expires_days: 90,
      },
    });
  });
});
