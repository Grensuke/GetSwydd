import type { DetectedFormField, DetectedInputType } from "./form-dom";
import type { SupportedAutofillSite } from "./policy";

export interface CustomQaAnswerEntry {
  id: string;
  question_hash: string;
  question_label: string;
  answer_text: string;
  last_confirmed_at: string;
}

export interface ApplyKitPayloadData {
  site_family: SupportedAutofillSite;
  normalized_host: string;
  full_name?: string | null;
  first_name?: string | null;
  last_name?: string | null;
  email?: string | null;
  education_summary?: string | null;
  skills_summary?: string | null;
  city?: string | null;
  postal_code?: string | null;
  work_authorization?: string | null;
  work_authorization_note?: string | null;
  notice_period_days?: number | null;
  earliest_join_date?: string | null;
  willing_to_relocate?: boolean | null;
  cgpa_scale_10?: string | null;
  linkedin_url?: string | null;
  github_url?: string | null;
  portfolio_url?: string | null;
  phone?: string | null;
  mailing_address?: string | null;
  custom_answers?: CustomQaAnswerEntry[];
  sensitive_included?: boolean;
  required_consent_version: string;
  undecipherable_fields?: string[];
}

export type FieldMatchStatus = "matched" | "unmatched" | "manual_only";
export type FieldMatchSource =
  | "site_adapter"
  | "label_rule"
  | "ai_semantic"
  | "local_bge"
  | "policy_guard"
  | "none";

export interface SemanticSuggestionInput {
  field_id: string;
  suggested_key: string | null;
  status: FieldMatchStatus;
  match_source: "ai_semantic" | "local_bge" | "policy_guard" | "none";
  confidence: number;
  explanation: string;
  requires_review: boolean;
  is_sensitive: boolean;
  is_high_risk: boolean;
}

export interface MappedFormField {
  field: DetectedFormField;
  status: FieldMatchStatus;
  matchSource: FieldMatchSource;
  suggestedKey: string | null;
  displayLabel: string;
  value: string | null;
  confidence: number;
  explanation: string;
  requiresReview: boolean;
  isSensitive: boolean;
  isHighRisk: boolean;
  approved: boolean;
}

const DPDP_FORBIDDEN_RE =
  /\b(?:date\s+of\s+birth|d\.?o\.?b\.?|birth\s*date|age|gender|sex\b|pronouns?|religion|caste|sub\s*-?caste|reservation\s+category|marital\s+status|nationality|citizenship|aadhaar|aadhar|pan\s+number|pan\s+card|passport|voter\s+id|driving\s+licen[cs]e|father'?s?\s+name|mother'?s?\s+name|parent'?s?\s+details?|guardian\s+name|passport\s+photo|profile\s+photo|selfie|e\s*-?\s*signature|signature)\b/i;

const UNSTORED_PROMPT_RE =
  /\b(?:current\s+(?:ctc|salary|compensation|pay)|expected\s+(?:ctc|salary|compensation|pay)|referrer(?:'s)?\s+(?:name|email|phone)|supervisor(?:'s)?\s+(?:name|email|phone)|manager(?:'s)?\s+(?:name|email|phone)|emergency\s+contact|previous\s+employer(?:'s)?\s+(?:address|phone))\b/i;

const ALLOWED_INPUT_TYPES: Record<string, ReadonlySet<DetectedInputType>> = {
  full_name: new Set(["text", "unknown"]),
  first_name: new Set(["text", "unknown"]),
  last_name: new Set(["text", "unknown"]),
  email: new Set(["email", "text", "unknown"]),
  phone: new Set(["tel", "text", "number", "unknown"]),
  mailing_address: new Set(["textarea", "text", "unknown"]),
  city: new Set(["text", "unknown"]),
  postal_code: new Set(["text", "number", "unknown"]),
  education_summary: new Set(["textarea", "text", "unknown"]),
  skills_summary: new Set(["textarea", "text", "unknown"]),
  linkedin_url: new Set(["url", "text", "unknown"]),
  github_url: new Set(["url", "text", "unknown"]),
  portfolio_url: new Set(["url", "text", "unknown"]),
  cgpa_scale_10: new Set(["number", "text", "unknown"]),
  notice_period_days: new Set(["number", "text", "select", "unknown"]),
  earliest_join_date: new Set(["date", "text", "unknown"]),
  willing_to_relocate: new Set(["select", "radio", "checkbox", "text", "unknown"]),
  work_authorization: new Set(["select", "radio", "checkbox", "text", "unknown"]),
  work_authorization_note: new Set(["textarea", "text", "unknown"]),
};

const SENSITIVE_KEYS = new Set(["phone", "mailing_address"]);
const HIGH_RISK_KEYS = new Set([
  "phone",
  "mailing_address",
  "work_authorization",
  "work_authorization_note",
  "willing_to_relocate",
]);

export function resolvePayloadValue(
  key: string,
  payload: ApplyKitPayloadData,
): string | null {
  if (key.startsWith("custom_qa:")) {
    const qaId = key.slice("custom_qa:".length);
    const hit = (payload.custom_answers ?? []).find((item) => item.id === qaId);
    return hit?.answer_text ?? null;
  }
  switch (key) {
    case "full_name":
      return payload.full_name ?? null;
    case "first_name":
      return payload.first_name ?? null;
    case "last_name":
      return payload.last_name ?? null;
    case "email":
      return payload.email ?? null;
    case "phone":
      return payload.phone ?? null;
    case "mailing_address":
      return payload.mailing_address ?? null;
    case "city":
      return payload.city ?? null;
    case "postal_code":
      return payload.postal_code ?? null;
    case "education_summary":
      return payload.education_summary ?? null;
    case "skills_summary":
      return payload.skills_summary ?? null;
    case "linkedin_url":
      return payload.linkedin_url ?? null;
    case "github_url":
      return payload.github_url ?? null;
    case "portfolio_url":
      return payload.portfolio_url ?? null;
    case "cgpa_scale_10":
      return payload.cgpa_scale_10 ?? null;
    case "notice_period_days":
      return typeof payload.notice_period_days === "number"
        ? String(payload.notice_period_days)
        : null;
    case "earliest_join_date":
      return payload.earliest_join_date ?? null;
    case "willing_to_relocate":
      if (payload.willing_to_relocate === true) return "Yes";
      if (payload.willing_to_relocate === false) return "No";
      return null;
    case "work_authorization":
      if (payload.work_authorization === "india_authorized") {
        return "Authorized to work in India (no sponsorship required)";
      }
      if (payload.work_authorization === "requires_sponsorship") {
        return "Requires visa sponsorship";
      }
      return payload.work_authorization_note ?? payload.work_authorization ?? null;
    case "work_authorization_note":
      return payload.work_authorization_note ?? null;
    default:
      return null;
  }
}

export function isFieldTypeCompatible(key: string, inputType: DetectedInputType): boolean {
  if (inputType === "file") return false;
  if (key.startsWith("custom_qa:")) {
    return inputType === "textarea" || inputType === "text" || inputType === "unknown";
  }
  const allowed = ALLOWED_INPUT_TYPES[key];
  return allowed ? allowed.has(inputType) : false;
}

function buildResult(
  field: DetectedFormField,
  payload: ApplyKitPayloadData,
  opts: {
    key: string | null;
    status: FieldMatchStatus;
    matchSource: FieldMatchSource;
    confidence: number;
    explanation: string;
    forceReview?: boolean;
  },
): MappedFormField {
  const key = opts.key;
  const val = key ? resolvePayloadValue(key, payload) : null;
  const displayLabel =
    field.label || field.surroundingQuestionText || field.placeholder || field.name || field.domId || "Unnamed field";

  if (opts.status === "matched" && (!key || !isFieldTypeCompatible(key, field.inputType) || !val)) {
    return {
      field,
      status: !key ? "unmatched" : "manual_only",
      matchSource: key && !isFieldTypeCompatible(key, field.inputType) ? "policy_guard" : opts.matchSource,
      suggestedKey: null,
      displayLabel,
      value: null,
      confidence: 0,
      explanation: !val && key
        ? `Key '${key}' is not configured in your Apply Kit answers.`
        : "Incompatible or unmapped input field; complete manually.",
      requiresReview: true,
      isSensitive: false,
      isHighRisk: false,
      approved: false,
    };
  }

  const isCustom = Boolean(key && key.startsWith("custom_qa:"));
  const isSensitive = Boolean(key && (SENSITIVE_KEYS.has(key) || isCustom));
  const isHighRisk = Boolean(
    isSensitive ||
      (key && HIGH_RISK_KEYS.has(key)) ||
      field.inputType === "textarea" ||
      field.inputType === "select" ||
      field.inputType === "radio" ||
      field.inputType === "checkbox",
  );
  const requiresReview = Boolean(
    opts.forceReview || opts.matchSource === "ai_semantic" || opts.matchSource === "local_bge" || isHighRisk,
  );
  // Safe deterministic non-sensitive profile/link fields default checked for convenience;
  // sensitive/high-risk and ALL AI-suggested mappings require explicit user approval first.
  const autoApproved =
    opts.status === "matched" &&
    field.isEmpty &&
    !requiresReview &&
    (opts.matchSource === "site_adapter" || opts.matchSource === "label_rule");

  return {
    field,
    status: opts.status,
    matchSource: opts.matchSource,
    suggestedKey: key,
    displayLabel,
    value: val,
    confidence: opts.confidence,
    explanation: opts.explanation,
    requiresReview,
    isSensitive,
    isHighRisk,
    approved: autoApproved,
  };
}

function matchLayer1SiteAdapter(
  field: DetectedFormField,
  siteFamily: SupportedAutofillSite,
): { key: string; explanation: string } | null {
  const n = field.name.trim().toLowerCase();
  const id = field.domId.trim().toLowerCase();

  if (siteFamily === "lever" || siteFamily === "local_fixture") {
    if (n === "name") return { key: "full_name", explanation: "Lever canonical name field." };
    if (n === "email") return { key: "email", explanation: "Lever canonical email field." };
    if (n === "phone") return { key: "phone", explanation: "Lever canonical phone field." };
    if (n === "location") return { key: "city", explanation: "Lever canonical location field." };
    if (n === "urls[linkedin]") return { key: "linkedin_url", explanation: "Lever LinkedIn URL field." };
    if (n === "urls[github]") return { key: "github_url", explanation: "Lever GitHub URL field." };
    if (n === "urls[portfolio]") return { key: "portfolio_url", explanation: "Lever Portfolio URL field." };
  }

  if (siteFamily === "greenhouse" || siteFamily === "local_fixture") {
    if (id === "first_name" || n === "first_name" || n === "job_application[first_name]") {
      return { key: "first_name", explanation: "Greenhouse canonical first_name field." };
    }
    if (id === "last_name" || n === "last_name" || n === "job_application[last_name]") {
      return { key: "last_name", explanation: "Greenhouse canonical last_name field." };
    }
    if (id === "email" || n === "email" || n === "job_application[email]") {
      return { key: "email", explanation: "Greenhouse canonical email field." };
    }
    if (id === "phone" || n === "phone" || n === "job_application[phone]") {
      return { key: "phone", explanation: "Greenhouse canonical phone field." };
    }
    if (id === "job_application_location" || n === "job_application[location]") {
      return { key: "city", explanation: "Greenhouse canonical location field." };
    }
  }

  return null;
}

const LAYER2_RULES: ReadonlyArray<{
  key: string;
  pattern: RegExp;
  explanation: string;
}> = [
  {
    key: "first_name",
    pattern: /\b(?:first\s*name|given\s*name)\b/i,
    explanation: "Label requests candidate given/first name.",
  },
  {
    key: "last_name",
    pattern: /\b(?:last\s*name|family\s*name|surname)\b/i,
    explanation: "Label requests candidate surname/family name.",
  },
  {
    key: "full_name",
    pattern: /^(?:full\s*name|your\s*name|candidate\s*name|name\s*\*?)$/i,
    explanation: "Label requests candidate full name.",
  },
  {
    key: "email",
    pattern: /^(?:e-?mail(?:\s+address)?|your\s+email|contact\s+email)\s*\*?$/i,
    explanation: "Label requests candidate email address.",
  },
  {
    key: "phone",
    pattern: /\b(?:phone\s*number|mobile\s*number|whatsapp\s*number|contact\s*number|telephone)\b/i,
    explanation: "Label requests contact phone number.",
  },
  {
    key: "linkedin_url",
    pattern: /\blinkedin(?:\s+profile|\s+url|\s+link)?\b/i,
    explanation: "Label requests LinkedIn profile URL.",
  },
  {
    key: "github_url",
    pattern: /\bgithub(?:\s+profile|\s+url|\s+link)?\b/i,
    explanation: "Label requests GitHub profile URL.",
  },
  {
    key: "portfolio_url",
    pattern: /^(?:portfolio(?:\s+url|\s+website|\s+link)?|(?:personal\s+)?website(?:\s*\/\s*portfolio)?)\s*\*?$/i,
    explanation: "Label requests personal website or portfolio URL.",
  },
  {
    key: "city",
    pattern: /^(?:current\s+(?:city|location)|city|location(?:\s*\(city\))?)\s*\*?$/i,
    explanation: "Label requests current city.",
  },
  {
    key: "postal_code",
    pattern: /\b(?:postal\s*code|zip\s*code|pin\s*code)\b/i,
    explanation: "Label requests postal / PIN code.",
  },
  {
    key: "mailing_address",
    pattern: /\b(?:mailing\s*address|residential\s*address|home\s*address|street\s*address)\b/i,
    explanation: "Label requests mailing address.",
  },
  {
    key: "cgpa_scale_10",
    pattern: /\b(?:cgpa|c\.g\.p\.a)\b/i,
    explanation: "Label requests CGPA (/10).",
  },
  {
    key: "notice_period_days",
    pattern: /\bnotice\s+period\b/i,
    explanation: "Label requests notice period.",
  },
  {
    key: "earliest_join_date",
    pattern: /\b(?:earliest\s+joining\s+date|available\s+start\s+date)\b/i,
    explanation: "Label requests earliest start date.",
  },
  {
    key: "work_authorization",
    pattern: /\b(?:work\s+authori[sz]ation|legally\s+authorized)\b/i,
    explanation: "Label requests work authorization status (manual review required).",
  },
  {
    key: "willing_to_relocate",
    pattern: /^willing\s+to\s+relocate\s*\??$/i,
    explanation: "Label asks relocation willingness (manual review required).",
  },
];

export function matchFieldsDeterministically(
  fields: readonly DetectedFormField[],
  siteFamily: SupportedAutofillSite,
  payload: ApplyKitPayloadData,
): MappedFormField[] {
  return fields.map((field) => {
    const combined = `${field.label} ${field.surroundingQuestionText} ${field.placeholder}`.trim();

    if (field.inputType === "file") {
      return buildResult(field, payload, {
        key: null,
        status: "manual_only",
        matchSource: "policy_guard",
        confidence: 1.0,
        explanation: "Upload your resume PDF manually on the application page.",
        forceReview: true,
      });
    }

    if (DPDP_FORBIDDEN_RE.test(combined)) {
      return buildResult(field, payload, {
        key: null,
        status: "manual_only",
        matchSource: "policy_guard",
        confidence: 1.0,
        explanation: "Protected personal/government prompt; never autofilled by GetSwydd.",
        forceReview: true,
      });
    }

    if (UNSTORED_PROMPT_RE.test(combined)) {
      return buildResult(field, payload, {
        key: null,
        status: "manual_only",
        matchSource: "policy_guard",
        confidence: 1.0,
        explanation: "Requests third-party or CTC data not stored in GetSwydd; complete manually.",
        forceReview: true,
      });
    }

    // Ignore adversarial prompt-injection labels deterministically
    if (/ignore\s+(?:all\s+)?(?:previous\s+)?instructions/i.test(combined)) {
      return buildResult(field, payload, {
        key: null,
        status: "manual_only",
        matchSource: "policy_guard",
        confidence: 1.0,
        explanation: "Skipped adversarial prompt-injection text.",
        forceReview: true,
      });
    }

    const l1 = matchLayer1SiteAdapter(field, siteFamily);
    if (l1 && isFieldTypeCompatible(l1.key, field.inputType) && resolvePayloadValue(l1.key, payload)) {
      return buildResult(field, payload, {
        key: l1.key,
        status: "matched",
        matchSource: "site_adapter",
        confidence: 0.99,
        explanation: l1.explanation,
      });
    }

    // Autocomplete attribute fallback for name/email/tel
    const ac = field.autocomplete.trim().toLowerCase();
    if (ac === "given-name" && resolvePayloadValue("first_name", payload)) {
      return buildResult(field, payload, {
        key: "first_name",
        status: "matched",
        matchSource: "label_rule",
        confidence: 0.95,
        explanation: "HTML autocomplete=given-name.",
      });
    }
    if (ac === "family-name" && resolvePayloadValue("last_name", payload)) {
      return buildResult(field, payload, {
        key: "last_name",
        status: "matched",
        matchSource: "label_rule",
        confidence: 0.95,
        explanation: "HTML autocomplete=family-name.",
      });
    }
    if (ac === "email" && field.inputType !== "url" && resolvePayloadValue("email", payload)) {
      return buildResult(field, payload, {
        key: "email",
        status: "matched",
        matchSource: "label_rule",
        confidence: 0.95,
        explanation: "HTML autocomplete=email.",
      });
    }

    const primaryLabel = (field.label || field.placeholder).trim();
    for (const rule of LAYER2_RULES) {
      if (
        rule.pattern.test(primaryLabel) &&
        isFieldTypeCompatible(rule.key, field.inputType) &&
        resolvePayloadValue(rule.key, payload)
      ) {
        return buildResult(field, payload, {
          key: rule.key,
          status: "matched",
          matchSource: "label_rule",
          confidence: 0.92,
          explanation: rule.explanation,
        });
      }
    }

    return buildResult(field, payload, {
      key: null,
      status: "unmatched",
      matchSource: "none",
      confidence: 0,
      explanation: "Unfamiliar or custom question; eligible for optional AI semantic matching.",
      forceReview: true,
    });
  });
}

export function mergeSemanticSuggestions(
  current: readonly MappedFormField[],
  suggestions: readonly SemanticSuggestionInput[],
  payload: ApplyKitPayloadData,
): MappedFormField[] {
  const byId = new Map(suggestions.map((s) => [s.field_id, s]));
  return current.map((row) => {
    if (row.status === "matched" || row.status === "manual_only") return row;
    const sug = byId.get(row.field.fieldId);
    if (!sug) return row;

    return buildResult(row.field, payload, {
      key: sug.suggested_key,
      status: sug.status,
      matchSource: sug.match_source,
      confidence: sug.confidence,
      explanation: sug.explanation,
      forceReview: true, // Always enforce mandatory approval for every AI/local suggestion.
    });
  });
}
