export interface FriendlyResumeError {
  title: string;
  guidance: string;
}

const RESUME_ERROR_COPY: Record<string, FriendlyResumeError> = {
  RESUME_ENCRYPTED: {
    title: "This PDF is password-protected",
    guidance:
      "Unlock or export an unencrypted copy of your PDF, then upload it again.",
  },
  RESUME_CORRUPT: {
    title: "We could not read this file",
    guidance:
      "The file appears damaged or uses an unsupported format. Export a fresh PDF or Word (.docx) copy and try again.",
  },
  RESUME_SCANNED_NEEDS_OCR: {
    title: "This PDF looks like a scanned image",
    guidance:
      "It contains little or no selectable text. Export a text-selectable PDF from Word or Google Docs, or upload a Word (.docx) file.",
  },
  RESUME_TOO_LITTLE_TEXT: {
    title: "This file has too little readable text",
    guidance:
      "Make sure your resume content is selectable text rather than embedded inside images or shapes, then upload it again.",
  },
  RESUME_TOO_MANY_PAGES: {
    title: "This PDF exceeds the 10-page limit",
    guidance:
      "Please shorten your resume to 10 pages or fewer and upload it again.",
  },
  RESUME_EXTRACTION_TIMEOUT: {
    title: "Text extraction timed out",
    guidance:
      "Reading this file took too long. Click Retry extraction or upload a simpler PDF or Word (.docx) resume.",
  },
  RESUME_OCR_TIMEOUT: {
    title: "OCR timed out",
    guidance:
      "Reading this scanned PDF took too long. Export a text-selectable PDF or Word (.docx) copy, or click Retry extraction.",
  },
  RESUME_INTERRUPTED: {
    title: "Processing was interrupted",
    guidance:
      "The server restarted before finishing your file. Click Retry extraction to continue.",
  },
  RESUME_TOO_LARGE_FOR_PARSING: {
    title: "Resume is too large for structured parsing",
    guidance:
      "Your resume exceeds the single-call parsing size limit. Trim extra pages or dense text and upload again.",
  },
  RESUME_PROFILE_PARSE_ERROR: {
    title: "Structured profile parsing failed",
    guidance:
      "We read your file, but building the draft profile hit a temporary model error. Click Retry extraction to try again.",
  },
  RESUME_HAS_CONFIRMED_PROFILE: {
    title: "Resume is linked to your confirmed profile",
    guidance:
      "Confirm another resume version first before deleting this file.",
  },
  RESUME_EXTRACT_ERROR: {
    title: "Could not extract resume text",
    guidance: "Unexpected error while reading this file. Please try uploading again.",
  },
};

export function isReadyResumeStatus(status: string): boolean {
  return status === "parsed" || status === "needs_review" || status === "confirmed";
}

export function formatResumeError(
  errorCode: string | null | undefined,
  fallbackMessage?: string | null,
): FriendlyResumeError {
  if (errorCode && RESUME_ERROR_COPY[errorCode]) {
    return RESUME_ERROR_COPY[errorCode];
  }
  return {
    title: "Could not extract resume text",
    guidance: fallbackMessage ?? "We could not extract text from this file.",
  };
}

export function formatExtractionSource(
  method: "pdfplumber" | "docx" | "multimodal" | string | null | undefined,
): string | null {
  switch (method) {
    case "pdfplumber":
      return "Read from your PDF";
    case "docx":
      return "Read from your Word document";
    case "multimodal":
      return "Read with AI document reader";
    default:
      return method ? "Text extracted" : null;
  }
}

export function selectReadyActiveResume<T extends { is_active: boolean; status: string }>(
  resumes: readonly T[],
): T | null {
  return resumes.find((r) => r.is_active && isReadyResumeStatus(r.status)) ?? null;
}
