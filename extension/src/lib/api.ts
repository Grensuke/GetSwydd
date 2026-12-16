import type {
  ApplyKitPayloadData,
  SemanticSuggestionInput,
} from "./field-matcher";
import type { DetectedInputType, DetectedTagName } from "./form-dom";
import type { SupportedAutofillSite } from "./policy";

export interface ExtensionStatusPayload {
  connected: boolean;
  user_display_name: string;
  scopes: string[];
  token_prefix: string;
  expires_at: string;
  preview_remaining_today: number;
  captures_remaining_today: number;
}

export interface DuplicateMatchInfo {
  job_id: string;
  title: string;
  company: string;
  visibility: "shared" | "private";
  message: string;
}

export interface ExtensionPreviewResponse {
  title: string;
  company: string;
  location: string | null;
  location_raw: string;
  is_remote: boolean;
  opportunity_type: "internship" | "job";
  apply_url: string | null;
  source_label: string;
  description_text: string;
  deadline: string | null;
  deadline_source: string;
  stipend_min: number | null;
  stipend_max: number | null;
  salary_min: number | null;
  salary_max: number | null;
  currency: string | null;
  compensation_period: "monthly" | "annual" | "hourly" | "unknown";
  required_skills: string[];
  preferred_skills: string[];
  min_grad_year: number | null;
  max_grad_year: number | null;
  min_experience_years: number | null;
  used_llm: boolean;
  llm_fallback_reason: string | null;
  duplicate_match: DuplicateMatchInfo | null;
  preview_remaining_today: number;
  captures_remaining_today: number;
}

export interface ExtensionConfirmPayload {
  title: string;
  company: string;
  location: string | null;
  is_remote: boolean;
  opportunity_type: "internship" | "job";
  apply_url: string | null;
  description_text: string;
  deadline: string | null;
  stipend_min: number | null;
  stipend_max: number | null;
  salary_min: number | null;
  salary_max: number | null;
  currency: string | null;
  compensation_period: "monthly" | "annual" | "hourly" | "unknown";
  required_skills: string[];
  preferred_skills: string[];
  min_grad_year: number | null;
  max_grad_year: number | null;
  min_experience_years: number | null;
}

export interface ExtensionConfirmResponse {
  job_id: string;
  title: string;
  company: string;
  source_label: string;
  visibility: "private" | "shared";
  origin: string;
  matched_immediately: boolean;
  filter_rejection_reason?: string | null;
  filter_rejection_message?: string | null;
  filter_rejection_action?: "preferences" | "profile" | "none" | null;
  saved_to_tracker: boolean;
  already_existed: boolean;
  duplicate_kind: "private" | "shared" | null;
  message: string;
  captures_remaining_today: number;
}

export class ExtensionApiError extends Error {
  status: number;
  code: string;

  constructor(message: string, status: number, code = "REQUEST_FAILED") {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function requestExtensionJson<T>(
  apiBaseUrl: string,
  token: string | null,
  path: string,
  init: { method: "GET" | "POST"; body?: unknown },
): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-Requested-With": "GetSwydd",
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const response = await fetch(`${apiBaseUrl}${path}`, {
    method: init.method,
    credentials: "omit",
    headers,
    ...(init.body !== undefined ? { body: JSON.stringify(init.body) } : {}),
  });

  let parsed: unknown = null;
  try {
    parsed = await response.json();
  } catch {
    parsed = null;
  }

  if (!response.ok) {
    const errObj = (parsed as { error?: { code?: string; message?: string } } | null)?.error;
    const msg =
      errObj?.message ??
      (response.status === 429
        ? "Daily capture quota or AI budget limit reached. Try again later."
        : response.status === 401
          ? "Extension token invalid, expired, or revoked. Reconnect from GetSwydd Settings."
          : `Request failed (HTTP ${response.status}).`);
    throw new ExtensionApiError(msg, response.status, errObj?.code ?? `HTTP_${response.status}`);
  }

  return parsed as T;
}

export interface ExtensionApplyResolveResponse {
  supported: boolean;
  site_family: SupportedAutofillSite | null;
  blocked_reason: string | null;
  job_matched: boolean;
  job_id: string | null;
  job_title: string | null;
  company: string | null;
  apply_url: string | null;
  application_status: string | null;
  has_confirmed_profile: boolean;
  answers_configured: boolean;
  has_phone: boolean;
  has_mailing_address: boolean;
  custom_qa_count: number;
  undecipherable_fields: string[];
  required_consent_version: string;
}

export interface SemanticFieldCandidatePayload {
  field_id: string;
  label: string;
  surrounding_question_text: string;
  placeholder: string;
  input_type: DetectedInputType;
  tag_name: DetectedTagName;
  options: string[];
  required: boolean;
}

export interface SemanticFieldMatchResponse {
  site_family: SupportedAutofillSite;
  provider_used: string;
  cached: boolean;
  degraded_reason: string | null;
  suggestions: SemanticSuggestionInput[];
}

export interface ExtensionConfirmSubmittedRequest {
  job_id: string;
  target_url: string;
  frame_origins: string[];
  confirmed_review: boolean;
  explicit_consent_version: string;
  checked_keys: string[];
  ai_approved_keys: string[];
  note?: string | null;
}

export interface ExtensionConfirmSubmittedResponse {
  job_id: string;
  application_id: string;
  status: string;
  user_job_status: string;
  approval_log: {
    id: string;
    event_type: string;
    consent_version: string;
    checked_keys: string[];
    confirmed_at: string;
  };
}

export interface ExtensionPairingExchangeResponse {
  token: {
    id: string;
    name: string;
    token_prefix: string;
    scopes: string[];
    expires_at: string;
  };
  raw_token: string;
}

export function exchangeExtensionPairingCode(
  apiBaseUrl: string,
  pairingCode: string,
): Promise<ExtensionPairingExchangeResponse> {
  return requestExtensionJson<ExtensionPairingExchangeResponse>(
    apiBaseUrl,
    null,
    "/api/v1/extension/pair/exchange",
    { method: "POST", body: { pairing_code: pairingCode } },
  );
}

export function fetchExtensionStatus(
  apiBaseUrl: string,
  token: string,
): Promise<ExtensionStatusPayload> {
  return requestExtensionJson<ExtensionStatusPayload>(
    apiBaseUrl,
    token,
    "/api/v1/extension/status",
    { method: "GET" },
  );
}

export function resolveApplyKitTab(
  apiBaseUrl: string,
  token: string,
  targetUrl: string,
  frameOrigins: string[] = [],
): Promise<ExtensionApplyResolveResponse> {
  const params = new URLSearchParams({ tab_url: targetUrl });
  if (frameOrigins.length > 0) {
    params.set("frame_origins", frameOrigins.join(","));
  }
  return requestExtensionJson<ExtensionApplyResolveResponse>(
    apiBaseUrl,
    token,
    `/api/v1/extension/apply-kit/resolve?${params.toString()}`,
    { method: "GET" },
  );
}

export function fetchApplyKitPayload(
  apiBaseUrl: string,
  token: string,
  payload: {
    target_url: string;
    frame_origins: string[];
    include_sensitive_contact: boolean;
  },
): Promise<ApplyKitPayloadData> {
  return requestExtensionJson<ApplyKitPayloadData>(
    apiBaseUrl,
    token,
    "/api/v1/extension/apply-kit/payload",
    { method: "POST", body: payload },
  );
}

export function requestSemanticFieldMatch(
  apiBaseUrl: string,
  token: string,
  payload: {
    target_url: string;
    frame_origins: string[];
    fields: SemanticFieldCandidatePayload[];
  },
): Promise<SemanticFieldMatchResponse> {
  return requestExtensionJson<SemanticFieldMatchResponse>(
    apiBaseUrl,
    token,
    "/api/v1/extension/apply-kit/semantic-match",
    { method: "POST", body: payload },
  );
}

export function confirmApplyKitSubmitted(
  apiBaseUrl: string,
  token: string,
  payload: ExtensionConfirmSubmittedRequest,
): Promise<ExtensionConfirmSubmittedResponse> {
  return requestExtensionJson<ExtensionConfirmSubmittedResponse>(
    apiBaseUrl,
    token,
    "/api/v1/extension/apply-kit/confirm-submitted",
    { method: "POST", body: payload },
  );
}

export function requestExtensionPreview(
  apiBaseUrl: string,
  token: string,
  payload: { pasted_text: string; apply_url: string | null },
): Promise<ExtensionPreviewResponse> {
  return requestExtensionJson<ExtensionPreviewResponse>(
    apiBaseUrl,
    token,
    "/api/v1/extension/captures/preview",
    { method: "POST", body: payload },
  );
}

export function confirmExtensionCapture(
  apiBaseUrl: string,
  token: string,
  payload: ExtensionConfirmPayload,
): Promise<ExtensionConfirmResponse> {
  return requestExtensionJson<ExtensionConfirmResponse>(
    apiBaseUrl,
    token,
    "/api/v1/extension/captures",
    { method: "POST", body: payload },
  );
}
