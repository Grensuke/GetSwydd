import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

import SignupPage from "@/app/(auth)/signup/page";
import { PasswordInput } from "@/components/password-input";
import { isJwtUnexpired } from "@/lib/jwt";
import { sanitizeNextPath } from "@/lib/redirect";

function buildTestJwt(payload: Record<string, unknown>): string {
  const header = btoa(JSON.stringify({ alg: "HS256", typ: "JWT" })).replace(/=/g, "");
  const body = btoa(JSON.stringify(payload)).replace(/=/g, "");
  return `${header}.${body}.sig`;
}

describe("sanitizeNextPath", () => {
  it("allows safe relative paths with query strings", () => {
    expect(sanitizeNextPath("/dashboard")).toBe("/dashboard");
    expect(sanitizeNextPath("/saved?tab=applied&sort=deadline")).toBe("/saved?tab=applied&sort=deadline");
  });

  it("blocks open-redirect and malformed inputs", () => {
    expect(sanitizeNextPath(null)).toBe("/dashboard");
    expect(sanitizeNextPath("")).toBe("/dashboard");
    expect(sanitizeNextPath("//evil.com")).toBe("/dashboard");
    expect(sanitizeNextPath("///evil.com")).toBe("/dashboard");
    expect(sanitizeNextPath("/\\evil.com")).toBe("/dashboard");
    expect(sanitizeNextPath("https://evil.com/steal")).toBe("/dashboard");
    expect(sanitizeNextPath("javascript:alert(1)")).toBe("/dashboard");
    expect(sanitizeNextPath("dashboard")).toBe("/dashboard");
  });
});

describe("isJwtUnexpired", () => {
  it("returns true for future exp beyond leeway and false for expired or malformed tokens", () => {
    const nowSec = Math.floor(Date.now() / 1000);
    expect(isJwtUnexpired(buildTestJwt({ exp: nowSec + 120 }))).toBe(true);
    expect(isJwtUnexpired(buildTestJwt({ exp: nowSec + 2 }))).toBe(false);
    expect(isJwtUnexpired(buildTestJwt({ exp: nowSec - 60 }))).toBe(false);
    expect(isJwtUnexpired(buildTestJwt({ sub: "abc" }))).toBe(false);
    expect(isJwtUnexpired("not-a-jwt")).toBe(false);
    expect(isJwtUnexpired(undefined)).toBe(false);
  });
});

describe("PasswordInput", () => {
  it("toggles password visibility via accessible button", () => {
    render(<PasswordInput id="pwd" aria-label="Password" defaultValue="secret123" />);
    const input = screen.getByLabelText("Password");
    expect(input).toHaveAttribute("type", "password");

    fireEvent.click(screen.getByRole("button", { name: "Show password" }));
    expect(input).toHaveAttribute("type", "text");

    fireEvent.click(screen.getByRole("button", { name: "Hide password" }));
    expect(input).toHaveAttribute("type", "password");
  });
});

describe("SignupPage step flow and consent validation", () => {
  it("validates full name before advancing to email, password, and explicit consent", async () => {
    render(<SignupPage />);

    // Requires full name before advancing via Next button
    fireEvent.click(screen.getByRole("button", { name: /Next/i }));
    await waitFor(() => {
      expect(screen.getByText("Please enter your full name.")).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText(/Full name/i), { target: { value: "Rohan Kulkarni" } });
    fireEvent.click(screen.getByRole("button", { name: /Next/i }));

    await waitFor(() => {
      expect(screen.getByText(/Groq/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/Google Gemini/i)).toBeInTheDocument();
    expect(screen.getByText(/30 days/i)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Enter mail/i), { target: { value: "rohan@example.edu" } });
    fireEvent.change(screen.getByLabelText("Password", { selector: "input" }), {
      target: { value: "StrongPass123!" },
    });

    fireEvent.click(screen.getByRole("button", { name: /Create account/i }));

    await waitFor(() => {
      expect(screen.getByText("Please accept the data processing notice to continue.")).toBeInTheDocument();
    });
  });
});
