import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

const pushMock = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: pushMock, replace: vi.fn(), refresh: vi.fn() }),
}));

vi.mock("sonner", () => ({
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
      PUT: vi.fn(),
      PATCH: vi.fn(),
      DELETE: vi.fn(),
    },
  };
});

import { EvidencePane } from "@/components/evidence-pane";
import { ParsingReveal } from "@/components/parsing-reveal";
import { PreferencesForm } from "@/components/preferences-form";
import { ProfileWorkspace } from "@/components/profile-workspace";
import { apiClient } from "@/lib/api-client";
import {
  MOCK_PREFERENCES,
  MOCK_PROFILE_DRAFT,
  MOCK_PROFILE_VERSIONS,
  MOCK_RESUME_EXTRACTED_TEXT,
  MOCK_TAXONOMY,
} from "@/lib/mocks/profile-m4";
import { formValuesToUpdateRequest, profileToFormValues } from "@/lib/profile-mappers";

describe("EvidencePane", () => {
  it("highlights exact server-verified span and escapes HTML", () => {
    const xssText = "Intro <script>alert(1)</script> Python and FastAPI processing 45k daily events.";
    const start = xssText.indexOf("Python and FastAPI");
    const end = start + "Python and FastAPI".length;

    const { container } = render(
      <EvidencePane
        extractedText={xssText}
        resumeFilename="rohan.pdf"
        target={{
          skillName: "Python",
          evidence: "Python and FastAPI",
          evidenceStart: start,
          evidenceEnd: end,
          evidenceFound: true,
          source: "explicit",
        }}
      />,
    );

    const mark = screen.getByTestId("evidence-highlight-mark");
    expect(mark).toHaveTextContent("Python and FastAPI");
    expect(container.querySelector("script")).toBeNull();
    expect(screen.getByText(/<script>alert\(1\)<\/script>/)).toBeInTheDocument();
  });

  it("shows honest fallback when snippet is not found in extracted text", () => {
    render(
      <EvidencePane
        extractedText={MOCK_RESUME_EXTRACTED_TEXT}
        target={{
          skillName: "pgvector",
          evidence: "Added by candidate during profile review",
          evidenceStart: null,
          evidenceEnd: null,
          evidenceFound: false,
          source: "explicit",
        }}
      />,
    );

    expect(screen.getByTestId("evidence-not-found")).toHaveTextContent(
      /Snippet not found in extracted resume text/i,
    );
  });
});

describe("ParsingReveal", () => {
  it("shows progress stages while parsing and skill summary once ready", () => {
    const { rerender } = render(
      <ParsingReveal
        resumeStatus="parsing"
        profile={null}
        onContinueToReview={vi.fn()}
        onContinueToPreferences={vi.fn()}
      />,
    );
    expect(screen.getByText("Parsing your resume")).toBeInTheDocument();

    rerender(
      <ParsingReveal
        resumeStatus="needs_review"
        profile={MOCK_PROFILE_DRAFT}
        onContinueToReview={vi.fn()}
        onContinueToPreferences={vi.fn()}
      />,
    );
    expect(screen.getByText(/We found 5 skills across 4 areas/i)).toBeInTheDocument();
  });
});

describe("ProfileWorkspace & Mappers", () => {
  it("always emits expected_updated_at in ProfileUpdateRequest", () => {
    const formValues = profileToFormValues(MOCK_PROFILE_DRAFT);
    const req = formValuesToUpdateRequest(formValues, MOCK_PROFILE_DRAFT);
    expect(req.expected_updated_at).toBe(MOCK_PROFILE_DRAFT.updated_at);
    expect(req.profile_id).toBe(MOCK_PROFILE_DRAFT.id);
  });

  it("displays sanitizer warnings, inferred/custom tags, and blocks dirty navigation", async () => {
    vi.mocked(apiClient.PUT).mockResolvedValueOnce({
      data: {
        profile: MOCK_PROFILE_DRAFT,
        warnings: ["Removed unsafe link 'bad' from Contact links."],
      },
      response: new Response(null, { status: 200 }),
    } as never);
    vi.mocked(apiClient.GET).mockResolvedValue({
      data: MOCK_PROFILE_VERSIONS,
      response: new Response(null, { status: 200 }),
    } as never);

    render(
      <div>
        <a href="/settings">Go to settings</a>
        <ProfileWorkspace
          initialState={{ active: null, draft: MOCK_PROFILE_DRAFT }}
          initialVersions={MOCK_PROFILE_VERSIONS}
          taxonomy={MOCK_TAXONOMY}
          initialResumeDetailsById={{
            [MOCK_PROFILE_DRAFT.resume_id]: {
              id: MOCK_PROFILE_DRAFT.resume_id,
              original_filename: "Rohan_Kulkarni_SDE_v2.pdf",
              mime_type: "application/pdf",
              size_bytes: 51200,
              extraction_method: "pdfplumber",
              status: "needs_review",
              error_code: null,
              error_message: null,
              version_number: 2,
              is_active: true,
              uploaded_at: "2026-12-03T01:10:00Z",
              updated_at: "2026-12-03T01:10:00Z",
              extracted_char_count: MOCK_RESUME_EXTRACTED_TEXT.length,
              extracted_text: MOCK_RESUME_EXTRACTED_TEXT,
              extracted_links: [],
            },
          }}
        />
      </div>,
    );

    expect(screen.getByText("Inferred")).toBeInTheDocument();
    expect(screen.getByText("Custom")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Upload new resume/i })).toHaveAttribute(
      "href",
      "/onboarding",
    );

    // Mark form dirty via skill accept toggle and trigger unsaved-changes guard
    const acceptPg = screen.getByRole("button", { name: /Accept skill PostgreSQL/i });
    fireEvent.click(acceptPg);
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("link", { name: /Go to settings/i }));
    await waitFor(() => {
      expect(screen.getByText("Discard unsaved changes?")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Keep editing/i }));
    fireEvent.click(screen.getByRole("button", { name: /Save draft/i }));

    await waitFor(() => {
      expect(screen.getByTestId("sanitizer-warnings-banner")).toHaveTextContent(
        /Removed unsafe link/i,
      );
    });
  });

  it("handles profile version deletion errors without dropping UI state and refreshes on confirm", async () => {
    const activeV1 = {
      ...MOCK_PROFILE_DRAFT,
      id: MOCK_PROFILE_VERSIONS[1]!.id,
      resume_id: MOCK_PROFILE_VERSIONS[1]!.resume_id,
      version_number: 1,
      confirmed_by_user: true,
      confirmed_at: "2026-12-02T14:20:00Z",
      is_active: true,
    };

    vi.mocked(apiClient.DELETE)
      .mockResolvedValueOnce({
        error: { error: { code: "PROFILE_CANNOT_DELETE_ACTIVE", message: "Active profile protected." } },
        response: new Response(null, { status: 409 }),
      } as never)
      .mockResolvedValueOnce({
        data: { deleted: true, profile_id: MOCK_PROFILE_DRAFT.id },
        response: new Response(null, { status: 200 }),
      } as never);

    vi.mocked(apiClient.GET)
      .mockResolvedValueOnce({
        data: { active: activeV1, draft: null },
        response: new Response(null, { status: 200 }),
      } as never)
      .mockResolvedValueOnce({
        data: [MOCK_PROFILE_VERSIONS[1]],
        response: new Response(null, { status: 200 }),
      } as never);

    render(
      <ProfileWorkspace
        initialState={{ active: activeV1, draft: MOCK_PROFILE_DRAFT }}
        initialVersions={MOCK_PROFILE_VERSIONS}
        taxonomy={MOCK_TAXONOMY}
        initialResumeDetailsById={{}}
      />,
    );

    // Open Versions dialog: active v1 Delete disabled; draft v2 Delete enabled
    fireEvent.click(screen.getByRole("button", { name: /Versions \(2\)/i }));
    expect(
      screen.getByRole("button", { name: /Active profile v1 cannot be deleted/i }),
    ).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: /Delete version v2/i }));
    await waitFor(() => {
      expect(screen.getByText(/Delete profile version v2\?/i)).toBeInTheDocument();
    });

    // 1st click fails (409) -> error shown, version stays in UI
    fireEvent.click(screen.getByRole("button", { name: /^Delete v2$/i }));
    await waitFor(() => {
      expect(screen.getByTestId("delete-version-error")).toHaveTextContent(
        "Active profile protected.",
      );
    });
    expect(screen.getByText(/Delete profile version v2\?/i)).toBeInTheDocument();

    // 2nd click succeeds -> refreshes state & switches cleanly to active v1
    fireEvent.click(screen.getByRole("button", { name: /^Delete v2$/i }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Versions \(1\)/i })).toBeInTheDocument();
      expect(screen.getByText(/Active · Confirmed/i)).toBeInTheDocument();
    });
  });
});

describe("PreferencesForm", () => {
  it("rejects adding Remote as a city name and submits normalized preferences", async () => {
    vi.mocked(apiClient.PUT).mockResolvedValueOnce({
      data: { ...MOCK_PREFERENCES, is_saved: true },
      response: new Response(null, { status: 200 }),
    } as never);

    render(<PreferencesForm initialPreferences={MOCK_PREFERENCES} timezone="Asia/Kolkata" />);

    const cityInput = screen.getByLabelText(/Preferred cities/i);
    fireEvent.change(cityInput, { target: { value: "Remote" } });
    fireEvent.keyDown(cityInput, { key: "Enter" });

    expect(screen.getByRole("alert")).toHaveTextContent(/Open to remote/i);

    fireEvent.click(screen.getByRole("button", { name: /Save preferences/i }));
    await waitFor(() => {
      expect(apiClient.PUT).toHaveBeenCalledWith(
        "/api/v1/preferences",
        expect.objectContaining({
          body: expect.objectContaining({
            min_stipend_inr: 25000,
            graduation_year: 2027,
          }),
        }),
      );
    });
  });
});
