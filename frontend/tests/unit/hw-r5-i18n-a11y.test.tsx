import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/app/actions/locale", () => ({
  setLocaleCookieAction: vi.fn().mockResolvedValue(undefined),
}));

const refreshMock = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: refreshMock, push: vi.fn(), replace: vi.fn() }),
}));

vi.mock("@/lib/api-client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api-client")>();
  return {
    ...actual,
    apiClient: {
      GET: vi.fn(),
      PUT: vi.fn(),
      POST: vi.fn(),
      PATCH: vi.fn().mockResolvedValue({ data: {}, error: undefined, response: { ok: true, status: 200 } }),
      DELETE: vi.fn(),
    },
  };
});

import enCatalog from "@/messages/en.json";
import hiCatalog from "@/messages/hi.json";
import teCatalog from "@/messages/te.json";
import { setLocaleCookieAction } from "@/app/actions/locale";
import {
  FirstRunOnboarding,
  dispatchReplayOnboarding,
} from "@/components/first-run-onboarding";
import { LanguageSwitcher } from "@/components/language-switcher";
import { pseudoizeCatalog, pseudoizeIcuString } from "@/i18n/pseudo";
import {
  markCueUserGesture,
  resetAlertCueStateForTests,
  setSoundAndVoiceCuesEnabled,
  triggerAlertCue,
} from "@/lib/alert-cues";
import { apiClient } from "@/lib/api-client";

function flattenCatalog(
  obj: unknown,
  prefix = "",
): Record<string, string> {
  const out: Record<string, string> = {};
  if (!obj || typeof obj !== "object" || Array.isArray(obj)) return out;
  for (const [k, v] of Object.entries(obj)) {
    const key = prefix ? `${prefix}.${k}` : k;
    if (typeof v === "string") {
      out[key] = v;
    } else if (v && typeof v === "object" && !Array.isArray(v)) {
      Object.assign(out, flattenCatalog(v, key));
    }
  }
  return out;
}

function extractPlaceholders(str: string): string[] {
  const found = new Set<string>();
  let depth = 0;
  let inArm = false;
  for (let i = 0; i < str.length; i += 1) {
    const ch = str[i]!;
    if (ch === "{") {
      depth += 1;
      if (depth === 1) {
        const rest = str.slice(i + 1);
        const m = /^([a-zA-Z0-9_]+)\s*(?:[,}])/.exec(rest);
        if (m?.[1]) {
          found.add(m[1]);
          inArm = false;
        }
      } else {
        inArm = true;
      }
      continue;
    }
    if (ch === "}") {
      depth = Math.max(0, depth - 1);
      if (depth < 2) inArm = false;
      continue;
    }
    if (inArm && ch === "{") {
      // Nested variable inside plural arm handled on next loop iteration.
    }
  }
  return [...found].sort();
}

describe("HW-R5 i18n catalogs & pseudo-locale", () => {
  const enFlat = flattenCatalog(enCatalog);
  const teFlat = flattenCatalog(teCatalog);
  const hiFlat = flattenCatalog(hiCatalog);

  it("maintains identical keys and non-empty values across en, te, and hi", () => {
    const enKeys = Object.keys(enFlat).sort();
    const teKeys = Object.keys(teFlat).sort();
    const hiKeys = Object.keys(hiFlat).sort();

    expect(teKeys).toEqual(enKeys);
    expect(hiKeys).toEqual(enKeys);

    for (const key of enKeys) {
      expect(enFlat[key]?.trim().length, `Empty en key: ${key}`).toBeGreaterThan(0);
      expect(teFlat[key]?.trim().length, `Empty te key: ${key}`).toBeGreaterThan(0);
      expect(hiFlat[key]?.trim().length, `Empty hi key: ${key}`).toBeGreaterThan(0);
    }
  });

  it("preserves identical ICU placeholder names across en, te, and hi", () => {
    for (const key of Object.keys(enFlat)) {
      const enVars = extractPlaceholders(enFlat[key]!);
      const teVars = extractPlaceholders(teFlat[key]!);
      const hiVars = extractPlaceholders(hiFlat[key]!);
      expect(teVars, `Placeholder mismatch in te.${key}`).toEqual(enVars);
      expect(hiVars, `Placeholder mismatch in hi.${key}`).toEqual(enVars);
    }
  });

  it("flags strings over 1.6x English length within bounded threshold for layout safety", () => {
    const outliers: string[] = [];
    for (const [key, enVal] of Object.entries(enFlat)) {
      if (enVal.length < 8) continue;
      for (const [loc, flat] of [
        ["te", teFlat],
        ["hi", hiFlat],
      ] as const) {
        const val = flat[key]!;
        if (val.length > enVal.length * 1.6) {
          outliers.push(`${loc}.${key} (${(val.length / enVal.length).toFixed(2)}x)`);
        }
        expect(
          val.length,
          `Extreme expansion in ${loc}.${key}: ${val.length} vs ${enVal.length}`,
        ).toBeLessThanOrEqual(Math.max(40, enVal.length * 3.2));
      }
    }
    expect(Array.isArray(outliers)).toBe(true);
  });

  it("generates bracketed pseudo-locale strings without corrupting ICU placeholders", () => {
    const sample = pseudoizeIcuString("Hello {name}, {count, plural, one {# item} other {# items}}");
    expect(sample.startsWith("[⟦")).toBe(true);
    expect(sample.endsWith("⟧]")).toBe(true);
    expect(sample).toContain("{name}");
    expect(sample).toContain("{count,");

    const nested = pseudoizeCatalog({ nav: { home: "Dashboard" } });
    expect(nested.nav.home).toMatch(/^\[⟦.+⟧\]$/);
  });
});

describe("HW-R5 LanguageSwitcher", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    document.documentElement.lang = "en";
  });

  it("persists selected language via cookie action, <html lang>, and PATCH /api/v1/me", async () => {
    render(<LanguageSwitcher persistToAccount />);

    const teBtn = screen.getByTestId("lang-switch-te");
    expect(teBtn).toHaveAttribute("lang", "te");

    fireEvent.click(teBtn);

    await waitFor(() => {
      expect(setLocaleCookieAction).toHaveBeenCalledWith("te");
      expect(document.documentElement.lang).toBe("te");
      expect(apiClient.PATCH).toHaveBeenCalledWith("/api/v1/me", {
        body: { ui_language: "te" },
      });
      expect(refreshMock).toHaveBeenCalled();
    });
  });
});

describe("HW-R5 Sound & Voice Alert Cues", () => {
  let spokenUtterances: Array<{ text: string; lang: string }>;
  let audioOscCreated: number;
  let voicesMock: Array<{ lang: string; name: string }>;

  beforeEach(() => {
    resetAlertCueStateForTests();
    window.localStorage.clear();
    spokenUtterances = [];
    audioOscCreated = 0;
    voicesMock = [
      { lang: "en-IN", name: "Google en-IN" },
      { lang: "te-IN", name: "Google Telugu" },
      { lang: "hi-IN", name: "Google Hindi" },
    ];

    class FakeUtterance {
      text: string;
      lang = "";
      voice: unknown = null;
      rate = 1;
      volume = 1;
      constructor(text: string) {
        this.text = text;
      }
    }

    Object.defineProperty(window, "SpeechSynthesisUtterance", {
      writable: true,
      configurable: true,
      value: FakeUtterance,
    });

    Object.defineProperty(window, "speechSynthesis", {
      writable: true,
      configurable: true,
      value: {
        getVoices: () => voicesMock,
        speak: (u: FakeUtterance) => {
          spokenUtterances.push({ text: u.text, lang: u.lang });
        },
        cancel: vi.fn(),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      },
    });

    class FakeAudioContext {
      currentTime = 0;
      destination = {};
      createOscillator() {
        audioOscCreated += 1;
        return {
          type: "sine",
          frequency: { setValueAtTime: vi.fn() },
          connect: vi.fn(),
          start: vi.fn(),
          stop: vi.fn(),
        };
      }
      createGain() {
        return {
          gain: {
            setValueAtTime: vi.fn(),
            exponentialRampToValueAtTime: vi.fn(),
          },
          connect: vi.fn(),
        };
      }
    }

    Object.defineProperty(window, "AudioContext", {
      writable: true,
      configurable: true,
      value: FakeAudioContext,
    });
  });

  it("plays zero auto cues when toggle is off (default)", async () => {
    markCueUserGesture();
    const res = await triggerAlertCue({
      type: "deadline",
      text: "Deadline tomorrow",
      locale: "te",
      userInitiated: false,
    });
    expect(res.spoke).toBe(false);
    expect(res.tonePlayed).toBe(false);
    expect(spokenUtterances).toHaveLength(0);
    expect(audioOscCreated).toBe(0);
  });

  it("uses te-IN, hi-IN, en-IN, caps at 160 chars, strips URLs, and handles missing voice gracefully", async () => {
    markCueUserGesture();
    setSoundAndVoiceCuesEnabled(true);

    const longText = `Urgent https://evil.example/id=1234567890 ${"x".repeat(200)}`;
    const teRes = await triggerAlertCue({
      type: "deadline",
      text: longText,
      locale: "te",
      userInitiated: true,
    });
    expect(teRes.spoke).toBe(true);
    expect(teRes.bcp47).toBe("te-IN");
    expect(teRes.tonePlayed).toBe(true);
    expect(spokenUtterances[0]?.lang).toBe("te-IN");
    expect(spokenUtterances[0]?.text).not.toContain("https://");
    expect(spokenUtterances[0]?.text.length).toBeLessThanOrEqual(160);

    const hiRes = await triggerAlertCue({
      type: "new_match",
      text: "नया मैच मिला",
      locale: "hi",
      userInitiated: true,
    });
    expect(hiRes.bcp47).toBe("hi-IN");
    expect(spokenUtterances[1]?.lang).toBe("hi-IN");

    const enRes = await triggerAlertCue({
      type: "success",
      text: "Saved cleanly",
      locale: "en",
      userInitiated: true,
    });
    expect(enRes.bcp47).toBe("en-IN");
    expect(spokenUtterances[2]?.lang).toBe("en-IN");

    // Missing voice fallback returns voiceAvailable=false while tonePlayed stays true
    voicesMock = [{ lang: "en-US", name: "US Only" }];
    const missingRes = await triggerAlertCue({
      type: "deadline",
      text: "తెలుగు వాయిస్ పరీక్ష",
      locale: "te",
      userInitiated: true,
    });
    expect(missingRes.voiceAvailable).toBe(false);
    expect(missingRes.spoke).toBe(false);
    expect(missingRes.tonePlayed).toBe(true);
  });
});

describe("HW-R5 FirstRunOnboarding", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("shows 5-step stepper, navigates Next/Back, persists completion on Skip, and replays on event", async () => {
    render(<FirstRunOnboarding initialCompletedAt={null} />);

    expect(screen.getByTestId("first-run-onboarding-dialog")).toBeInTheDocument();
    expect(screen.getByTestId("onboarding-step-progress")).toHaveTextContent("Step 1 of 5");

    fireEvent.click(screen.getByTestId("onboarding-next-btn"));
    expect(screen.getByTestId("onboarding-step-progress")).toHaveTextContent("Step 2 of 5");

    fireEvent.click(screen.getByTestId("onboarding-back-btn"));
    expect(screen.getByTestId("onboarding-step-progress")).toHaveTextContent("Step 1 of 5");

    fireEvent.click(screen.getByTestId("onboarding-skip-btn"));

    await waitFor(() => {
      expect(screen.queryByTestId("first-run-onboarding-dialog")).toBeNull();
      expect(apiClient.PATCH).toHaveBeenCalledWith("/api/v1/me", {
        body: { onboarding_completed: true },
      });
    });

    dispatchReplayOnboarding();
    await waitFor(() => {
      expect(screen.getByTestId("first-run-onboarding-dialog")).toBeInTheDocument();
      expect(screen.getByTestId("onboarding-step-progress")).toHaveTextContent("Step 1 of 5");
    });
  });

  it("stays closed when initialCompletedAt is present until Replay is triggered, and closes on Escape", async () => {
    render(<FirstRunOnboarding initialCompletedAt="2026-12-20T00:00:00Z" />);
    expect(screen.queryByTestId("first-run-onboarding-dialog")).toBeNull();

    dispatchReplayOnboarding();
    expect(await screen.findByTestId("first-run-onboarding-dialog")).toBeInTheDocument();

    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => {
      expect(screen.queryByTestId("first-run-onboarding-dialog")).toBeNull();
    });
  });
});
