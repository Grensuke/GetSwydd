import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("sonner", () => ({
  Toaster: () => null,
  toast: { success: vi.fn(), error: vi.fn() },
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

import { SavedJobsWorkspace } from "@/components/saved-jobs-workspace";
import { type SavedJobItemPublic } from "@/lib/api-client";

function makeSavedItem(
  id: string,
  title: string,
  reason: string,
  message: string,
  action: "preferences" | "profile" | "none",
): SavedJobItemPublic {
  return {
    job: {
      id,
      title,
      company: "Test Co",
      location: "Bengaluru",
      is_remote: false,
      opportunity_type: "internship",
      apply_url: null,
      source_attribution: null,
      source_label: "Added by you",
      visibility: "private",
      origin: "user_capture",
      posted_at: "2026-12-15T10:00:00Z",
      deadline: null,
      deadline_source: "none",
      stipend_min: 20000,
      stipend_max: 25000,
      salary_min: null,
      salary_max: null,
      currency: "INR",
      compensation_period: "monthly",
      is_estimated: false,
      is_active: true,
    },
    user_status: "saved",
    status_updated_at: "2026-12-15T10:00:00Z",
    match_score: null,
    match_priority: null,
    matched_skills: [],
    missing_skills: [],
    reasons: [],
    red_flags: [],
    filter_rejection_reason: reason,
    filter_rejection_message: message,
    filter_rejection_action: action,
  };
}

describe("P2-M7 Targeted Rejection Action Links on Saved Cards", () => {
  it("renders Update preferences ONLY for preferences, Confirm profile for profile, and no link for unfixable reasons", () => {
    render(
      <SavedJobsWorkspace
        initialItems={[
          makeSavedItem(
            "11111111-1111-4111-8111-111111111111",
            "City Role",
            "location_mismatch",
            "Filtered out by your preferred cities or remote settings.",
            "preferences",
          ),
          makeSavedItem(
            "22222222-2222-4222-8222-222222222222",
            "Profile Needed Role",
            "no_confirmed_profile",
            "Confirm your resume profile first so GetSwydd can score and rank this opening.",
            "profile",
          ),
          makeSavedItem(
            "33333333-3333-4333-8333-333333333333",
            "Expired Role",
            "deadline_passed",
            "Hidden from your feed because the application deadline has already passed.",
            "none",
          ),
        ]}
      />,
    );

    const prefBanner = screen.getByTestId("saved-filter-reason-11111111-1111-4111-8111-111111111111");
    expect(prefBanner).toHaveTextContent(/Update preferences/i);
    expect(prefBanner.querySelector("a")).toHaveAttribute("href", "/settings");

    const profBanner = screen.getByTestId("saved-filter-reason-22222222-2222-4222-8222-222222222222");
    expect(profBanner).toHaveTextContent(/Confirm profile/i);
    expect(profBanner.querySelector("a")).toHaveAttribute("href", "/profile");

    const expBanner = screen.getByTestId("saved-filter-reason-33333333-3333-4333-8333-333333333333");
    expect(expBanner).toHaveTextContent(/application deadline has already passed/i);
    expect(expBanner.querySelector("a")).toBeNull();
  });
});
