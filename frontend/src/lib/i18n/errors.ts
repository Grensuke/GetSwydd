const KNOWN_ERROR_KEYS = {
  INVALID_CREDENTIALS: "invalidCredentials",
  EMAIL_EXISTS: "emailExists",
  UNAUTHORIZED: "unauthorized",
  FORBIDDEN: "forbidden",
  NOT_FOUND: "notFound",
  CONFLICT: "conflict",
  VALIDATION_ERROR: "validationError",
  RATE_LIMITED: "rateLimited",
  UPSTREAM_ERROR: "upstreamError",
  PRIVACY_GATE_BLOCKED: "privacyGateBlocked",
  SOURCE_POLICY_VIOLATION: "sourcePolicyViolation",
  INVALID_TOKEN: "invalidToken",
  INVALID_UNSUBSCRIBE_TOKEN: "invalidUnsubscribeToken",
  RESUME_SCANNED_NEEDS_OCR: "resumeScannedNeedsOcr",
  INTERNAL_ERROR: "internalError",
  NETWORK_ERROR: "networkError",
  UNKNOWN_ERROR: "unknownError",
} as const;

export type ErrorMessageKey = (typeof KNOWN_ERROR_KEYS)[keyof typeof KNOWN_ERROR_KEYS];

export function mapApiErrorToKey(
  code?: string | null,
  status?: number,
): ErrorMessageKey {
  if (code && code in KNOWN_ERROR_KEYS) {
    return KNOWN_ERROR_KEYS[code as keyof typeof KNOWN_ERROR_KEYS];
  }
  if (status === 401) return "unauthorized";
  if (status === 403) return "forbidden";
  if (status === 404) return "notFound";
  if (status === 409) return "conflict";
  if (status === 422) return "validationError";
  if (status === 429) return "rateLimited";
  if (status && status >= 500) return "internalError";
  return "unknownError";
}

export const formatApiError = mapApiErrorToKey;
