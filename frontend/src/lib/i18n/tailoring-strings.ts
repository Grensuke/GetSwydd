/**
 * Isolated localization dictionary for Grounded Tailoring & Cover Letters (HW-R2).
 *
 * Rules:
 * - Zero concatenated sentence fragments so future Telugu/Hindi packs can swap strings 1:1.
 */

export const TAILORING_STRINGS = {
  sectionTitle: "Grounded tailored resume & cover letter",
  sectionSubtitle:
    "Reorganizes only facts confirmed in your profile against this role's requirements. Every line cites its source fact and is checked deterministically to block invented claims.",
  tailorButton: "Tailor application",
  regenerateButton: "Regenerate tailored draft",
  generatingButton: "Tailoring & verifying...",
  loadingLabel: "Loading tailored workspace...",
  quotaStatus: (used: number, limit: number) => `Daily generations used: ${used} of ${limit}`,
  cachedBadge: "Cached for current profile & job",
  fallbackBannerTitle: "Built deterministically from confirmed facts",
  noImprovementTitle: "Honest fit check",
  noImprovementFallback: "No improvement possible: you don't have these required skills",
  requiresConfirmedProfileHint:
    "Confirm your parsed profile before generating a tailored resume or cover letter.",
  goToProfileLabel: "Review profile",

  atsBeforeLabel: "Before tailoring",
  atsAfterLabel: "After tailoring",
  atsDeltaLabel: (delta: number) =>
    delta > 0 ? `+${delta.toFixed(1)} pts` : `${delta.toFixed(1)} pts`,
  atsPercentValue: (score: number) => `${score.toFixed(1)}%`,
  atsDisclaimer:
    "Keyword proxy only (required skill = 2x, preferred skill = 1x via taxonomy aliases), not a commercial ATS parser.",

  missingHeading: "Add only if you really have them",
  missingSubtext:
    "These job keywords do not appear in your confirmed profile, so GetSwydd refused to add them automatically.",
  missingRequiredPrefix: "Required:",
  missingPreferredPrefix: "Preferred:",
  missingNoneLabel: "Every extracted job skill keyword is already covered by your confirmed facts.",

  resumeTabHeading: "Tailored resume (fact-cited)",
  summaryHeading: "Summary",
  skillsHeading: "Skills",
  experienceHeading: "Experience",
  projectsHeading: "Projects",
  educationHeading: "Education",
  certificationsHeading: "Certifications",
  achievementsHeading: "Achievements",
  coverLetterHeading: "Tailored cover letter",
  blockedLinesHeading: (count: number) => `Blocked (${count})`,
  blockedLinesSubtext:
    "Lines below failed deterministic skill, metric, date, strong-verb, or ownership checks and were safely replaced or removed.",
  resolutionReplacedBadge: "Replaced with verbatim fact",
  resolutionDroppedBadge: "Dropped safely",

  evidenceChipCount: (count: number) =>
    count === 1 ? "Evidence: 1 fact" : `Evidence: ${count} facts`,
  evidenceHideLabel: "Hide evidence",
  rewrittenBadge: "Rewritten",
  verbatimBadge: "Verbatim",
  confirmedFactLabel: "Confirmed fact:",
  resumeSnippetLabel: "Resume snippet:",

  copyResumeButton: "Copy resume (.md)",
  copyCoverLetterButton: "Copy cover letter",
  downloadMdButton: "Download .md",
  downloadTxtButton: "Download .txt",
  downloadResumeDocx: "Resume .docx",
  downloadResumePdf: "Resume .pdf",
  downloadCoverDocx: "Cover letter .docx",
  downloadCoverPdf: "Cover letter .pdf",
  exportFailedToast: "Could not export file. Please try again.",
  copiedResumeToast: "Tailored resume copied to clipboard.",
  copiedCoverLetterToast: "Tailored cover letter copied to clipboard.",
  clipboardErrorToast: "Could not access clipboard; use Download .md or .txt instead.",
  downloadedToast: (ext: string) => `Downloaded ${ext} file.`,
  generatedToast: "Tailored resume and cover letter verified.",
  readyEmptyPrompt:
    "Click Tailor application to generate a verified resume layout, before/after ATS keyword proxy score, and cover letter strictly from your confirmed profile.",
} as const;
