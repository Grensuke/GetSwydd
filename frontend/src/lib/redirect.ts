/**
 * Validate redirect targets so only safe, same-origin relative paths are allowed.
 * Rejects protocol-relative ("//"), backslashes, and full URLs/schemes.
 */
export function sanitizeNextPath(
  nextParam: string | null | undefined,
  fallback = "/dashboard",
): string {
  if (!nextParam) return fallback;
  const trimmed = nextParam.trim();
  if (!trimmed.startsWith("/") || trimmed.startsWith("//") || trimmed.includes("\\")) {
    return fallback;
  }
  try {
    const parsed = new URL(trimmed, "http://localhost");
    if (parsed.origin !== "http://localhost") return fallback;
    if (!parsed.pathname.startsWith("/") || parsed.pathname.startsWith("//")) {
      return fallback;
    }
    return `${parsed.pathname}${parsed.search}${parsed.hash}`;
  } catch {
    return fallback;
  }
}
