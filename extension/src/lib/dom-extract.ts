export const MAX_CAPTURE_CHARS = 15_000;
export const MIN_SELECTION_CHARS = 20;
export const EXCERPT_CHARS = 260;

export interface LocalPageScan {
  text: string;
  charCount: number;
  truncated: boolean;
  excerpt: string;
  captureMode: "selection" | "page";
  pageTitle: string;
}

export function normalizeCapturedText(
  rawText: string,
  pageTitle: string,
  captureMode: "selection" | "page",
): LocalPageScan {
  const collapsed = rawText
    .replace(/\r\n?/g, "\n")
    .replace(/[ \t]+\n/g, "\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();

  const truncated = collapsed.length > MAX_CAPTURE_CHARS;
  const text = truncated ? collapsed.slice(0, MAX_CAPTURE_CHARS).trim() : collapsed;
  const singleLine = text.replace(/\s+/g, " ").trim();
  const excerpt =
    singleLine.length > EXCERPT_CHARS
      ? `${singleLine.slice(0, EXCERPT_CHARS).trimEnd()}...`
      : singleLine;

  return {
    text,
    charCount: text.length,
    truncated,
    excerpt,
    captureMode,
    pageTitle: pageTitle.trim(),
  };
}

export function extractFromDocument(doc: Document, selectionText: string): LocalPageScan {
  const cleanSel = selectionText.trim();
  if (cleanSel.length >= MIN_SELECTION_CHARS) {
    return normalizeCapturedText(cleanSel, doc.title || "", "selection");
  }

  const container = doc.querySelector("main, [role='main'], article, #main-content") as
    | HTMLElement
    | null;
  const containerText = (container?.innerText ?? container?.textContent ?? "").trim();
  const rawBody =
    containerText.length >= 80
      ? containerText
      : (doc.body?.innerText ?? doc.body?.textContent ?? "").trim();

  return normalizeCapturedText(rawBody, doc.title || "", "page");
}

/**
 * Self-contained DOM reader injected strictly on explicit user click via
 * chrome.scripting.executeScript({ target: { tabId }, func: readTabDomSelfContained }).
 * Must contain zero external helper references so Chromium serializes it cleanly.
 */
export function readTabDomSelfContained(): {
  rawText: string;
  pageTitle: string;
  captureMode: "selection" | "page";
} {
  const sel = (window.getSelection()?.toString() ?? "").trim();
  const pageTitle = (document.title ?? "").trim();
  if (sel.length >= 20) {
    return { rawText: sel, pageTitle, captureMode: "selection" };
  }

  const primary = document.querySelector("main, [role='main'], article, #main-content");
  const primaryText =
    primary instanceof HTMLElement ? (primary.innerText || primary.textContent || "").trim() : "";
  if (primaryText.length >= 80) {
    return { rawText: primaryText, pageTitle, captureMode: "page" };
  }

  const bodyText = document.body ? (document.body.innerText || document.body.textContent || "").trim() : "";
  return { rawText: bodyText, pageTitle, captureMode: "page" };
}
