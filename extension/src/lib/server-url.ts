export const DEV_DEFAULT_API_URL = "http://localhost:8000";
export const DEV_DEFAULT_APP_URL = "http://localhost:3000";

export interface ServerBuildEnv {
  buildTarget?: string;
  prodApiUrl?: string;
  prodAppUrl?: string;
}

export function isProductionExtensionBuild(env: ServerBuildEnv): boolean {
  return env.buildTarget === "production";
}

function parseUrlStrict(raw: string): URL | null {
  try {
    const url = new URL(raw.trim());
    if (url.username || url.password) return null;
    if (url.search || url.hash) return null;
    return url;
  } catch {
    return null;
  }
}

export function validateDevLoopbackOrigin(raw: string): string | null {
  const url = parseUrlStrict(raw);
  if (!url) return null;
  if (url.protocol !== "http:" && url.protocol !== "https:") return null;
  const host = url.hostname.toLowerCase();
  if (host !== "localhost" && host !== "127.0.0.1") {
    return null;
  }
  return url.origin;
}

const _FORBIDDEN_PROD_HOSTS = new Set(["localhost", "127.0.0.1", "::1", "[::1]", "0.0.0.0"]);

export function validateProdHttpsOrigin(raw: string | undefined): string | null {
  if (!raw || raw.includes("*")) return null;
  const url = parseUrlStrict(raw);
  if (!url || url.protocol !== "https:") return null;
  const host = url.hostname.toLowerCase();
  if (_FORBIDDEN_PROD_HOSTS.has(host) || host.endsWith(".localhost")) {
    return null;
  }
  return url.origin;
}

export function resolveApiBaseUrl(
  candidateOverride: string | undefined,
  env: ServerBuildEnv = getRuntimeBuildEnv(),
): { ok: true; url: string; locked: boolean } | { ok: false; error: string } {
  if (isProductionExtensionBuild(env)) {
    const lockedOrigin = validateProdHttpsOrigin(env.prodApiUrl);
    if (!lockedOrigin) {
      return {
        ok: false,
        error: "Production build is missing a valid HTTPS VITE_GETSWYDD_API_URL.",
      };
    }
    if (candidateOverride && candidateOverride.trim() && candidateOverride.trim() !== lockedOrigin) {
      return {
        ok: false,
        error: "Server URL is locked in production builds.",
      };
    }
    return { ok: true, url: lockedOrigin, locked: true };
  }

  const candidate = (candidateOverride ?? "").trim() || DEV_DEFAULT_API_URL;
  const validLoopback = validateDevLoopbackOrigin(candidate);
  if (!validLoopback) {
    return {
      ok: false,
      error: "Dev builds only allow http://localhost:<port> or http://127.0.0.1:<port>.",
    };
  }
  return { ok: true, url: validLoopback, locked: false };
}

export function resolveAppBaseUrl(
  apiBaseUrl: string,
  env: ServerBuildEnv = getRuntimeBuildEnv(),
): string {
  if (isProductionExtensionBuild(env)) {
    return validateProdHttpsOrigin(env.prodAppUrl) ?? apiBaseUrl;
  }
  const loopback = parseUrlStrict(apiBaseUrl);
  if (loopback && (loopback.hostname === "localhost" || loopback.hostname === "127.0.0.1")) {
    return `${loopback.protocol}//${loopback.hostname}:3000`;
  }
  return DEV_DEFAULT_APP_URL;
}

export function getRuntimeBuildEnv(): ServerBuildEnv {
  return {
    buildTarget: import.meta.env.VITE_EXTENSION_BUILD_TARGET as string | undefined,
    prodApiUrl: import.meta.env.VITE_GETSWYDD_API_URL as string | undefined,
    prodAppUrl: import.meta.env.VITE_GETSWYDD_APP_URL as string | undefined,
  };
}
