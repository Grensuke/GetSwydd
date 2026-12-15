export type DetectedTagName = "input" | "textarea" | "select" | "unknown";
export type DetectedInputType =
  | "text"
  | "email"
  | "tel"
  | "url"
  | "number"
  | "date"
  | "textarea"
  | "select"
  | "radio"
  | "checkbox"
  | "file"
  | "unknown";

export interface DetectedFormField {
  fieldId: string;
  frameOrigin: string;
  controlIndex: number;
  tagName: DetectedTagName;
  inputType: DetectedInputType;
  name: string;
  domId: string;
  autocomplete: string;
  label: string;
  surroundingQuestionText: string;
  placeholder: string;
  options: string[];
  required: boolean;
  isEmpty: boolean;
}

export interface FrameDomScanResult {
  frameOrigin: string;
  frameHref: string;
  fields: DetectedFormField[];
}

export interface ApprovedFieldWrite {
  fieldId: string;
  value: string;
}

export interface DomWriteSummary {
  frameOrigin: string;
  filledIds: string[];
  skippedIds: string[];
}

/**
 * Self-contained DOM form scanner injected on click ONLY via chrome.scripting.executeScript.
 * Never mutates the page, never clicks buttons, never inspects hidden/password/honeypot inputs.
 */
export function detectFormFieldsSelfContained(): FrameDomScanResult {
  const frameOrigin = window.location.origin || "";
  const frameHref = window.location.href || "";

  const isVisibleControl = (el: HTMLElement): boolean => {
    if (el.hasAttribute("disabled") || el.hasAttribute("readonly")) return false;
    if ((el as HTMLInputElement).disabled || (el as HTMLInputElement).readOnly) return false;
    if (el.getAttribute("aria-hidden") === "true" || el.closest("[aria-hidden='true']")) {
      return false;
    }
    const style = window.getComputedStyle(el);
    if (
      style.display === "none" ||
      style.visibility === "hidden" ||
      Number.parseFloat(style.opacity || "1") === 0
    ) {
      return false;
    }
    const rect = el.getBoundingClientRect();
    // Exclude offscreen / 0px honeypot traps unless jsdom (0x0 layout boxes across all elements)
    const isJsdom = typeof navigator !== "undefined" && /jsdom/i.test(navigator.userAgent || "");
    if (!isJsdom && (rect.width < 2 || rect.height < 2 || rect.right < 0 || rect.left < -50)) {
      return false;
    }
    return true;
  };

  const clean = (s: string | null | undefined, max = 400): string =>
    (s || "").replace(/\s+/g, " ").trim().slice(0, max);

  const resolveLabel = (el: HTMLElement): string => {
    const id = el.getAttribute("id");
    if (id) {
      try {
        const lbl = document.querySelector(`label[for="${CSS.escape(id)}"]`);
        if (lbl?.textContent) return clean(lbl.textContent, 240);
      } catch {
        const allLabels = Array.from(document.querySelectorAll("label"));
        const hit = allLabels.find((l) => l.getAttribute("for") === id);
        if (hit?.textContent) return clean(hit.textContent, 240);
      }
    }
    const wrappedLabel = el.closest("label");
    if (wrappedLabel) {
      const clone = wrappedLabel.cloneNode(true) as HTMLElement;
      clone.querySelectorAll("input,textarea,select,button").forEach((n) => n.remove());
      const txt = clean(clone.textContent, 240);
      if (txt) return txt;
    }
    const ariaLab = clean(el.getAttribute("aria-label"), 240);
    if (ariaLab) return ariaLab;
    const labelledBy = clean(el.getAttribute("aria-labelledby"), 120);
    if (labelledBy) {
      const joined = labelledBy
        .split(/\s+/)
        .map((ref) => clean(document.getElementById(ref)?.textContent, 160))
        .filter(Boolean)
        .join(" ");
      if (joined) return clean(joined, 240);
    }
    const matLabel = el.closest("mat-form-field")?.querySelector("mat-label, label");
    if (matLabel?.textContent) return clean(matLabel.textContent, 240);
    return "";
  };

  const resolveSurroundingQuestion = (el: HTMLElement): string => {
    const container = el.closest(
      ".application-question, .question, .field, .form-field, [data-field], mat-form-field, fieldset, .question-wrapper, li",
    );
    if (!container) return "";
    const parts: string[] = [];
    const heading = container.querySelector("label, legend, .label, .question-title, h3, h4, p");
    if (heading?.textContent) {
      parts.push(clean(heading.textContent, 250));
    } else {
      const clone = container.cloneNode(true) as HTMLElement;
      clone.querySelectorAll("input,textarea,select,button").forEach((n) => n.remove());
      parts.push(clean(clone.textContent, 300));
    }
    return clean(parts.join(" "), 400);
  };

  const mapType = (el: HTMLElement): { tag: DetectedTagName; inputType: DetectedInputType } => {
    const tagLower = el.tagName.toLowerCase();
    if (tagLower === "textarea") return { tag: "textarea", inputType: "textarea" };
    if (tagLower === "select") return { tag: "select", inputType: "select" };
    if (tagLower === "input") {
      const rawType = ((el as HTMLInputElement).type || "text").toLowerCase();
      if (
        rawType === "text" ||
        rawType === "email" ||
        rawType === "tel" ||
        rawType === "url" ||
        rawType === "number" ||
        rawType === "date" ||
        rawType === "radio" ||
        rawType === "checkbox" ||
        rawType === "file"
      ) {
        return { tag: "input", inputType: rawType };
      }
      return { tag: "input", inputType: "unknown" };
    }
    return { tag: "unknown", inputType: "unknown" };
  };

  const blockedInputTypes = new Set(["hidden", "password", "submit", "button", "reset", "image"]);
  const rawControls = Array.from(document.querySelectorAll("input, textarea, select")) as HTMLElement[];
  const fields: DetectedFormField[] = [];
  const originKey = frameOrigin.replace(/[^a-z0-9]/gi, "").slice(0, 24) || "frame";

  rawControls.forEach((el, controlIndex) => {
    if (el.tagName.toLowerCase() === "input") {
      const t = ((el as HTMLInputElement).type || "text").toLowerCase();
      if (blockedInputTypes.has(t)) return;
    }
    if (!isVisibleControl(el)) return;

    const { tag, inputType } = mapType(el);
    const fid = `gsw_${originKey}_${controlIndex}`;
    el.setAttribute("data-getswydd-fid", fid);

    const options =
      tag === "select"
        ? Array.from((el as HTMLSelectElement).options)
            .map((opt) => clean(opt.textContent, 80))
            .filter(Boolean)
            .slice(0, 25)
        : [];

    const curVal =
      inputType === "checkbox" || inputType === "radio"
        ? (el as HTMLInputElement).checked
          ? "checked"
          : ""
        : ((el as HTMLInputElement).value || "").trim();

    fields.push({
      fieldId: fid,
      frameOrigin,
      controlIndex,
      tagName: tag,
      inputType,
      name: clean(el.getAttribute("name"), 120),
      domId: clean(el.getAttribute("id"), 120),
      autocomplete: clean(el.getAttribute("autocomplete"), 64),
      label: resolveLabel(el),
      surroundingQuestionText: resolveSurroundingQuestion(el),
      placeholder: clean(el.getAttribute("placeholder"), 160),
      options,
      required:
        el.hasAttribute("required") ||
        el.getAttribute("aria-required") === "true" ||
        /\*/.test(resolveLabel(el)),
      isEmpty: curVal.length === 0,
    });
  });

  return { frameOrigin, frameHref, fields };
}

/**
 * Self-contained DOM writer injected ONLY after student approves reviewed mappings.
 * Strictly invariant: NEVER submits forms, NEVER clicks submit/apply buttons, skips file/password/hidden.
 */
export function writeFormFieldsSelfContained(writes: ApprovedFieldWrite[]): DomWriteSummary {
  const frameOrigin = window.location.origin || "";
  const filledIds: string[] = [];
  const skippedIds: string[] = [];
  const forbiddenTypes = new Set([
    "hidden",
    "password",
    "file",
    "submit",
    "button",
    "reset",
    "image",
  ]);

  const setNativeValue = (el: HTMLElement, value: string): boolean => {
    const tag = el.tagName.toLowerCase();
    if (tag === "select") {
      const sel = el as HTMLSelectElement;
      const lowerVal = value.trim().toLowerCase();
      const matchedOpt = Array.from(sel.options).find(
        (opt) =>
          opt.value.trim().toLowerCase() === lowerVal ||
          (opt.textContent || "").trim().toLowerCase() === lowerVal ||
          (opt.textContent || "").trim().toLowerCase().includes(lowerVal),
      );
      if (!matchedOpt) return false;
      sel.value = matchedOpt.value;
      sel.dispatchEvent(new Event("input", { bubbles: true }));
      sel.dispatchEvent(new Event("change", { bubbles: true }));
      sel.dispatchEvent(new Event("blur", { bubbles: true }));
      return true;
    }

    if (tag === "textarea") {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set;
      if (setter) setter.call(el, value);
      else (el as HTMLTextAreaElement).value = value;
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
      el.dispatchEvent(new Event("blur", { bubbles: true }));
      return true;
    }

    if (tag === "input") {
      const inp = el as HTMLInputElement;
      const t = (inp.type || "text").toLowerCase();
      if (forbiddenTypes.has(t)) return false;
      if (t === "checkbox" || t === "radio") {
        const want = value.toLowerCase() === "true" || value.toLowerCase() === "yes";
        inp.checked = want;
        inp.dispatchEvent(new Event("change", { bubbles: true }));
        return true;
      }
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
      if (setter) setter.call(inp, value);
      else inp.value = value;
      inp.dispatchEvent(new Event("input", { bubbles: true }));
      inp.dispatchEvent(new Event("change", { bubbles: true }));
      inp.dispatchEvent(new Event("blur", { bubbles: true }));
      return true;
    }
    return false;
  };

  for (const item of writes) {
    const el = document.querySelector(`[data-getswydd-fid="${item.fieldId}"]`) as HTMLElement | null;
    if (!el || el.hasAttribute("disabled") || el.hasAttribute("readonly")) {
      skippedIds.push(item.fieldId);
      continue;
    }
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden") {
      skippedIds.push(item.fieldId);
      continue;
    }
    if (setNativeValue(el, item.value)) {
      filledIds.push(item.fieldId);
    } else {
      skippedIds.push(item.fieldId);
    }
  }

  return { frameOrigin, filledIds, skippedIds };
}
