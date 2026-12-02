import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }),
}));

import { OnboardingWorkspace } from "@/components/onboarding-workspace";
import { validateResumeSelection } from "@/components/resume-upload-dropzone";
import { ApiClientError, uploadResumeFile } from "@/lib/api-client";
import { selectReadyActiveResume } from "@/lib/resume-labels";

vi.mock("@/lib/api-client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api-client")>();
  return {
    ...actual,
    uploadResumeFile: vi.fn(),
  };
});

describe("validateResumeSelection", () => {
  it("rejects non-PDF/DOCX, empty, and >5MB files while accepting valid selections", () => {
    expect(validateResumeSelection(new File(["hello"], "resume.txt", { type: "text/plain" }))).toMatch(
      /Only \.pdf and \.docx/,
    );
    expect(validateResumeSelection(new File([], "empty.pdf", { type: "application/pdf" }))).toMatch(
      /empty/,
    );
    const big = new File([new Uint8Array(5 * 1024 * 1024 + 1)], "big.pdf", {
      type: "application/pdf",
    });
    expect(validateResumeSelection(big)).toMatch(/5 MB/);
    expect(
      validateResumeSelection(new File(["%PDF-1.4\ncontent"], "cv.pdf", { type: "application/pdf" })),
    ).toBeNull();
    expect(
      validateResumeSelection(new File(["PK\x03\x04doc"], "cv.DOCX", { type: "application/octet-stream" })),
    ).toBeNull();
  });
});

describe("OnboardingWorkspace states", () => {
  it("renders empty state when no resumes exist", () => {
    render(<OnboardingWorkspace initialResumes={[]} initialSelectedDetail={null} />);
    expect(screen.getByText("No resume uploaded yet")).toBeInTheDocument();
  });

  it("shows Reactivate banner when upload matches an older inactive resume", async () => {
    vi.mocked(uploadResumeFile).mockResolvedValueOnce({
      error: new ApiClientError(
        "You uploaded this exact file earlier (v1). Reactivate it instead?",
        "DUPLICATE_INACTIVE_RESUME",
        409,
        { existing_resume_id: "res-1", version_number: 1, can_reactivate: true, can_reparse: false },
      ),
    });

    render(<OnboardingWorkspace initialResumes={[]} initialSelectedDetail={null} />);
    const input = screen.getByLabelText("Choose resume file") as HTMLInputElement;
    const file = new File(["%PDF-1.4"], "old.pdf", { type: "application/pdf" });
    fireEvent.change(input, { target: { files: [file] } });

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Reactivate v1/i })).toBeInTheDocument();
    });
  });

  it("hides Reactivate for failed duplicates and offers Re-parse only when retryable", async () => {
    vi.mocked(uploadResumeFile)
      .mockResolvedValueOnce({
        error: new ApiClientError(
          "Text extraction failed for v1. Upload a fixed file or delete that failed version.",
          "DUPLICATE_FAILED_RESUME",
          409,
          { existing_resume_id: "res-scan", version_number: 1, can_reactivate: false, can_reparse: false },
        ),
      })
      .mockResolvedValueOnce({
        error: new ApiClientError(
          "Processing failed before finishing for v2. Try re-parsing that version instead?",
          "DUPLICATE_FAILED_RESUME",
          409,
          { existing_resume_id: "res-int", version_number: 2, can_reactivate: false, can_reparse: true },
        ),
      });

    render(<OnboardingWorkspace initialResumes={[]} initialSelectedDetail={null} />);
    const input = screen.getByLabelText("Choose resume file") as HTMLInputElement;

    fireEvent.change(input, {
      target: { files: [new File(["%PDF-1.4"], "scan.pdf", { type: "application/pdf" })] },
    });
    await waitFor(() => {
      expect(screen.getByText(/Existing version found \(v1\)/i)).toBeInTheDocument();
    });
    expect(screen.queryByRole("button", { name: /Reactivate/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Re-parse/i })).not.toBeInTheDocument();

    fireEvent.change(input, {
      target: { files: [new File(["%PDF-1.4"], "interrupted.pdf", { type: "application/pdf" })] },
    });
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Re-parse v2/i })).toBeInTheDocument();
    });
    expect(screen.queryByRole("button", { name: /Reactivate/i })).not.toBeInTheDocument();
  });

  it("renders friendly failure title, reference code, and retry button for interrupted extractions", () => {
    const failedResume = {
      id: "res-fail",
      original_filename: "cv.pdf",
      mime_type: "application/pdf",
      size_bytes: 2048,
      extraction_method: null,
      status: "failed" as const,
      error_code: "RESUME_INTERRUPTED",
      error_message: "Processing was interrupted when the server restarted.",
      version_number: 1,
      is_active: false,
      uploaded_at: "2026-12-02T00:00:00Z",
      updated_at: "2026-12-02T00:00:00Z",
      extracted_char_count: null,
    };

    render(<OnboardingWorkspace initialResumes={[failedResume]} initialSelectedDetail={failedResume} />);
    expect(screen.getByText("Processing was interrupted")).toBeInTheDocument();
    expect(screen.getByText("Reference: RESUME_INTERRUPTED")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Retry extraction/i })).toBeInTheDocument();
  });

  it("displays friendly extraction source labels instead of raw method codes", () => {
    const parsedPdf = {
      id: "res-pdf",
      original_filename: "cv.pdf",
      mime_type: "application/pdf",
      size_bytes: 2048,
      extraction_method: "pdfplumber" as const,
      status: "parsed" as const,
      error_code: null,
      error_message: null,
      version_number: 1,
      is_active: true,
      uploaded_at: "2026-12-02T00:00:00Z",
      updated_at: "2026-12-02T00:00:00Z",
      extracted_char_count: 1500,
      extracted_text: "Aarav Sharma\nBackend engineer",
      extracted_links: [
        { url: "https://github.com/aarav/demo", label: "GitHub", is_contact: false },
        { url: "https://linkedin.com/in/aarav", label: "LinkedIn", is_contact: true },
        { url: "javascript:alert(1)", label: "Unsafe", is_contact: false },
      ],
    };
    render(<OnboardingWorkspace initialResumes={[parsedPdf]} initialSelectedDetail={parsedPdf} />);
    expect(screen.getByText(/Read from your PDF/)).toBeInTheDocument();
    expect(screen.getByText("Extracted hyperlinks (2)")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "https://github.com/aarav/demo" })).toBeInTheDocument();
    expect(screen.getByText("Project link")).toBeInTheDocument();
    expect(screen.getByText("Contact link")).toBeInTheDocument();
    expect(screen.queryByText(/javascript:alert/i)).not.toBeInTheDocument();
  });

  it("requires confirmation in a dialog before deleting a resume version", async () => {
    const apiMod = await import("@/lib/api-client");
    const delSpy = vi.spyOn(apiMod.apiClient, "DELETE").mockResolvedValue({
      data: { message: "Resume deleted." },
      error: undefined,
      response: new Response("{}", { status: 200 }),
    } as never);
    const listSpy = vi.spyOn(apiMod.apiClient, "GET").mockResolvedValue({
      data: [],
      error: undefined,
      response: new Response("[]", { status: 200 }),
    } as never);

    const parsedPdf = {
      id: "res-del",
      original_filename: "cv.pdf",
      mime_type: "application/pdf",
      size_bytes: 2048,
      extraction_method: "pdfplumber" as const,
      status: "parsed" as const,
      error_code: null,
      error_message: null,
      version_number: 1,
      is_active: true,
      uploaded_at: "2026-12-02T00:00:00Z",
      updated_at: "2026-12-02T00:00:00Z",
      extracted_char_count: 1500,
      extracted_text: "Aarav Sharma\nBackend engineer",
    };

    try {
      render(<OnboardingWorkspace initialResumes={[parsedPdf]} initialSelectedDetail={parsedPdf} />);
      fireEvent.click(screen.getByRole("button", { name: /^Delete$/i }));
      expect(delSpy).not.toHaveBeenCalled();
      expect(screen.getByRole("heading", { name: "Delete resume version?" })).toBeInTheDocument();

      fireEvent.click(screen.getByRole("button", { name: "Delete version" }));
      await waitFor(() => {
        expect(delSpy).toHaveBeenCalledTimes(1);
      });
    } finally {
      delSpy.mockRestore();
      listSpy.mockRestore();
    }
  });

  it("disables Re-parse and Delete while status is uploaded or parsing", () => {
    const uploadedResume = {
      id: "res-up",
      original_filename: "cv.pdf",
      mime_type: "application/pdf",
      size_bytes: 2048,
      extraction_method: null,
      status: "uploaded" as const,
      error_code: null,
      error_message: null,
      version_number: 1,
      is_active: false,
      uploaded_at: "2026-12-02T00:00:00Z",
      updated_at: "2026-12-02T00:00:00Z",
      extracted_char_count: null,
    };

    render(
      <OnboardingWorkspace initialResumes={[uploadedResume]} initialSelectedDetail={uploadedResume} />,
    );
    expect(screen.getByRole("button", { name: /Re-parse/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Delete/i })).toBeDisabled();
  });

  it("caps polling around 90s and shows Retry prompt when extraction stalls", async () => {
    vi.useFakeTimers();
    try {
      const apiMod = await import("@/lib/api-client");
      const getSpy = vi.spyOn(apiMod.apiClient, "GET").mockResolvedValue({
        data: undefined,
        error: undefined,
        response: new Response("{}", { status: 200 }),
      } as never);

      const parsingResume = {
        id: "res-poll",
        original_filename: "cv.pdf",
        mime_type: "application/pdf",
        size_bytes: 2048,
        extraction_method: null,
        status: "parsing" as const,
        error_code: null,
        error_message: null,
        version_number: 1,
        is_active: false,
        uploaded_at: "2026-12-02T00:00:00Z",
        updated_at: "2026-12-02T00:00:00Z",
        extracted_char_count: null,
      };

      render(
        <OnboardingWorkspace initialResumes={[parsingResume]} initialSelectedDetail={parsingResume} />,
      );

      for (let i = 0; i < 60; i += 1) {
        await vi.advanceTimersByTimeAsync(2000);
      }

      expect(screen.getByText("This is taking longer than expected")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
      const callCountAfterCap = getSpy.mock.calls.length;
      await vi.advanceTimersByTimeAsync(10000);
      expect(getSpy.mock.calls.length).toBe(callCountAfterCap);
      getSpy.mockRestore();
    } finally {
      vi.useRealTimers();
    }
  });

  it("treats active resume as ready on dashboard only when is_active and status is parsed", () => {
    expect(selectReadyActiveResume([{ is_active: true, status: "parsing" }])).toBeNull();
    expect(selectReadyActiveResume([{ is_active: true, status: "failed" }])).toBeNull();
    expect(selectReadyActiveResume([{ is_active: false, status: "parsed" }])).toBeNull();
    expect(selectReadyActiveResume([{ id: "ok", is_active: true, status: "parsed" }])?.id).toBe("ok");
  });
});
