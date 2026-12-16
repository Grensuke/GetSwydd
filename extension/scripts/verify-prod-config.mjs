#!/usr/bin/env node
/**
 * Production extension build config validator (P2-M7).
 * Ensures https:// API/App origins (no localhost, no wildcards) and exact
 * chrome-extension://<32-char-[a-p]-id> allowlist entries in EXTENSION_ALLOWED_ORIGINS.
 */

const CHROME_ORIGIN_RE = /^chrome-extension:\/\/[a-p]{32}$/;
const FORBIDDEN_HOSTS = new Set(["localhost", "127.0.0.1", "::1", "[::1]", "0.0.0.0"]);

export function validateProdOriginValue(label, rawValue) {
  const value = (rawValue ?? "").trim();
  if (!value) {
    throw new Error(`${label} is required for a production extension build.`);
  }
  if (value.includes("*")) {
    throw new Error(`${label} must not contain wildcard characters (*).`);
  }
  let parsed;
  try {
    parsed = new URL(value);
  } catch {
    throw new Error(`${label} must be a valid URL (got ${value}).`);
  }
  if (parsed.protocol !== "https:") {
    throw new Error(`${label} must use https:// in production (got ${parsed.protocol}).`);
  }
  const host = parsed.hostname.toLowerCase();
  if (FORBIDDEN_HOSTS.has(host) || host.endsWith(".localhost")) {
    throw new Error(`${label} must not point to localhost or loopback (${host}).`);
  }
  return parsed.origin;
}

export function validateExtensionAllowedOrigins(rawAllowlist) {
  const raw = (rawAllowlist ?? "").trim();
  if (!raw) {
    throw new Error(
      "EXTENSION_ALLOWED_ORIGINS must be configured with exact chrome-extension://<32-char-id> entries.",
    );
  }
  const parts = raw
    .split(",")
    .map((s) => s.trim().replace(/\/+$/, ""))
    .filter(Boolean);
  if (parts.length === 0) {
    throw new Error("EXTENSION_ALLOWED_ORIGINS cannot be empty.");
  }
  for (const origin of parts) {
    if (origin.includes("*") || !CHROME_ORIGIN_RE.test(origin)) {
      throw new Error(
        `Invalid EXTENSION_ALLOWED_ORIGINS entry "${origin}": expected exact chrome-extension://<32-char-[a-p]-id> with no wildcards.`,
      );
    }
  }
  return parts;
}

function main() {
  const apiUrl = validateProdOriginValue("VITE_GETSWYDD_API_URL", process.env.VITE_GETSWYDD_API_URL);
  const appUrl = validateProdOriginValue("VITE_GETSWYDD_APP_URL", process.env.VITE_GETSWYDD_APP_URL);
  const extOrigins = validateExtensionAllowedOrigins(process.env.EXTENSION_ALLOWED_ORIGINS);
  console.log(
    JSON.stringify({
      ok: true,
      apiUrl,
      appUrl,
      extensionAllowedOrigins: extOrigins,
    }),
  );
}

if (import.meta.url === `file://${process.argv[1]}` || process.argv[1]?.endsWith("verify-prod-config.mjs")) {
  try {
    main();
  } catch (err) {
    console.error(err instanceof Error ? err.message : String(err));
    process.exit(1);
  }
}
