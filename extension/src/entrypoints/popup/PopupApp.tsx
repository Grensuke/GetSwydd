import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  ExternalLink,
  Globe,
  Lock,
  LogOut,
  ScanText,
  ShieldAlert,
  Sparkles,
  Wand2,
} from "lucide-react";
import { useEffect, useMemo, useState, type FormEvent } from "react";

import {
  confirmApplyKitSubmitted,
  confirmExtensionCapture,
  exchangeExtensionPairingCode,
  ExtensionApiError,
  fetchApplyKitPayload,
  fetchExtensionStatus,
  requestExtensionPreview,
  requestSemanticFieldMatch,
  resolveApplyKitTab,
  type ExtensionApplyResolveResponse,
  type ExtensionConfirmResponse,
  type ExtensionConfirmSubmittedResponse,
  type ExtensionPreviewResponse,
} from "@/lib/api";
import {
  extractFromDocument,
  normalizeCapturedText,
  readTabDomSelfContained,
  type LocalPageScan,
} from "@/lib/dom-extract";
import {
  matchFieldsDeterministically,
  mergeSemanticSuggestions,
  type ApplyKitPayloadData,
  type MappedFormField,
} from "@/lib/field-matcher";
import {
  detectFormFieldsSelfContained,
  writeFormFieldsSelfContained,
  type ApprovedFieldWrite,
  type DetectedFormField,
  type DomWriteSummary,
} from "@/lib/form-dom";
import {
  inspectAutofillTarget,
  inspectTabUrl,
  type AutofillTargetDecision,
  type TabPolicyDecision,
} from "@/lib/policy";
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

export interface ScannedFormFrame {
  frameId: number;
  frameOrigin: string;
  fields: DetectedFormField[];
}

export interface FormScanSnapshot {
  frames: ScannedFormFrame[];
  frameOrigins: string[];
  inaccessibleFrameOrigins: string[];
}

export interface ActiveTabSnapshot {
  tabId: number | null;
  url: string | null;
  scanLocally: () => Promise<LocalPageScan>;
  scanFormFrames?: () => Promise<FormScanSnapshot>;
  writeFormFields?: (
    writesByFrame: Array<{ frameId: number; writes: ApprovedFieldWrite[] }>,
  ) => Promise<DomWriteSummary[]>;
}

export interface PopupAppProps {
  buildEnv?: ServerBuildEnv;
  loadActiveTab?: () => Promise<ActiveTabSnapshot>;
}

type PopupMode = "capture" | "autofill";

async function collectTabFormFrames(tabId: number): Promise<FormScanSnapshot> {
  let results;
  try {
    results = await chrome.scripting.executeScript({
      target: { tabId, allFrames: true },
      func: detectFormFieldsSelfContained,
    });
  } catch {
    // Fallback to top frame alone if Chrome rejects allFrames injection across sandboxed iframes.
    results = await chrome.scripting.executeScript({
      target: { tabId },
      func: detectFormFieldsSelfContained,
    });
  }

  const frames: ScannedFormFrame[] = [];
  const originSet = new Set<string>();
  const inaccessibleSet = new Set<string>();

  for (const entry of results) {
    const frameId = typeof entry.frameId === "number" ? entry.frameId : 0;
    const payload = entry.result;
    if (!payload) {
      continue;
    }
    if (payload.frameOrigin) {
      originSet.add(payload.frameOrigin);
    }
    frames.push({
      frameId,
      frameOrigin: payload.frameOrigin,
      fields: payload.fields ?? [],
    });
  }

  // Also check top-frame iframe src attributes for cross-origin frames Chrome skipped.
  try {
    const iframeScan = await chrome.scripting.executeScript({
      target: { tabId },
      func: () =>
        Array.from(document.querySelectorAll("iframe[src]"))
          .map((el) => el.getAttribute("src") || "")
          .filter(Boolean),
    });
    const srcs = iframeScan[0]?.result ?? [];
    for (const raw of srcs) {
      try {
        const origin = new URL(raw).origin;
        if (origin && !originSet.has(origin)) {
          originSet.add(origin);
          inaccessibleSet.add(origin);
        }
      } catch {
        continue;
      }
    }
  } catch {
    // Non-fatal: frame discovery stays best-effort inside activeTab permissions.
  }

  return {
    frames,
    frameOrigins: Array.from(originSet),
    inaccessibleFrameOrigins: Array.from(inaccessibleSet),
  };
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
    scanFormFrames: async () => {
      if (tabId === null) {
        throw new Error("No active browser tab found.");
      }
      return collectTabFormFrames(tabId);
    },
    writeFormFields: async (writesByFrame) => {
      if (tabId === null) {
        throw new Error("No active browser tab found.");
      }
      const summaries: DomWriteSummary[] = [];
      for (const batch of writesByFrame) {
        if (batch.writes.length === 0) continue;
        const execResults = await chrome.scripting.executeScript({
          target: { tabId, frameIds: [batch.frameId] },
          func: writeFormFieldsSelfContained,
          args: [batch.writes],
        });
        if (execResults[0]?.result) {
          summaries.push(execResults[0].result);
        }
      }
      return summaries;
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
  const [autofillDecision, setAutofillDecision] = useState<AutofillTargetDecision>(() =>
    inspectAutofillTarget(null, [], !prodLocked),
  );
  const [activeTabSnapshot, setActiveTabSnapshot] = useState<ActiveTabSnapshot | null>(null);
  const [mode, setMode] = useState<PopupMode>("capture");

  // Connect form (8-char one-time pairing default + collapsed manual token fallback)
  const [connectMode, setConnectMode] = useState<"pair" | "token">("pair");
  const [pairingCodeInput, setPairingCodeInput] = useState("");
  const [tokenInput, setTokenInput] = useState("");
  const [serverUrlInput, setServerUrlInput] = useState(DEV_DEFAULT_API_URL);
  const [connecting, setConnecting] = useState(false);
  const [connectError, setConnectError] = useState<string | null>(null);

  // Step 5a Capture state (local pre-send scan -> preview -> confirm)
  const [scanning, setScanning] = useState(false);
  const [localScan, setLocalScan] = useState<LocalPageScan | null>(null);
  const [scanError, setScanError] = useState<string | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [preview, setPreview] = useState<ExtensionPreviewResponse | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);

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

  // Step 5b/5c Autofill state — kept STRICTLY in volatile component memory, never chrome.storage.
  const [formScanning, setFormScanning] = useState(false);
  const [formScan, setFormScan] = useState<FormScanSnapshot | null>(null);
  const [formScanError, setFormScanError] = useState<string | null>(null);
  const [resolveInfo, setResolveInfo] = useState<ExtensionApplyResolveResponse | null>(null);
  const [includeSensitiveContact, setIncludeSensitiveContact] = useState(false);
  const [preparingPayload, setPreparingPayload] = useState(false);
  const [applyPayload, setApplyPayload] = useState<ApplyKitPayloadData | null>(null);
  const [mappedFields, setMappedFields] = useState<MappedFormField[]>([]);
  const [matchingAi, setMatchingAi] = useState(false);
  const [aiDegradedNotice, setAiDegradedNotice] = useState<string | null>(null);
  const [autofillError, setAutofillError] = useState<string | null>(null);
  const [filling, setFilling] = useState(false);
  const [fillResult, setFillResult] = useState<string | null>(null);
  const [confirmedHumanReview, setConfirmedHumanReview] = useState(false);
  const [confirmingSubmitted, setConfirmingSubmitted] = useState(false);
  const [submittedConfirmation, setSubmittedConfirmation] =
    useState<ExtensionConfirmSubmittedResponse | null>(null);

  const scopes = useMemo(() => connection?.scopes ?? ["capture:write"], [connection]);
  const hasApplyRead = scopes.includes("apply:read");
  const hasApplyConfirm = scopes.includes("apply:confirm");

  function resetVolatileAutofillState() {
    setFormScan(null);
    setFormScanError(null);
    setResolveInfo(null);
    setApplyPayload(null);
    setMappedFields([]);
    setAiDegradedNotice(null);
    setAutofillError(null);
    setFillResult(null);
    setConfirmedHumanReview(false);
    setSubmittedConfirmation(null);
  }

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
        setAutofillDecision(inspectAutofillTarget(tab.url, [], !prodLocked));
      } finally {
        if (active) setInitializing(false);
      }
    })();
    return () => {
      active = false;
      setApplyPayload(null);
      setMappedFields([]);
    };
  }, [loadActiveTab, prodLocked]);

  async function handleConnect(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const urlCheck = resolveApiBaseUrl(prodLocked ? undefined : serverUrlInput, buildEnv);
    if (!urlCheck.ok) {
      setConnectError(urlCheck.error);
      return;
    }

    setConnecting(true);
    setConnectError(null);
    try {
      let activeRawToken = tokenInput.trim();
      if (connectMode === "pair") {
        const cleanedCode = pairingCodeInput.replace(/[^A-Za-z0-9]/g, "").toUpperCase();
        if (cleanedCode.length !== 8) {
          setConnectError("Enter the 8-character pairing code shown in GetSwydd Settings.");
          return;
        }
        const exchanged = await exchangeExtensionPairingCode(urlCheck.url, cleanedCode);
        activeRawToken = exchanged.raw_token;
      } else if (!activeRawToken.startsWith("gsw_ext_")) {
        setConnectError("Paste a valid GetSwydd extension token starting with gsw_ext_.");
        return;
      }

      const status = await fetchExtensionStatus(urlCheck.url, activeRawToken);
      const nextConn: StoredExtensionConnection = {
        apiBaseUrl: urlCheck.url,
        appBaseUrl: resolveAppBaseUrl(urlCheck.url, buildEnv),
        token: activeRawToken,
        tokenPrefix: status.token_prefix,
        userDisplayName: status.user_display_name,
        scopes: status.scopes ?? ["capture:write"],
      };
      await saveExtensionConnection(nextConn);
      setConnection(nextConn);
      setPairingCodeInput("");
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
    resetVolatileAutofillState();
  }

  async function handleUnauthorizedReset(msg: string) {
    await clearExtensionConnection();
    setConnection(null);
    setLocalScan(null);
    setPreview(null);
    resetVolatileAutofillState();
    setConnectError(msg);
  }

  // ---------- Step 5a handlers ----------
  async function handleLocalScan() {
    if (!tabDecision.allowed || !activeTabSnapshot) return;
    setScanning(true);
    setScanError(null);
    setPreview(null);
    setPreviewError(null);
    setSavedResult(null);

    try {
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

  // ---------- Step 5b/5c handlers ----------
  async function handleScanFormFields() {
    if (!connection || !activeTabSnapshot?.scanFormFrames || !tabDecision.allowed) return;
    if (!hasApplyRead) {
      setFormScanError("This token lacks apply:read scope. Generate an Apply Kit token in Settings.");
      return;
    }
    setFormScanning(true);
    setFormScanError(null);
    setAutofillError(null);
    setFillResult(null);
    setSubmittedConfirmation(null);

    try {
      const scan = await activeTabSnapshot.scanFormFrames();
      const updatedDecision = inspectAutofillTarget(
        activeTabSnapshot.url,
        scan.frameOrigins,
        !prodLocked,
      );
      setAutofillDecision(updatedDecision);
      setFormScan(scan);
      if (!updatedDecision.supported || !updatedDecision.cleanUrl) {
        setResolveInfo(null);
        setApplyPayload(null);
        setMappedFields([]);
        return;
      }
      const resolved = await resolveApplyKitTab(
        connection.apiBaseUrl,
        connection.token,
        updatedDecision.cleanUrl,
        scan.frameOrigins,
      );
      setResolveInfo(resolved);
    } catch (err) {
      if (err instanceof ExtensionApiError && err.status === 401) {
        await handleUnauthorizedReset(err.message);
        return;
      }
      setFormScanError(
        err instanceof Error ? err.message : "Could not inspect form fields on this tab.",
      );
    } finally {
      setFormScanning(false);
    }
  }

  async function handlePrepareAutofill() {
    if (!connection || !formScan || !autofillDecision.cleanUrl || !autofillDecision.supported) {
      return;
    }
    setPreparingPayload(true);
    setAutofillError(null);
    setFillResult(null);
    setAiDegradedNotice(null);

    try {
      const payload = await fetchApplyKitPayload(connection.apiBaseUrl, connection.token, {
        target_url: autofillDecision.cleanUrl,
        frame_origins: formScan.frameOrigins,
        include_sensitive_contact: includeSensitiveContact,
      });
      const allFields = formScan.frames.flatMap((frame) => frame.fields);
      const matched = matchFieldsDeterministically(allFields, payload.site_family, payload);
      setApplyPayload(payload);
      setMappedFields(matched);
    } catch (err) {
      if (err instanceof ExtensionApiError && err.status === 401) {
        await handleUnauthorizedReset(err.message);
        return;
      }
      setAutofillError(
        err instanceof Error ? err.message : "Could not load Apply Kit answers.",
      );
    } finally {
      setPreparingPayload(false);
    }
  }

  async function handleSuggestUnmatchedWithAi() {
    if (!connection || !formScan || !autofillDecision.cleanUrl || !applyPayload) return;
    const unmatched = mappedFields.filter((m) => m.status === "unmatched");
    if (unmatched.length === 0) return;

    setMatchingAi(true);
    setAutofillError(null);
    setAiDegradedNotice(null);

    try {
      const resp = await requestSemanticFieldMatch(connection.apiBaseUrl, connection.token, {
        target_url: autofillDecision.cleanUrl,
        frame_origins: formScan.frameOrigins,
        fields: unmatched.slice(0, 25).map((m) => ({
          field_id: m.field.fieldId,
          label: m.field.label,
          surrounding_question_text: m.field.surroundingQuestionText,
          placeholder: m.field.placeholder,
          input_type: m.field.inputType,
          tag_name: m.field.tagName,
          options: m.field.options.slice(0, 25),
          required: m.field.required,
        })),
      });
      if (resp.degraded_reason) {
        setAiDegradedNotice(resp.degraded_reason);
      }
      const merged = mergeSemanticSuggestions(mappedFields, resp.suggestions, applyPayload);
      setMappedFields(merged);
    } catch (err) {
      if (err instanceof ExtensionApiError && err.status === 401) {
        await handleUnauthorizedReset(err.message);
        return;
      }
      setAutofillError(
        err instanceof Error ? err.message : "AI field suggestion request failed.",
      );
    } finally {
      setMatchingAi(false);
    }
  }

  function handleToggleApproval(fieldId: string) {
    setMappedFields((prev) =>
      prev.map((item) => {
        if (item.field.fieldId !== fieldId) return item;
        if (item.status !== "matched" || item.value === null) return item;
        return { ...item, approved: !item.approved };
      }),
    );
  }

  async function handleFillApprovedFields() {
    if (!formScan || !activeTabSnapshot?.writeFormFields) return;
    const approvedItems = mappedFields.filter(
      (m) => m.status === "matched" && m.value !== null && m.approved,
    );
    if (approvedItems.length === 0) {
      setAutofillError("Approve at least one matched field before filling.");
      return;
    }

    setFilling(true);
    setAutofillError(null);
    try {
      const frameByOrigin = new Map<string, number>();
      for (const frame of formScan.frames) {
        frameByOrigin.set(frame.frameOrigin, frame.frameId);
      }
      const batches = new Map<number, ApprovedFieldWrite[]>();
      for (const item of approvedItems) {
        const frameId = frameByOrigin.get(item.field.frameOrigin) ?? 0;
        const list = batches.get(frameId) ?? [];
        list.push({ fieldId: item.field.fieldId, value: item.value as string });
        batches.set(frameId, list);
      }

      const summaries = await activeTabSnapshot.writeFormFields(
        Array.from(batches.entries()).map(([frameId, writes]) => ({ frameId, writes })),
      );
      const totalFilled = summaries.reduce((acc, s) => acc + s.filledIds.length, 0);
      setFillResult(
        `Filled ${totalFilled} approved field(s). Review the form on this page and click Submit yourself when ready.`,
      );
    } catch (err) {
      setAutofillError(
        err instanceof Error ? err.message : "Could not write approved values into the form.",
      );
    } finally {
      setFilling(false);
    }
  }

  async function handleConfirmSubmitted() {
    if (
      !connection ||
      !resolveInfo?.job_matched ||
      !resolveInfo.job_id ||
      !autofillDecision.cleanUrl
    ) {
      return;
    }
    if (!hasApplyConfirm) {
      setAutofillError("This token lacks apply:confirm scope. Create an Apply Kit token in Settings.");
      return;
    }
    if (!confirmedHumanReview) {
      setAutofillError("Tick the human review confirmation checkbox before recording submission.");
      return;
    }

    setConfirmingSubmitted(true);
    setAutofillError(null);
    try {
      const approved = mappedFields.filter(
        (m) => m.status === "matched" && m.approved && m.suggestedKey,
      );
      const checkedKeys = Array.from(
        new Set(approved.map((m) => m.suggestedKey as string)),
      );
      const aiApprovedKeys = Array.from(
        new Set(
          approved
            .filter((m) => m.matchSource === "ai_semantic" || m.matchSource === "local_bge")
            .map((m) => m.suggestedKey as string),
        ),
      );
      const res = await confirmApplyKitSubmitted(connection.apiBaseUrl, connection.token, {
        job_id: resolveInfo.job_id,
        target_url: autofillDecision.cleanUrl,
        frame_origins: formScan?.frameOrigins ?? [],
        confirmed_review: true,
        explicit_consent_version: resolveInfo.required_consent_version,
        checked_keys: checkedKeys,
        ai_approved_keys: aiApprovedKeys,
      });
      setSubmittedConfirmation(res);
    } catch (err) {
      if (err instanceof ExtensionApiError && err.status === 401) {
        await handleUnauthorizedReset(err.message);
        return;
      }
      setAutofillError(
        err instanceof Error ? err.message : "Could not record application submission.",
      );
    } finally {
      setConfirmingSubmitted(false);
    }
  }

  const approvedCount = mappedFields.filter(
    (m) => m.status === "matched" && m.value !== null && m.approved,
  ).length;
  const unmatchedCount = mappedFields.filter((m) => m.status === "unmatched").length;
  const allDetectedFieldsCount = formScan
    ? formScan.frames.reduce((acc, f) => acc + f.fields.length, 0)
    : 0;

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
        Reads this tab ONLY when you click Scan or Fill. Never auto-submits forms or calls job-board APIs.
      </div>

      {initializing ? (
        <section className="gs-card">
          <p className="gs-muted">Checking connection...</p>
        </section>
      ) : !connection ? (
        <section className="gs-card" data-testid="connect-view">
          <h2 style={{ fontSize: "15px", margin: 0 }}>Connect to GetSwydd</h2>
          <p className="gs-muted">
            Mint an 8-character one-time pairing code in GetSwydd <strong>Settings</strong>{" "}
            (valid 5 minutes) to connect cleanly. Only connection metadata is saved in{" "}
            <code style={{ fontFamily: "monospace" }}>chrome.storage.local</code>; decrypted answers
            stay in volatile memory.
          </p>

          <form onSubmit={handleConnect} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {connectMode === "pair" ? (
              <div>
                <label className="gs-label" htmlFor="gs-pairing-code">
                  8-character pairing code
                </label>
                <input
                  id="gs-pairing-code"
                  data-testid="pairing-code-input"
                  className="gs-input"
                  type="text"
                  required
                  placeholder="ABCD-EF23"
                  maxLength={12}
                  value={pairingCodeInput}
                  onChange={(e) => setPairingCodeInput(e.target.value.toUpperCase())}
                />
              </div>
            ) : (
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
            )}

            <div>
              <button
                type="button"
                data-testid="toggle-connect-mode"
                onClick={() => {
                  setConnectMode((prev) => (prev === "pair" ? "token" : "pair"));
                  setConnectError(null);
                }}
                className="gs-btn gs-btn-ghost"
                style={{ padding: "4px 6px", fontSize: "11px" }}
              >
                {connectMode === "pair"
                  ? "Or paste extension token manually"
                  : "Use 8-character pairing code instead"}
              </button>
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
              Unavailable on this tab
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
      ) : (
        <>
          <div className="gs-tabs" role="tablist" aria-label="Extension modes">
            <button
              type="button"
              role="tab"
              aria-selected={mode === "capture"}
              data-testid="mode-tab-capture"
              onClick={() => setMode("capture")}
              className={`gs-tab ${mode === "capture" ? "gs-tab-active" : ""}`}
            >
              Save opening
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "autofill"}
              data-testid="mode-tab-autofill"
              onClick={() => setMode("autofill")}
              className={`gs-tab ${mode === "autofill" ? "gs-tab-active" : ""}`}
            >
              Autofill Apply Kit
            </button>
          </div>

          {mode === "autofill" ? (
            <section className="gs-card" data-testid="autofill-view">
              <div className="gs-row">
                <span className="gs-muted">
                  <strong>{connection.userDisplayName}</strong> ({connection.tokenPrefix}…)
                </span>
                <button type="button" onClick={handleDisconnect} className="gs-btn gs-btn-ghost">
                  <LogOut size={12} aria-hidden="true" />
                  Disconnect
                </button>
              </div>

              <div className="gs-row" data-testid="token-scopes-row">
                {scopes.map((s) => (
                  <span key={s} className="gs-badge">
                    <Lock size={10} aria-hidden="true" />
                    {s}
                  </span>
                ))}
              </div>

              {!hasApplyRead ? (
                <div className="gs-alert gs-alert-warn" data-testid="missing-apply-scope-banner">
                  <strong>Capture-only token:</strong> Enable <code>apply:read</code> &{" "}
                  <code>apply:confirm</code> when generating a token in{" "}
                  <a
                    href={`${connection.appBaseUrl}/settings`}
                    target="_blank"
                    rel="noopener noreferrer"
                    style={{ color: "inherit", textDecoration: "underline" }}
                  >
                    GetSwydd Settings
                  </a>{" "}
                  to use Apply Kit autofill.
                </div>
              ) : (
                <>
                  {!autofillDecision.supported && formScan ? (
                    <div className="gs-alert gs-alert-warn" data-testid="autofill-unsupported-banner">
                      {autofillDecision.blockedReason}
                    </div>
                  ) : !autofillDecision.supported ? (
                    <div className="gs-alert gs-alert-warn" data-testid="autofill-host-hint">
                      P2-M5 supports Greenhouse, Lever, and Unstop application forms (including embedded
                      Greenhouse frames). Click Scan below to check for an embedded form or copy answers
                      manually from GetSwydd.
                    </div>
                  ) : (
                    <div className="gs-alert gs-alert-success" data-testid="autofill-supported-banner">
                      Supported target: <strong>{autofillDecision.siteFamily}</strong>
                      {autofillDecision.isEmbeddedGreenhouse ? " (embedded Greenhouse frame)" : ""}
                    </div>
                  )}

                  <button
                    type="button"
                    disabled={formScanning}
                    onClick={() => void handleScanFormFields()}
                    className="gs-btn gs-btn-primary"
                    data-testid="scan-form-fields-btn"
                  >
                    <Wand2 size={15} aria-hidden="true" />
                    {formScanning
                      ? "Scanning form fields..."
                      : formScan
                        ? "Re-scan form fields"
                        : "Scan form fields"}
                  </button>

                  {formScanError ? (
                    <p role="alert" className="gs-alert gs-alert-danger" style={{ margin: 0 }}>
                      {formScanError}
                    </p>
                  ) : null}

                  {formScan && formScan.inaccessibleFrameOrigins.length > 0 ? (
                    <div className="gs-alert gs-alert-warn" data-testid="cross-origin-warning">
                      Cross-origin frame(s) ({formScan.inaccessibleFrameOrigins.join(", ")}) could not
                      be inspected directly under minimal permissions and remain <strong>Manual only</strong>.
                      {allDetectedFieldsCount === 0
                        ? " Open any embedded Greenhouse form in its own tab to autofill, or copy answers from GetSwydd."
                        : ""}
                    </div>
                  ) : null}

                  {formScan && autofillDecision.supported ? (
                    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                      <p className="gs-muted" data-testid="scanned-fields-count">
                        Detected <strong>{allDetectedFieldsCount}</strong> visible interactive field(s).
                      </p>

                      {resolveInfo ? (
                        <div className="gs-privacy" data-testid="apply-resolve-summary">
                          {resolveInfo.job_matched ? (
                            <>
                              Matched opening: <strong>{resolveInfo.job_title}</strong> at{" "}
                              <strong>{resolveInfo.company}</strong>
                            </>
                          ) : (
                            <span>
                              This opening is not yet saved in your GetSwydd tracker. You can still preview
                              fills, and save it via <strong>Save opening</strong> before confirming.
                            </span>
                          )}
                        </div>
                      ) : null}

                      <label
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: 6,
                          fontSize: "12px",
                          cursor: "pointer",
                        }}
                      >
                        <input
                          type="checkbox"
                          checked={includeSensitiveContact}
                          onChange={(e) => setIncludeSensitiveContact(e.target.checked)}
                        />
                        Include decrypted phone &amp; mailing address (volatile RAM only)
                      </label>

                      <button
                        type="button"
                        disabled={preparingPayload || allDetectedFieldsCount === 0}
                        onClick={() => void handlePrepareAutofill()}
                        className="gs-btn"
                        data-testid="prepare-autofill-btn"
                      >
                        {preparingPayload
                          ? "Matching locally..."
                          : applyPayload
                            ? "Refresh deterministic matches"
                            : "Prepare autofill (local first)"}
                      </button>
                    </div>
                  ) : null}

                  {autofillError ? (
                    <p role="alert" className="gs-alert gs-alert-danger" style={{ margin: 0 }}>
                      {autofillError}
                    </p>
                  ) : null}

                  {aiDegradedNotice ? (
                    <p className="gs-alert gs-alert-warn" style={{ margin: 0 }} data-testid="ai-degraded-banner">
                      {aiDegradedNotice}
                    </p>
                  ) : null}

                  {mappedFields.length > 0 ? (
                    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                      {unmatchedCount > 0 ? (
                        <button
                          type="button"
                          disabled={matchingAi}
                          onClick={() => void handleSuggestUnmatchedWithAi()}
                          className="gs-btn"
                          data-testid="ai-suggest-btn"
                        >
                          <Bot size={14} aria-hidden="true" />
                          {matchingAi
                            ? "Requesting semantic suggestions..."
                            : `Suggest ${unmatchedCount} unmatched field(s) with AI`}
                        </button>
                      ) : null}

                      <div className="gs-field-list" data-testid="mapped-fields-list">
                        {mappedFields.map((item) => {
                          const isAi =
                            item.matchSource === "ai_semantic" || item.matchSource === "local_bge";
                          const labelText =
                            item.field.label || item.field.placeholder || item.field.fieldId;
                          return (
                            <div
                              key={item.field.fieldId}
                              className="gs-field-item"
                              data-testid={`field-row-${item.field.fieldId}`}
                            >
                              <div className="gs-row">
                                <strong style={{ wordBreak: "break-word" }}>{labelText}</strong>
                                {item.status === "manual_only" ? (
                                  <span className="gs-badge gs-badge-warn">Manual only</span>
                                ) : item.status === "unmatched" ? (
                                  <span className="gs-badge">Unmatched</span>
                                ) : isAi ? (
                                  <span className="gs-badge gs-badge-warn">
                                    AI suggestion — review required ({Math.round(item.confidence * 100)}%)
                                  </span>
                                ) : item.requiresReview ? (
                                  <span className="gs-badge gs-badge-warn">Review required</span>
                                ) : (
                                  <span className="gs-badge gs-badge-success">Matched</span>
                                )}
                              </div>

                              <span className="gs-muted">{item.explanation}</span>

                              {item.status === "matched" && item.value !== null ? (
                                <label
                                  style={{
                                    display: "flex",
                                    alignItems: "center",
                                    gap: 6,
                                    cursor: "pointer",
                                    fontWeight: 600,
                                  }}
                                >
                                  <input
                                    type="checkbox"
                                    checked={item.approved}
                                    onChange={() => handleToggleApproval(item.field.fieldId)}
                                    data-testid={`approve-checkbox-${item.field.fieldId}`}
                                  />
                                  <span>
                                    Approve fill ({item.suggestedKey}):{" "}
                                    <code style={{ fontFamily: "monospace" }}>
                                      {item.isSensitive
                                        ? `••••${item.value.slice(-4)}`
                                        : item.value.slice(0, 48)}
                                    </code>
                                  </span>
                                </label>
                              ) : null}
                            </div>
                          );
                        })}
                      </div>

                      <button
                        type="button"
                        disabled={filling || approvedCount === 0}
                        onClick={() => void handleFillApprovedFields()}
                        className="gs-btn gs-btn-primary"
                        data-testid="fill-approved-btn"
                      >
                        {filling ? "Filling approved fields..." : `Fill ${approvedCount} approved field(s)`}
                      </button>

                      {fillResult ? (
                        <div className="gs-alert gs-alert-success" data-testid="fill-result-banner">
                          {fillResult}
                        </div>
                      ) : null}

                      {/* Decision #2: Job must exist before application confirmation */}
                      {submittedConfirmation ? (
                        <div className="gs-alert gs-alert-success" data-testid="submitted-confirmed-banner">
                          <CheckCircle2 size={14} aria-hidden="true" />{" "}
                          Application recorded as <strong>{submittedConfirmation.status}</strong>.{" "}
                          <a
                            href={`${connection.appBaseUrl}/jobs/${submittedConfirmation.job_id}`}
                            target="_blank"
                            rel="noopener noreferrer"
                            style={{ color: "inherit", textDecoration: "underline" }}
                          >
                            View in GetSwydd
                          </a>
                        </div>
                      ) : !resolveInfo?.job_matched || !resolveInfo.job_id ? (
                        <div className="gs-alert gs-alert-warn" data-testid="save-job-first-banner">
                          <div style={{ display: "flex", gap: 6, alignItems: "flex-start" }}>
                            <AlertTriangle size={14} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
                            <div>
                              <strong>Save this job first:</strong> Confirming a submission requires an
                              existing GetSwydd job record.{" "}
                              <button
                                type="button"
                                className="gs-btn gs-btn-ghost"
                                onClick={() => setMode("capture")}
                                data-testid="switch-to-capture-btn"
                                style={{ padding: "0 4px", minHeight: 22 }}
                              >
                                Switch to Save opening →
                              </button>
                            </div>
                          </div>
                        </div>
                      ) : (
                        <div
                          style={{
                            borderTop: "1px solid var(--border)",
                            paddingTop: 8,
                            display: "flex",
                            flexDirection: "column",
                            gap: 8,
                          }}
                          data-testid="confirm-submitted-box"
                        >
                          <label
                            style={{
                              display: "flex",
                              alignItems: "flex-start",
                              gap: 6,
                              fontSize: "12px",
                              cursor: "pointer",
                            }}
                          >
                            <input
                              type="checkbox"
                              checked={confirmedHumanReview}
                              onChange={(e) => setConfirmedHumanReview(e.target.checked)}
                              data-testid="confirm-review-checkbox"
                            />
                            <span>
                              I reviewed all fields on the employer page and clicked Submit myself.
                            </span>
                          </label>
                          <button
                            type="button"
                            disabled={
                              confirmingSubmitted || !confirmedHumanReview || !hasApplyConfirm
                            }
                            onClick={() => void handleConfirmSubmitted()}
                            className="gs-btn"
                            data-testid="confirm-submitted-btn"
                          >
                            {confirmingSubmitted ? "Recording..." : "Confirm I submitted"}
                          </button>
                        </div>
                      )}
                    </div>
                  ) : null}
                </>
              )}
            </section>
          ) : savedResult ? (
            <section className="gs-card" data-testid="saved-success-view">
              <div className="gs-row">
                <span className="gs-badge gs-badge-success" style={{ maxWidth: "none" }}>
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
                    style={{
                      color: "inherit",
                      fontWeight: 600,
                      textDecoration: "underline",
                      display: "inline-block",
                      marginTop: 4,
                    }}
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
                    <span className="gs-badge">
                      {localScan.captureMode === "selection" ? "Selected text" : "Main page text"}
                    </span>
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
        </>
      )}
    </main>
  );
}
