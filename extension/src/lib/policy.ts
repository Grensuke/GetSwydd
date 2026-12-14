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
