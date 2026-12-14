export interface StoredExtensionConnection {
  apiBaseUrl: string;
  appBaseUrl: string;
  token: string;
  tokenPrefix: string;
  userDisplayName: string;
}

const CONNECTION_KEY = "getswydd_extension_connection";

export async function loadExtensionConnection(): Promise<StoredExtensionConnection | null> {
  const result = await chrome.storage.local.get(CONNECTION_KEY);
  const raw = result[CONNECTION_KEY];
  if (!raw || typeof raw !== "object") return null;
  const candidate = raw as Partial<StoredExtensionConnection>;
  if (!candidate.token || !candidate.apiBaseUrl || !candidate.appBaseUrl) {
    return null;
  }
  return {
    apiBaseUrl: candidate.apiBaseUrl,
    appBaseUrl: candidate.appBaseUrl,
    token: candidate.token,
    tokenPrefix: candidate.tokenPrefix ?? candidate.token.slice(0, 16),
    userDisplayName: candidate.userDisplayName ?? "Connected student",
  };
}

export async function saveExtensionConnection(conn: StoredExtensionConnection): Promise<void> {
  await chrome.storage.local.set({ [CONNECTION_KEY]: conn });
}

export async function clearExtensionConnection(): Promise<void> {
  await chrome.storage.local.remove(CONNECTION_KEY);
}
