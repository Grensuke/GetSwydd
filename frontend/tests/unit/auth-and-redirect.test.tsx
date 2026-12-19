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

describe("SignupPage 4-step onboarding and consent validation", () => {
  it("validates each step cleanly and enforces both privacy and terms checkboxes", async () => {
    render(<SignupPage />);

    // Step 0: Welcome screen
    expect(screen.getByRole("heading", { name: /Welcome to GetSwydd/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Next$/i }));

    // Step 1: Name, Email, Status
    await waitFor(() => {
      expect(screen.getByLabelText(/Full name/i)).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /^Next$/i }));
    await waitFor(() => {
      expect(screen.getByText("Please enter your full name.")).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText(/Full name/i), { target: { value: "Rohan Kulkarni" } });
    fireEvent.click(screen.getByRole("button", { name: /^Next$/i }));
    await waitFor(() => {
      expect(screen.getByText("Please enter a valid email address.")).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText(/Email/i), { target: { value: "rohan@example.edu" } });
    fireEvent.click(screen.getByRole("radio", { name: /Working professional/i }));
    fireEvent.click(screen.getByRole("button", { name: /^Next$/i }));

    // Step 2: Create & confirm password
    await waitFor(() => {
      expect(screen.getByLabelText(/Create password/i, { selector: "input" })).toBeInTheDocument();
    });
    fireEvent.change(screen.getByLabelText(/Create password/i, { selector: "input" }), {
      target: { value: "StrongPass123!" },
    });
    fireEvent.change(screen.getByLabelText(/Confirm password/i, { selector: "input" }), {
      target: { value: "Mismatch123!" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^Next$/i }));
    await waitFor(() => {
      expect(screen.getByText("Passwords do not match.")).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText(/Confirm password/i, { selector: "input" }), {
      target: { value: "StrongPass123!" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^Next$/i }));

    // Step 3: Optional resume + two separate consent checkboxes linking to /privacy and /terms
    await waitFor(() => {
      expect(screen.getByText(/Upload resume \(optional\)/i)).toBeInTheDocument();
    });
    expect(screen.getByRole("link", { name: /Privacy & Data Notice/i })).toHaveAttribute("href", "/privacy");
    expect(screen.getByRole("link", { name: /Terms & Policy/i })).toHaveAttribute("href", "/terms");
    expect(screen.getByText(/Groq/i)).toBeInTheDocument();
    expect(screen.getByText(/Google Gemini/i)).toBeInTheDocument();
    expect(screen.getByText(/30-day retention/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^Next$/i }));
    await waitFor(() => {
      expect(screen.getByText("Please agree to the Privacy & Data Notice to continue.")).toBeInTheDocument();
    });

    const [privacyCheckbox, termsCheckbox] = screen.getAllByRole("checkbox");
    expect(privacyCheckbox).toBeDefined();
    expect(termsCheckbox).toBeDefined();
    if (!privacyCheckbox) throw new Error("Missing privacy checkbox");
    fireEvent.click(privacyCheckbox);
    fireEvent.click(screen.getByRole("button", { name: /^Next$/i }));
    await waitFor(() => {
      expect(screen.getByText("Please accept the Terms & Policy to continue.")).toBeInTheDocument();
    });
  });
});
