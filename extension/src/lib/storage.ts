export interface StoredExtensionConnection {
  apiBaseUrl: string;
  appBaseUrl: string;
  token: string;
  tokenPrefix: string;
  userDisplayName: string;
  scopes: string[];
}

const CONNECTION_KEY = "getswydd_extension_connection";

const ALLOWED_CONNECTION_KEYS = new Set([
  "apiBaseUrl",
  "appBaseUrl",
  "token",
  "tokenPrefix",
  "userDisplayName",
  "scopes",
]);

function sanitizeConnectionForStorage(conn: StoredExtensionConnection): StoredExtensionConnection {
  // Defense-in-depth: never allow decrypted PII fields (phone, mailing_address, custom_answers) in chrome.storage.local.
  const scopes = Array.isArray(conn.scopes)
    ? conn.scopes.filter((s): s is string => typeof s === "string" && s.length > 0)
    : ["capture:write"];
  const cleaned: StoredExtensionConnection = {
    apiBaseUrl: conn.apiBaseUrl,
    appBaseUrl: conn.appBaseUrl,
    token: conn.token,
    tokenPrefix: conn.tokenPrefix,
    userDisplayName: conn.userDisplayName,
    scopes: scopes.length > 0 ? scopes : ["capture:write"],
  };
  for (const key of Object.keys(cleaned)) {
    if (!ALLOWED_CONNECTION_KEYS.has(key)) {
      throw new Error(`Disallowed key in extension storage: ${key}`);
    }
  }
  return cleaned;
}

export async function loadExtensionConnection(): Promise<StoredExtensionConnection | null> {
  const result = await chrome.storage.local.get(CONNECTION_KEY);
  const raw = result[CONNECTION_KEY];
  if (!raw || typeof raw !== "object") return null;
  const candidate = raw as Partial<StoredExtensionConnection>;
  if (!candidate.token || !candidate.apiBaseUrl || !candidate.appBaseUrl) {
    return null;
  }
  const scopes = Array.isArray(candidate.scopes)
    ? candidate.scopes.filter((s): s is string => typeof s === "string" && s.length > 0)
    : ["capture:write"];
  return {
    apiBaseUrl: candidate.apiBaseUrl,
    appBaseUrl: candidate.appBaseUrl,
    token: candidate.token,
    tokenPrefix: candidate.tokenPrefix ?? candidate.token.slice(0, 16),
    userDisplayName: candidate.userDisplayName ?? "Connected student",
    scopes: scopes.length > 0 ? scopes : ["capture:write"],
  };
}

export async function saveExtensionConnection(conn: StoredExtensionConnection): Promise<void> {
  const sanitized = sanitizeConnectionForStorage(conn);
  await chrome.storage.local.set({ [CONNECTION_KEY]: sanitized });
}

export async function clearExtensionConnection(): Promise<void> {
  await chrome.storage.local.remove(CONNECTION_KEY);
}
