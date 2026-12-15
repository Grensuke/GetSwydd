import { CheckCircle2, ExternalLink, Globe, LogOut, ScanText, ShieldAlert, Sparkles } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";

import {
  confirmExtensionCapture,
  ExtensionApiError,
  fetchExtensionStatus,
  requestExtensionPreview,
  type ExtensionConfirmResponse,
  type ExtensionPreviewResponse,
} from "@/lib/api";
import {
  extractFromDocument,
  normalizeCapturedText,
  readTabDomSelfContained,
  type LocalPageScan,
} from "@/lib/dom-extract";
import { inspectTabUrl, type TabPolicyDecision } from "@/lib/policy";
import {
  DEV_DEFAULT_API_URL,
  getRuntimeBuildEnv,
  isProductionExtensionBuild,
  resolveApiBaseUrl,
  resolveAppBaseUrl,
  type ServerBuildEnv,
} from "@/lib/server-url";
import {
  clearExtensionConnection,
  loadExtensionConnection,
  saveExtensionConnection,
  type StoredExtensionConnection,
} from "@/lib/storage";

export interface ActiveTabSnapshot {
  tabId: number | null;
  url: string | null;
  scanLocally: () => Promise<LocalPageScan>;
}

export interface PopupAppProps {
  buildEnv?: ServerBuildEnv;
  loadActiveTab?: () => Promise<ActiveTabSnapshot>;
}

async function defaultLoadActiveTab(): Promise<ActiveTabSnapshot> {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  const tab = tabs[0];
  const tabId = typeof tab?.id === "number" ? tab.id : null;
  const url = typeof tab?.url === "string" ? tab.url : null;

  return {
    tabId,
    url,
    scanLocally: async () => {
      if (tabId === null) {
        throw new Error("No active browser tab found.");
      }
      const results = await chrome.scripting.executeScript({
        target: { tabId },
        func: readTabDomSelfContained,
      });
      const payload = results[0]?.result;
      if (!payload) {
        return extractFromDocument(document, "");
      }
      return normalizeCapturedText(
        payload.rawText ?? "",
        payload.pageTitle ?? "",
        payload.captureMode ?? "page",
      );
    },
  };
}

export function PopupApp({
  buildEnv = getRuntimeBuildEnv(),
  loadActiveTab = defaultLoadActiveTab,
}: PopupAppProps) {
  const prodLocked = isProductionExtensionBuild(buildEnv);
  const resolvedProd = prodLocked ? resolveApiBaseUrl(undefined, buildEnv) : null;

  const [initializing, setInitializing] = useState(true);
  const [connection, setConnection] = useState<StoredExtensionConnection | null>(null);
  const [tabDecision, setTabDecision] = useState<TabPolicyDecision>(() => inspectTabUrl(null));
  const [activeTabSnapshot, setActiveTabSnapshot] = useState<ActiveTabSnapshot | null>(null);

  // Connect form
  const [tokenInput, setTokenInput] = useState("");
  const [serverUrlInput, setServerUrlInput] = useState(DEV_DEFAULT_API_URL);
  const [connecting, setConnecting] = useState(false);
  const [connectError, setConnectError] = useState<string | null>(null);

  // Local pre-send scan (ZERO network requests until "Send for preview")
  const [scanning, setScanning] = useState(false);
  const [localScan, setLocalScan] = useState<LocalPageScan | null>(null);
  const [scanError, setScanError] = useState<string | null>(null);

  // Server preview + editable confirm
  const [previewing, setPreviewing] = useState(false);
  const [preview, setPreview] = useState<ExtensionPreviewResponse | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);

  // Editable fields populated cleanly after preview
  const [editTitle, setEditTitle] = useState("");
  const [editCompany, setEditCompany] = useState("");
  const [editLocation, setEditLocation] = useState("");
  const [editRemote, setEditRemote] = useState(false);
  const [editType, setEditType] = useState<"internship" | "job">("internship");
  const [editDeadline, setEditDeadline] = useState("");
  const [editApplyUrl, setEditApplyUrl] = useState("");

  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [savedResult, setSavedResult] = useState<ExtensionConfirmResponse | null>(null);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const [stored, tab] = await Promise.all([
          loadExtensionConnection().catch(() => null),
          loadActiveTab().catch(() => ({
            tabId: null,
            url: null,
            scanLocally: async () => {
              throw new Error("Could not read active browser tab.");
            },
          })),
        ]);
        if (!active) return;
        setConnection(stored);
        setActiveTabSnapshot(tab);
        setTabDecision(inspectTabUrl(tab.url));
      } finally {
        if (active) setInitializing(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [loadActiveTab]);

  async function handleConnect(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const rawToken = tokenInput.trim();
    if (!rawToken.startsWith("gsw_ext_")) {
      setConnectError("Paste a valid GetSwydd extension token starting with gsw_ext_.");
      return;
    }

    const urlCheck = resolveApiBaseUrl(prodLocked ? undefined : serverUrlInput, buildEnv);
    if (!urlCheck.ok) {
      setConnectError(urlCheck.error);
      return;
    }

    setConnecting(true);
    setConnectError(null);
    try {
      const status = await fetchExtensionStatus(urlCheck.url, rawToken);
      const nextConn: StoredExtensionConnection = {
        apiBaseUrl: urlCheck.url,
        appBaseUrl: resolveAppBaseUrl(urlCheck.url, buildEnv),
        token: rawToken,
        tokenPrefix: status.token_prefix,
        userDisplayName: status.user_display_name,
      };
      await saveExtensionConnection(nextConn);
      setConnection(nextConn);
      setTokenInput("");
    } catch (err) {
      setConnectError(err instanceof Error ? err.message : "Could not connect to GetSwydd.");
    } finally {
      setConnecting(false);
    }
  }

  async function handleDisconnect() {
    await clearExtensionConnection();
    setConnection(null);
    setLocalScan(null);
    setPreview(null);
    setSavedResult(null);
    setConnectError(null);
  }

  async function handleUnauthorizedReset(msg: string) {
    await clearExtensionConnection();
    setConnection(null);
    setLocalScan(null);
    setPreview(null);
    setConnectError(msg);
  }

  async function handleLocalScan() {
    if (!tabDecision.allowed || !activeTabSnapshot) return;
    setScanning(true);
    setScanError(null);
    setPreview(null);
    setPreviewError(null);
    setSavedResult(null);

    try {
      // Strictly local DOM read inside the active tab — ZERO network calls here.
      const scanned = await activeTabSnapshot.scanLocally();
      if (scanned.charCount < 80) {
        setScanError(
          "Extracted text is under 80 characters. Select the job description text on the page and click Scan again.",
        );
        setLocalScan(scanned);
        return;
      }
      setLocalScan(scanned);
    } catch (err) {
      setScanError(
        err instanceof Error
          ? err.message
          : "Could not read text from this tab. Reload the tab and try again.",
      );
    } finally {
      setScanning(false);
    }
  }

  async function handleSendForPreview() {
    if (!connection || !localScan || localScan.charCount < 80 || !tabDecision.cleanUrl) return;
    setPreviewing(true);
    setPreviewError(null);
    try {
      const data = await requestExtensionPreview(connection.apiBaseUrl, connection.token, {
        pasted_text: localScan.text,
        apply_url: tabDecision.cleanUrl,
      });
      setPreview(data);
      setEditTitle(data.title);
      setEditCompany(data.company);
      setEditLocation(data.location ?? data.location_raw ?? "");
      setEditRemote(data.is_remote);
      setEditType(data.opportunity_type);
      setEditDeadline(data.deadline ?? "");
      setEditApplyUrl(data.apply_url ?? tabDecision.cleanUrl ?? "");
    } catch (err) {
      if (err instanceof ExtensionApiError && err.status === 401) {
        await handleUnauthorizedReset(err.message);
        return;
      }
      setPreviewError(
        err instanceof Error ? err.message : "Preview request failed. Please try again.",
      );
    } finally {
      setPreviewing(false);
    }
  }

  async function handleSaveToGetSwydd(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!connection || !preview) return;
    setSaving(true);
    setSaveError(null);
    try {
      const result = await confirmExtensionCapture(connection.apiBaseUrl, connection.token, {
        title: editTitle.trim(),
        company: editCompany.trim(),
        location: editLocation.trim() || null,
        is_remote: editRemote,
        opportunity_type: editType,
        apply_url: editApplyUrl.trim() || null,
        description_text: preview.description_text,
        deadline: editDeadline.trim() || null,
        stipend_min: preview.stipend_min,
        stipend_max: preview.stipend_max,
        salary_min: preview.salary_min,
        salary_max: preview.salary_max,
        currency: preview.currency,
        compensation_period: preview.compensation_period,
        required_skills: preview.required_skills,
        preferred_skills: preview.preferred_skills,
        min_grad_year: preview.min_grad_year,
        max_grad_year: preview.max_grad_year,
        min_experience_years: preview.min_experience_years,
      });
      setSavedResult(result);
    } catch (err) {
      if (err instanceof ExtensionApiError && err.status === 401) {
        await handleUnauthorizedReset(err.message);
        return;
      }
      setSaveError(
        err instanceof Error ? err.message : "Could not save listing right now.",
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <main className="gs-shell">
      <header className="gs-header">
        <h1 className="gs-brand" style={{ margin: 0 }}>
          Save to GetSwydd
        </h1>
        <span
          data-testid="active-domain-badge"
          className={`gs-badge ${tabDecision.allowed ? "gs-badge-success" : "gs-badge-danger"}`}
          title={tabDecision.domain ?? "No website open"}
        >
          <Globe size={12} aria-hidden="true" />
          <span>{tabDecision.domain ?? "No website"}</span>
        </span>
      </header>

      <div className="gs-privacy" data-testid="extension-privacy-notice">
        Reads only visible text on this tab when you click <strong>Scan this page</strong>, using
        your scoped token. Zero background tracking or extra site requests.
      </div>

      {initializing ? (
        <section className="gs-card">
          <p className="gs-muted">Checking connection...</p>
        </section>
      ) : !connection ? (
        <section className="gs-card" data-testid="connect-view">
          <h2 style={{ fontSize: "15px", margin: 0 }}>Connect to GetSwydd</h2>
          <p className="gs-muted">
            Create an extension token in GetSwydd <strong>Settings</strong> and paste it below. It
            is saved only in <code style={{ fontFamily: "monospace" }}>chrome.storage.local</code>.
          </p>

          <form onSubmit={handleConnect} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div>
              <label className="gs-label" htmlFor="gs-ext-token">
                Extension token
              </label>
              <input
                id="gs-ext-token"
                className="gs-input"
                type="password"
                required
                placeholder="gsw_ext_..."
                value={tokenInput}
                onChange={(e) => setTokenInput(e.target.value)}
              />
            </div>

            {!prodLocked ? (
              <div>
                <label className="gs-label" htmlFor="gs-server-url">
                  Local dev API URL (localhost only)
                </label>
                <input
                  id="gs-server-url"
                  className="gs-input"
                  type="url"
                  required
                  value={serverUrlInput}
                  onChange={(e) => setServerUrlInput(e.target.value)}
                  placeholder="http://localhost:8000"
                />
              </div>
            ) : (
              <p className="gs-muted">
                Locked API server:{" "}
                <code style={{ fontFamily: "monospace" }}>
                  {resolvedProd?.ok ? resolvedProd.url : "Unconfigured"}
                </code>
              </p>
            )}

            {connectError ? (
              <p role="alert" className="gs-alert gs-alert-danger" style={{ margin: 0 }}>
                {connectError}
              </p>
            ) : null}

            <button type="submit" disabled={connecting} className="gs-btn gs-btn-primary">
              {connecting ? "Connecting..." : "Connect extension"}
            </button>
          </form>
        </section>
      ) : !tabDecision.allowed ? (
        <section className="gs-card" data-testid="blocked-site-view">
          <div className="gs-row">
            <span style={{ display: "inline-flex", alignItems: "center", gap: 6, fontWeight: 600 }}>
              <ShieldAlert size={16} aria-hidden="true" />
              Capture unavailable on this tab
            </span>
            <button type="button" onClick={handleDisconnect} className="gs-btn gs-btn-ghost">
              <LogOut size={12} aria-hidden="true" />
              Disconnect
            </button>
          </div>
          <p className="gs-alert gs-alert-warn" style={{ margin: 0 }}>
            {tabDecision.blockedReason}
          </p>
        </section>
      ) : savedResult ? (
        <section className="gs-card" data-testid="saved-success-view">
          <div className="gs-row">
            <span
              className="gs-badge gs-badge-success"
              style={{ maxWidth: "none" }}
            >
              <CheckCircle2 size={13} aria-hidden="true" />
              {savedResult.source_label}
            </span>
            <button type="button" onClick={handleDisconnect} className="gs-btn gs-btn-ghost">
              Disconnect
            </button>
          </div>
          <h2 style={{ fontSize: "15px", margin: 0 }}>{savedResult.title}</h2>
          <p className="gs-muted">
            {savedResult.company} · {savedResult.message}
          </p>
          {!savedResult.already_existed &&
          !savedResult.matched_immediately &&
          savedResult.filter_rejection_message ? (
            <div className="gs-alert gs-alert-warn" data-testid="ext-filter-rejection-banner">
              <p style={{ margin: 0 }}>{savedResult.filter_rejection_message}</p>
              <a
                href={`${connection.appBaseUrl}/settings`}
                target="_blank"
                rel="noopener noreferrer"
                style={{ color: "inherit", fontWeight: 600, textDecoration: "underline", display: "inline-block", marginTop: 4 }}
              >
                Update preferences
              </a>
            </div>
          ) : null}
          <p className="gs-muted">
            Remaining private saves today: <strong>{savedResult.captures_remaining_today}</strong>
          </p>
          <a
            href={`${connection.appBaseUrl}/jobs/${savedResult.job_id}`}
            target="_blank"
            rel="noopener noreferrer"
            className="gs-btn gs-btn-primary"
          >
            <span>Open in GetSwydd</span>
            <ExternalLink size={14} aria-hidden="true" />
          </a>
          <button
            type="button"
            onClick={() => {
              setSavedResult(null);
              setPreview(null);
              setLocalScan(null);
            }}
            className="gs-btn"
          >
            Scan another opening
          </button>
        </section>
      ) : preview ? (
        <section className="gs-card" data-testid="edit-preview-view">
          <div className="gs-row">
            <span className="gs-badge">
              <Sparkles size={12} aria-hidden="true" />
              {preview.source_label}
            </span>
            <button
              type="button"
              onClick={() => setPreview(null)}
              className="gs-btn gs-btn-ghost"
            >
              Back to scan
            </button>
          </div>

          {preview.duplicate_match ? (
            <div className="gs-alert gs-alert-warn" data-testid="ext-duplicate-banner">
              <strong>{preview.duplicate_match.message}</strong>{" "}
              <a
                href={`${connection.appBaseUrl}/jobs/${preview.duplicate_match.job_id}`}
                target="_blank"
                rel="noopener noreferrer"
                style={{ color: "inherit", textDecoration: "underline" }}
              >
                Open existing
              </a>
            </div>
          ) : null}

          <form
            onSubmit={handleSaveToGetSwydd}
            style={{ display: "flex", flexDirection: "column", gap: 8 }}
          >
            <div>
              <label className="gs-label" htmlFor="ext-edit-title">
                Role title *
              </label>
              <input
                id="ext-edit-title"
                className="gs-input"
                required
                minLength={2}
                value={editTitle}
                onChange={(e) => setEditTitle(e.target.value)}
              />
            </div>

            <div>
              <label className="gs-label" htmlFor="ext-edit-company">
                Company *
              </label>
              <input
                id="ext-edit-company"
                className="gs-input"
                required
                minLength={2}
                value={editCompany}
                onChange={(e) => setEditCompany(e.target.value)}
              />
            </div>

            <div className="gs-grid-2">
              <div>
                <label className="gs-label" htmlFor="ext-edit-location">
                  City / location
                </label>
                <input
                  id="ext-edit-location"
                  className="gs-input"
                  value={editLocation}
                  onChange={(e) => setEditLocation(e.target.value)}
                />
              </div>
              <div>
                <label className="gs-label" htmlFor="ext-edit-type">
                  Type
                </label>
                <select
                  id="ext-edit-type"
                  className="gs-select"
                  value={editType}
                  onChange={(e) =>
                    setEditType(e.target.value === "job" ? "job" : "internship")
                  }
                >
                  <option value="internship">Internship</option>
                  <option value="job">Entry job</option>
                </select>
              </div>
            </div>

            <div className="gs-grid-2">
              <div>
                <label className="gs-label" htmlFor="ext-edit-deadline">
                  Deadline
                </label>
                <input
                  id="ext-edit-deadline"
                  className="gs-input"
                  type="date"
                  value={editDeadline}
                  onChange={(e) => setEditDeadline(e.target.value)}
                />
              </div>
              <label
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 6,
                  fontSize: "13px",
                  paddingTop: 18,
                  cursor: "pointer",
                }}
              >
                <input
                  type="checkbox"
                  checked={editRemote}
                  onChange={(e) => setEditRemote(e.target.checked)}
                />
                Remote OK
              </label>
            </div>

            <div>
              <label className="gs-label" htmlFor="ext-edit-url">
                Apply link (from active tab)
              </label>
              <input
                id="ext-edit-url"
                className="gs-input"
                type="url"
                value={editApplyUrl}
                onChange={(e) => setEditApplyUrl(e.target.value)}
              />
            </div>

            {preview.required_skills.length > 0 ? (
              <p className="gs-muted">
                Skills detected: <strong>{preview.required_skills.slice(0, 6).join(", ")}</strong>
              </p>
            ) : null}

            {saveError ? (
              <p role="alert" className="gs-alert gs-alert-danger" style={{ margin: 0 }}>
                {saveError}
              </p>
            ) : null}

            <button type="submit" disabled={saving} className="gs-btn gs-btn-primary">
              {saving ? "Saving..." : "Save to GetSwydd"}
            </button>
          </form>
        </section>
      ) : (
        <section className="gs-card" data-testid="scan-step-view">
          <div className="gs-row">
            <span className="gs-muted">
              Signed in as <strong>{connection.userDisplayName}</strong> ({connection.tokenPrefix}…)
            </span>
            <button type="button" onClick={handleDisconnect} className="gs-btn gs-btn-ghost">
              <LogOut size={12} aria-hidden="true" />
              Disconnect
            </button>
          </div>

          <button
            type="button"
            disabled={scanning}
            onClick={() => void handleLocalScan()}
            className="gs-btn gs-btn-primary"
          >
            <ScanText size={15} aria-hidden="true" />
            {scanning ? "Scanning tab..." : localScan ? "Re-scan this page" : "Scan this page"}
          </button>

          {scanError ? (
            <p role="alert" className="gs-alert gs-alert-danger" style={{ margin: 0 }}>
              {scanError}
            </p>
          ) : null}

          {localScan && localScan.charCount >= 80 ? (
            <div
              data-testid="local-scan-summary"
              style={{ display: "flex", flexDirection: "column", gap: 8 }}
            >
              <div className="gs-row">
                <span className="gs-badge">{localScan.captureMode === "selection" ? "Selected text" : "Main page text"}</span>
                <span className="gs-muted" data-testid="scan-char-count">
                  <strong>{localScan.charCount}</strong> characters
                  {localScan.truncated ? " (capped at 15,000)" : ""}
                </span>
              </div>
              <p className="gs-muted">
                Domain: <strong>{tabDecision.domain}</strong>
              </p>
              <p className="gs-excerpt" data-testid="scan-excerpt">
                {localScan.excerpt}
              </p>

              {previewError ? (
                <p role="alert" className="gs-alert gs-alert-danger" style={{ margin: 0 }}>
                  {previewError}
                </p>
              ) : null}

              <button
                type="button"
                disabled={previewing}
                onClick={() => void handleSendForPreview()}
                className="gs-btn gs-btn-primary"
              >
                {previewing ? "Sending to GetSwydd..." : "Send for preview"}
              </button>
            </div>
          ) : (
            <p className="gs-muted">
              Nothing leaves Chrome until you review the scanned excerpt and click{" "}
              <strong>Send for preview</strong>.
            </p>
          )}
        </section>
      )}
    </main>
  );
}
