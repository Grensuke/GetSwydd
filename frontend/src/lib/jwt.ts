/**
 * Optimistic client/proxy JWT expiry check (no signature verification here;
 * FastAPI cryptographically verifies every API request).
 */
export function isJwtUnexpired(token: string | undefined, skewMs = 5000): boolean {
  if (!token) return false;
  const parts = token.split(".");
  if (parts.length !== 3 || !parts[1]) return false;
  try {
    const base64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    const padded = base64.padEnd(base64.length + ((4 - (base64.length % 4)) % 4), "=");
    const json = atob(padded);
    const payload = JSON.parse(json) as { exp?: number };
    if (typeof payload.exp !== "number") return false;
    return payload.exp * 1000 > Date.now() + skewMs;
  } catch {
    return false;
  }
}
