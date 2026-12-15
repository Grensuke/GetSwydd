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
  token: string,
  path: string,
  init: { method: "GET" | "POST"; body?: unknown },
): Promise<T> {
  const response = await fetch(`${apiBaseUrl}${path}`, {
    method: init.method,
    credentials: "omit",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
      "X-Requested-With": "GetSwydd",
    },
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

export function fetchExtensionStatus(
  apiBaseUrl: string,
  token: string,
): Promise<ExtensionStatusPayload> {
  return requestExtensionJson<ExtensionStatusPayload>(
    apiBaseUrl,
    token,
    "/api/v1/extension/captures/status",
    { method: "GET" },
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
