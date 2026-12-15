export interface TabPolicyDecision {
  allowed: boolean;
  domain: string | null;
  cleanUrl: string | null;
  sourceLabel: string;
  blockedReason: string | null;
}

const REFUSED_DOMAINS = [
  { platform: "Internshala", suffixes: ["internshala.com"] },
  { platform: "Naukri", suffixes: ["naukri.com"] },
  { platform: "LinkedIn", suffixes: ["linkedin.com", "lnkd.in"] },
] as const;

function matchesDomain(host: string, suffix: string): boolean {
  return host === suffix || host.endsWith(`.${suffix}`);
}

export function inspectTabUrl(rawUrl: string | undefined | null): TabPolicyDecision {
  if (!rawUrl || !rawUrl.trim()) {
    return {
      allowed: false,
      domain: null,
      cleanUrl: null,
      sourceLabel: "Added by you",
      blockedReason: "Open a job or internship webpage first, then click GetSwydd.",
    };
  }

  let parsed: URL;
  try {
    parsed = new URL(rawUrl.trim());
  } catch {
    return {
      allowed: false,
      domain: null,
      cleanUrl: null,
      sourceLabel: "Added by you",
      blockedReason: "This tab does not have a captureable web URL.",
    };
  }

  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return {
      allowed: false,
      domain: parsed.protocol.replace(":", ""),
      cleanUrl: null,
      sourceLabel: "Added by you",
      blockedReason: "Chrome internal or local file tabs cannot be captured.",
    };
  }

  const host = parsed.hostname.toLowerCase();
  const displayDomain = host.replace(/^www\./, "");

  for (const blocked of REFUSED_DOMAINS) {
    if (blocked.suffixes.some((suffix) => matchesDomain(host, suffix))) {
      return {
        allowed: false,
        domain: displayDomain,
        cleanUrl: null,
        sourceLabel: "Added by you",
        blockedReason: `GetSwydd does not capture listings from ${blocked.platform} (${displayDomain}) to respect platform terms.`,
      };
    }
  }

  const sourceLabel = matchesDomain(host, "unstop.com") ? "Source: Unstop" : "Added by you";
  return {
    allowed: true,
    domain: displayDomain,
    cleanUrl: parsed.toString(),
    sourceLabel,
    blockedReason: null,
  };
}

export type SupportedAutofillSite = "greenhouse" | "lever" | "unstop" | "local_fixture";

export interface AutofillTargetDecision {
  supported: boolean;
  siteFamily: SupportedAutofillSite | null;
  domain: string | null;
  cleanUrl: string | null;
  isEmbeddedGreenhouse: boolean;
  blockedReason: string | null;
}

const GREENHOUSE_SUFFIXES = [
  "boards.greenhouse.io",
  "job-boards.greenhouse.io",
  "job-boards.eu.greenhouse.io",
  "boards.eu.greenhouse.io",
] as const;

const LEVER_SUFFIXES = ["jobs.lever.co", "jobs.eu.lever.co"] as const;
const UNSTOP_JOB_PATH_RE = /^\/(?:jobs|internships|competitions)(?:\/|$)/i;

export function inspectAutofillTarget(
  rawUrl: string | undefined | null,
  frameOrigins: readonly string[] = [],
  allowDevLocalhost = false,
): AutofillTargetDecision {
  if (!rawUrl || !rawUrl.trim()) {
    return {
      supported: false,
      siteFamily: null,
      domain: null,
      cleanUrl: null,
      isEmbeddedGreenhouse: false,
      blockedReason: "Open a Greenhouse, Lever, or Unstop application tab first.",
    };
  }

  let parsed: URL;
  try {
    parsed = new URL(rawUrl.trim());
  } catch {
    return {
      supported: false,
      siteFamily: null,
      domain: null,
      cleanUrl: null,
      isEmbeddedGreenhouse: false,
      blockedReason: "This tab does not have a valid web URL.",
    };
  }

  const host = parsed.hostname.toLowerCase();
  const displayDomain = host.replace(/^www\./, "");

  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return {
      supported: false,
      siteFamily: null,
      domain: displayDomain,
      cleanUrl: null,
      isEmbeddedGreenhouse: false,
      blockedReason: "Browser internal or local file tabs are not supported.",
    };
  }

  const isLocal = host === "127.0.0.1" || host === "localhost";
  if (isLocal) {
    if (!allowDevLocalhost) {
      return {
        supported: false,
        siteFamily: null,
        domain: displayDomain,
        cleanUrl: null,
        isEmbeddedGreenhouse: false,
        blockedReason: "Localhost test pages are disabled in production extension builds.",
      };
    }
    return {
      supported: true,
      siteFamily: "local_fixture",
      domain: displayDomain,
      cleanUrl: parsed.toString(),
      isEmbeddedGreenhouse: false,
      blockedReason: null,
    };
  }

  if (parsed.protocol !== "https:") {
    return {
      supported: false,
      siteFamily: null,
      domain: displayDomain,
      cleanUrl: null,
      isEmbeddedGreenhouse: false,
      blockedReason: "Only HTTPS application pages are allowed for autofill.",
    };
  }

  for (const blocked of REFUSED_DOMAINS) {
    if (blocked.suffixes.some((suffix) => matchesDomain(host, suffix))) {
      return {
        supported: false,
        siteFamily: null,
        domain: displayDomain,
        cleanUrl: null,
        isEmbeddedGreenhouse: false,
        blockedReason: `GetSwydd never interacts with ${blocked.platform} forms (${displayDomain}).`,
      };
    }
  }

  if (GREENHOUSE_SUFFIXES.some((s) => host === s)) {
    return {
      supported: true,
      siteFamily: "greenhouse",
      domain: displayDomain,
      cleanUrl: parsed.toString(),
      isEmbeddedGreenhouse: false,
      blockedReason: null,
    };
  }

  if (LEVER_SUFFIXES.some((s) => host === s)) {
    return {
      supported: true,
      siteFamily: "lever",
      domain: displayDomain,
      cleanUrl: parsed.toString(),
      isEmbeddedGreenhouse: false,
      blockedReason: null,
    };
  }

  if ((host === "unstop.com" || host === "www.unstop.com") && UNSTOP_JOB_PATH_RE.test(parsed.pathname)) {
    return {
      supported: true,
      siteFamily: "unstop",
      domain: displayDomain,
      cleanUrl: parsed.toString(),
      isEmbeddedGreenhouse: false,
      blockedReason: null,
    };
  }

  // Verified embedded Greenhouse iframe (#grnhse_iframe) on employer career pages.
  for (const rawOrigin of frameOrigins) {
    try {
      const fParsed = new URL(rawOrigin);
      const fHost = fParsed.hostname.toLowerCase();
      if (fParsed.protocol === "https:" && GREENHOUSE_SUFFIXES.some((s) => fHost === s)) {
        return {
          supported: true,
          siteFamily: "greenhouse",
          domain: displayDomain,
          cleanUrl: parsed.toString(),
          isEmbeddedGreenhouse: true,
          blockedReason: null,
        };
      }
    } catch {
      continue;
    }
  }

  return {
    supported: false,
    siteFamily: null,
    domain: displayDomain,
    cleanUrl: null,
    isEmbeddedGreenhouse: false,
    blockedReason:
      "P2-M5 autofill supports Greenhouse, Lever, and Unstop application pages only. Copy answers manually from your Apply Kit checklist.",
  };
}
