import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { SearchWorkspace } from "@/components/search-workspace";
import { apiClient } from "@/lib/api-client";
import { SEARCH_STRINGS } from "@/lib/i18n/search-strings";

describe("HW-R1 SearchWorkspace & isolated i18n strings", () => {
  it("parses NL query into editable chips, adds/removes filters, shows preference override banner, and saves searches", async () => {
    const postSpy = vi.spyOn(apiClient, "POST");
    const delSpy = vi.spyOn(apiClient, "DELETE");

    postSpy.mockImplementation(async (url) => {
      if (url === "/api/v1/search/parse") {
        return {
          data: {
            raw_query: "Python internships in Bengaluru",
            masked_query: "Python internships in Bengaluru",
            normalized_query: "python internships in bengaluru",
            filters: {
              skills: ["Python"],
              locations: ["Bengaluru"],
              opportunity_type: "internship",
              min_stipend_inr: null,
              remote_only: null,
              keywords: [],
            },
            confidence: {
              skills: 0.95,
              locations: 0.95,
              opportunity_type: 0.95,
              min_stipend_inr: 0,
              remote_only: 0,
            },
            unresolved_spans: [],
            used_llm: false,
            cached: false,
            llm_fallback_failed: false,
            note: null,
            tokens_used: 0,
          },
          response: new Response(null, { status: 200 }),
        } as never;
      }
      if (url === "/api/v1/search") {
        return {
          data: {
            items: [
              {
                job_id: "11111111-1111-1111-1111-111111111111",
                title: "Python Backend Intern",
                company: "FinStack India",
                location: "Bengaluru",
                location_raw: "Bengaluru, India",
                is_remote: true,
                opportunity_type: "internship",
                stipend_min: 20000,
                stipend_max: 25000,
                salary_min: null,
                salary_max: null,
                currency: "INR",
                compensation_period: "monthly",
                apply_url: "https://boards.greenhouse.io/finstack/1",
                source_attribution: "Greenhouse",
                origin: "official_api",
                source_label: null,
                visibility: "shared",
                deadline: null,
                deadline_source: "none",
                posted_at: null,
                match_score: 88,
                skill_overlap_score: 90,
                semantic_score: 85,
                query_relevance: 1.0,
                priority: "good_fit",
                reasons: [
                  "Matches core skills: Python.",
                  "Strong semantic alignment with your resume projects.",
                ],
                matched_skills: ["Python"],
                missing_skills: [],
                red_flags: [],
                user_status: null,
              },
            ],
            total: 1,
            active_job_pool_size: 793,
            has_confirmed_profile: true,
            overrides_preferences: true,
            override_note:
              "Showing results matching your search filters — saved feed preferences are overridden for this search without changing your settings.",
            latency_ms: 42,
            filters: {
              skills: ["Python"],
              locations: ["Bengaluru"],
              opportunity_type: "internship",
              min_stipend_inr: null,
              remote_only: null,
              keywords: [],
            },
          },
          response: new Response(null, { status: 200 }),
        } as never;
      }
      if (url === "/api/v1/saved-searches") {
        return {
          data: {
            id: "22222222-2222-2222-2222-222222222222",
            name: "BLR Python",
            query_text: "Python internships in Bengaluru",
            filters: {
              skills: ["Python"],
              locations: ["Bengaluru"],
              opportunity_type: "internship",
              min_stipend_inr: 15000,
              remote_only: null,
              keywords: [],
            },
            is_active: true,
            last_run_at: "2026-12-18T12:00:00Z",
            created_at: "2026-12-18T12:00:00Z",
            updated_at: "2026-12-18T12:00:00Z",
          },
          response: new Response(null, { status: 201 }),
        } as never;
      }
      return { error: {}, response: new Response(null, { status: 404 }) } as never;
    });

    delSpy.mockResolvedValue({
      data: { message: "Saved search deleted." },
      response: new Response(null, { status: 200 }),
    } as never);

    render(<SearchWorkspace initialSavedSearches={[]} hasConfirmedProfile={true} />);

    fireEvent.change(screen.getByTestId("nl-search-input"), {
      target: { value: "Python internships in Bengaluru" },
    });
    fireEvent.click(screen.getByTestId("nl-search-submit"));

    await waitFor(() => {
      expect(screen.getByText("Python Backend Intern")).toBeInTheDocument();
    });
    expect(screen.getByTestId("preference-override-banner")).toBeInTheDocument();
    expect(screen.getByText(SEARCH_STRINGS.locationChipText("Bengaluru"))).toBeInTheDocument();
    expect(screen.getByText(SEARCH_STRINGS.skillChipText("Python"))).toBeInTheDocument();

    // Add minimum INR stipend filter -> triggers re-search and renders chip
    fireEvent.change(screen.getByLabelText(SEARCH_STRINGS.minStipendLabel), {
      target: { value: "15000" },
    });
    fireEvent.click(screen.getByRole("button", { name: SEARCH_STRINGS.applyStipendButton }));

    await waitFor(() => {
      expect(screen.getByText(SEARCH_STRINGS.minStipendChipText(15000))).toBeInTheDocument();
    });

    // Save current search -> renders in saved searches list
    fireEvent.click(screen.getByTestId("save-search-toggle"));
    fireEvent.change(screen.getByLabelText(SEARCH_STRINGS.saveSearchNameLabel), {
      target: { value: "BLR Python" },
    });
    fireEvent.click(screen.getByTestId("save-search-confirm"));

    await waitFor(() => {
      expect(screen.getByText("BLR Python")).toBeInTheDocument();
    });

    // Delete saved search cleanly
    fireEvent.click(screen.getByRole("button", { name: SEARCH_STRINGS.deleteSavedSearchAria("BLR Python") }));
    await waitFor(() => {
      expect(screen.queryByText("BLR Python")).not.toBeInTheDocument();
    });

    postSpy.mockRestore();
    delSpy.mockRestore();
  });
});
