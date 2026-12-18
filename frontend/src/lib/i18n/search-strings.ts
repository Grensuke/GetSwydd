/**
 * Isolated localization dictionary for Natural-Language Job Search & Saved Searches (HW-R1).
 *
 * Rules:
 * - Zero concatenated sentence fragments: every user-facing sentence is a standalone key or
 *   parameterized formatter so future Telugu / Hindi dictionaries can swap entries 1:1.
 */

export const SEARCH_STRINGS = {
  pageTitle: "Search opportunities",
  pageSubtitle:
    "Describe the roles you want in plain language, adjust the parsed filter chips, and rank results against your confirmed resume.",
  searchFormLabel: "Natural-language job search query",
  searchInputPlaceholder: 'Try "Python internships in Bengaluru above 15k remote"',
  searchSubmitButton: "Search jobs",
  searchingButton: "Searching...",
  parseOnlyButton: "Parse filters",
  exampleQueriesHeading: "Try an example search",
  exampleQueries: [
    "Python internships in Bengaluru above 15k remote",
    "React full-time jobs in Hyderabad paying 6 LPA",
    "FastAPI and Docker roles in Pune",
    "Remote machine learning internships",
  ] as readonly string[],

  filterChipsHeading: "Active search filters",
  clearAllFiltersButton: "Clear all filters",
  noFiltersActiveNote: "No narrow filters active — showing all active India-eligible roles ranked by your resume.",
  addLocationLabel: "Add city or hub",
  addLocationPlaceholder: "e.g. Bengaluru, Pune, Noida",
  addLocationButton: "Add city",
  addSkillLabel: "Add skill filter",
  addSkillPlaceholder: "e.g. Python, React, SQL",
  addSkillButton: "Add skill",
  minStipendLabel: "Minimum pay (INR)",
  minStipendPlaceholder: "e.g. 15000",
  applyStipendButton: "Apply pay",
  opportunityTypeLabel: "Opportunity type",
  typeOptionAny: "All types",
  typeOptionInternship: "Internship",
  typeOptionJob: "Full-time job",
  remotePreferenceLabel: "Workplace",
  remoteOptionAny: "Any mode",
  remoteOptionOnly: "Remote only",
  remoteOptionOnsite: "On-site only",

  canonicalIndianCities: [
    "Bengaluru",
    "Hyderabad",
    "Pune",
    "Delhi NCR",
    "Mumbai",
    "Chennai",
    "Noida",
    "Gurugram",
    "Kolkata",
    "Ahmedabad",
    "Jaipur",
    "Kochi",
    "Thiruvananthapuram",
    "Chandigarh",
    "Indore",
  ] as readonly string[],

  typeChipInternship: "Type: Internship",
  typeChipJob: "Type: Full-time job",
  remoteChipOnly: "Workplace: Remote only",
  remoteChipOnsite: "Workplace: On-site only",

  skillChipText: (skill: string) => `Skill: ${skill}`,
  locationChipText: (city: string) => `Location: ${city}`,
  keywordChipText: (keyword: string) => `Keyword: ${keyword}`,
  minStipendChipText: (amountInr: number) => `Min pay: ₹${amountInr.toLocaleString("en-IN")}`,
  removeFilterChipAria: (chipLabel: string) => `Remove filter ${chipLabel}`,
  confidenceHint: (percent: number) => `Parser confidence ${percent}%`,

  overrideNoticeTitle: "Feed preferences overridden for this search",
  unverifiedProfileBannerTitle: "Confirm your resume profile for personalized match scores",
  unverifiedProfileBannerBody:
    "Your search filters still run cleanly, and results reorder by your skill and semantic fit once your profile is confirmed.",
  unverifiedProfileLinkLabel: "Go to Profile review",
  llmNoteHeading: "Query parser note",
  usedAnonymousLlmBadge: "Assisted parse (anonymous query only)",
  cachedParseBadge: "Cached parse",
  deterministicParseBadge: "Instant deterministic parse",

  resultsSectionTitle: "Ranked search results",
  resultsSummary: (shown: number, total: number, poolSize: number, latencyMs: number) =>
    `Showing ${shown} of ${total} matching openings from ${poolSize} active jobs (${latencyMs} ms).`,
  resultsEmptyTitle: "No active openings match these filters",
  resultsEmptyDescription:
    "Try removing one of the location, stipend, or skill chips above to widen your search.",
  initialPromptTitle: "Enter a query or pick an example above",
  initialPromptDescription:
    "GetSwydd converts your phrase into editable filter chips and ranks active roles by resume fit in under three seconds.",

  matchPercentLabel: (score: number) => `${Math.round(score)}% fit`,
  unscoredBadge: "Profile required for score",
  viewDetailsLabel: "View details",
  applyOriginalLabel: "Apply on company site",
  saveJobLabel: "Save",
  savedJobLabel: "Saved",
  dismissJobLabel: "Dismiss",
  dismissedToast: "Opening dismissed from results.",
  savedToast: "Saved to your list.",
  unsavedToast: "Removed from saved.",

  savedSearchesTitle: "Saved searches & alerts",
  savedSearchesSubtitle:
    "Save searches to receive daily alerts when new matching openings arrive.",
  savedSearchesQuota: (count: number, max: number) => `${count} of ${max} saved`,
  saveCurrentSearchButton: "Save search",
  saveSearchNameLabel: "Alert name",
  saveSearchNamePlaceholder: "e.g. Bengaluru Python Internships",
  saveSearchConfirmButton: "Save & enable alerts",
  savingSearchButton: "Saving...",
  cancelSaveButton: "Cancel",
  runSavedSearchButton: "Run search",
  pauseAlertsButton: "Pause alerts",
  resumeAlertsButton: "Resume alerts",
  deleteSavedSearchButton: "Delete",
  deleteSavedSearchAria: (name: string) => `Delete saved search ${name}`,
  alertsActiveBadge: "Alerts on",
  alertsPausedBadge: "Alerts paused",
  savedSearchesEmpty: "No saved searches yet. Run any query and click Save search.",
  savedSearchCreatedToast: "Saved search created. Daily alerts enabled for new openings.",
  savedSearchDeletedToast: "Saved search deleted.",
  savedSearchPausedToast: "Saved search alerts paused.",
  savedSearchResumedToast: "Saved search alerts resumed.",

  savedSearchNotificationBadge: "Saved search alert",
} as const;
