export type DeterministicReasonMatch =
  | {
      kind: "deterministic";
      key:
        | "matchedSkills"
        | "highlightsTrack"
        | "matchesScope"
        | "semanticStrong"
        | "semanticModerate"
        | "semanticLimited"
        | "skillsToPrepare"
        | "deadlineToday"
        | "deadlineStated"
        | "locationSecondary"
        | "eligibleRole"
        | "expRequired"
        | "expPreferred"
        | "seniorityManager"
        | "seniorityAssociate"
        | "cohortMismatch"
        | "sparseListing";
      params: Record<string, string | number>;
    }
  | {
      kind: "llm";
      text: string;
    };

/**
 * Map deterministic scoring.py reason & red-flag sentences to i18n keys + params.
 * Non-deterministic (LLM-written) reasons pass through cleanly flagged as English.
 */
export function classifyMatchReason(raw: string): DeterministicReasonMatch {
  const s = raw.trim();

  let m = /^Matches your confirmed CV skills in (.+)\.$/.exec(s);
  if (m) return { kind: "deterministic", key: "matchedSkills", params: { skills: m[1]! } };

  m = /^Posting highlights (.+); aligned with your target (\w+) track\.$/.exec(s);
  if (m) {
    return {
      kind: "deterministic",
      key: "highlightsTrack",
      params: { skills: m[1]!, track: m[2]! },
    };
  }

  m = /^Matches (\w+) scope for (.+) at (.+)\.$/.exec(s);
  if (m) {
    return {
      kind: "deterministic",
      key: "matchesScope",
      params: { track: m[1]!, title: m[2]!, company: m[3]! },
    };
  }

  if (s === "Strong semantic alignment with your resume projects and experience.") {
    return { kind: "deterministic", key: "semanticStrong", params: {} };
  }
  if (s === "Moderate overall alignment with your resume projects.") {
    return { kind: "deterministic", key: "semanticModerate", params: {} };
  }
  if (s === "Limited semantic overlap with your current project focus.") {
    return { kind: "deterministic", key: "semanticLimited", params: {} };
  }

  m = /^Key skills to prepare: (.+)\.$/.exec(s);
  if (m) return { kind: "deterministic", key: "skillsToPrepare", params: { skills: m[1]! } };

  if (s === "Application deadline is today.") {
    return { kind: "deterministic", key: "deadlineToday", params: {} };
  }

  m = /^Stated deadline on (\d{4}-\d{2}-\d{2}) \((\d+) days left\)\.$/.exec(s);
  if (m) {
    return {
      kind: "deterministic",
      key: "deadlineStated",
      params: { date: m[1]!, days: Number(m[2]!) },
    };
  }

  m = /^Secondary fit: location matches your preferences \((.+)\)\.$/.exec(s);
  if (m) return { kind: "deterministic", key: "locationSecondary", params: { location: m[1]! } };

  m = /^Eligible (\w+) role at (.+)\.$/.exec(s);
  if (m) {
    return { kind: "deterministic", key: "eligibleRole", params: { track: m[1]!, company: m[2]! } };
  }

  m = /^Requires (\d+)\+ years experience\.$/.exec(s);
  if (m) return { kind: "deterministic", key: "expRequired", params: { years: Number(m[1]!) } };

  m = /^States (\d+)\+ years preferred \(not strictly required\)\.$/.exec(s);
  if (m) return { kind: "deterministic", key: "expPreferred", params: { years: Number(m[1]!) } };

  if (s === "Title indicates manager-level track.") {
    return { kind: "deterministic", key: "seniorityManager", params: {} };
  }
  if (s === "Non-intern associate title — verify entry-level scope.") {
    return { kind: "deterministic", key: "seniorityAssociate", params: {} };
  }

  m = /^Targets (\d{4}) internship cohort \(your graduation year is (\d{4})\)\.$/.exec(s);
  if (m) {
    return {
      kind: "deterministic",
      key: "cohortMismatch",
      params: { cohort: m[1]!, gradYear: m[2]! },
    };
  }

  if (s === "Short listing summary — review the apply page for full requirements.") {
    return { kind: "deterministic", key: "sparseListing", params: {} };
  }

  return { kind: "llm", text: s };
}
