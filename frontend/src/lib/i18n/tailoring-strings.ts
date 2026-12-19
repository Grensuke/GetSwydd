/**
 * Isolated localization dictionary for Grounded Tailoring & Cover Letters (HW-R2).
 *
 * Rules:
 * - Zero concatenated sentence fragments so future Telugu/Hindi packs can swap strings 1:1.
 */

export const TAILORING_STRINGS = {
  sectionTitle: "Grounded tailored resume & cover letter",
  sectionSubtitle:
    "Reorganizes only facts confirmed in your profile against this role's requirements. Every item cites its source facts and passes deterministic verification.",
  tailorButton: "Tailor application",
  regenerateButton: "Regenerate tailored draft",
  regeneratePausedLabel: "AI rewriting paused",
  generatingButton: "Tailoring & verifying...",
  loadingLabel: "Loading tailored workspace...",
  quotaStatus: (used: number, limit: number) => `Daily generations: ${used} of ${limit}`,
  poolStatus: (remaining: number, limit: number) =>
    `AI pool: ${remaining.toLocaleString()} / ${limit.toLocaleString()} tokens left`,
  poolPausedBanner: (resetLabel: string) =>
    `AI rewriting is paused until ${resetLabel}. This draft reorganizes your confirmed facts.`,
  cachedBadge: "Cached for current profile & job",
  fallbackBannerTitle: "AI rewriting paused — deterministic draft",
  noImprovementTitle: "Honest fit check",
  noImprovementAlreadyCovered: "Your resume already covers every keyword the job lists",
  noImprovementMissingRequired:
    "You are missing these required skills; GetSwydd will not add them",
  requiresConfirmedProfileHint:
    "Confirm your parsed profile before generating a tailored resume or cover letter.",
  goToProfileLabel: "Review profile",

  atsBeforeLabel: "Before tailoring",
  atsAfterLabel: "After tailoring",
  coverageHeadline: (matched: number, total: number) =>
    `Your resume covers ${matched} of ${total} job keywords`,
  secondaryScoreLine: (literalPct: number, aliasPct: number) =>
    `Literal match: ${literalPct.toFixed(1)}% · Including aliases: ${aliasPct.toFixed(1)}%`,
  atsDeltaLabel: (delta: number) =>
    delta > 0 ? `+${delta.toFixed(1)} pts` : `${delta.toFixed(1)} pts`,
  howCalculatedButton: "How is this calculated?",
  howCalculatedTitle: "Keyword proxy calculation",
  howCalculatedRequired: "Required job keyword = 2 points; preferred job keyword = 1 point.",
  howCalculatedLiteral:
    "Primary score (literal match): exact whole-word or phrase match as basic ATS filters scan.",
  howCalculatedAlias:
    "Secondary score (including aliases): counts canonical taxonomy equivalents (such as Postgres for PostgreSQL).",
  howCalculatedDisclaimer:
    "This is a transparent keyword proxy for tailoring feedback, not a commercial ATS parser.",

  matchedKeywordsLabel: "Matched keywords",
  newlyMatchedPrefix: "+ ",
  missingHeading: "Add only if you really have them",
  missingSubtext:
    "These job keywords do not appear in your confirmed profile, so GetSwydd refused to add them automatically.",
  requiredWeightTag: "Required · 2 pts",
  preferredWeightTag: "Preferred · 1 pt",
  missingNoneLabel: "Your resume already covers every keyword the job lists.",

  resumeTabHeading: "Tailored resume (fact-cited)",
  relevantSkillsHeading: "Relevant skills for this role",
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
  profileBlockChipCount: (count: number) =>
    count === 1
      ? "From your confirmed profile (1 fact)"
      : `From your confirmed profile (${count} facts)`,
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
    "Click Tailor application to generate a verified resume layout, literal/alias keyword coverage breakdown, and cover letter strictly from your confirmed profile.",
} as const;
