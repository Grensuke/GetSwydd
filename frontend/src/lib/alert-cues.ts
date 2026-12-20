"use client";

import { useSyncExternalStore } from "react";

import { toSpeechLocale, type UiLocale } from "@/i18n/config";

export type AlertCueType = "deadline" | "new_match" | "success" | "warning" | "error";

export interface CueToneSpec {
  frequencies: readonly number[];
  durationMs: number;
  wave: OscillatorType;
  colorClass: string;
}

export const ALERT_CUE_SPECS: Record<AlertCueType, CueToneSpec> = {
  deadline: {
    frequencies: [660, 880],
    durationMs: 90,
    wave: "triangle",
    colorClass: "text-warning-text border-warning/35 bg-warning-soft",
  },
  new_match: {
    frequencies: [523.25, 659.25, 783.99],
    durationMs: 80,
    wave: "sine",
    colorClass: "text-accent border-accent/30 bg-accent-soft",
  },
  success: {
    frequencies: [587.33, 880],
    durationMs: 75,
    wave: "sine",
    colorClass: "text-success-text border-success/35 bg-success-soft",
  },
  warning: {
    frequencies: [440, 392],
    durationMs: 95,
    wave: "triangle",
    colorClass: "text-warning-text border-warning/35 bg-warning-soft",
  },
  error: {
    frequencies: [330, 261.63],
    durationMs: 110,
    wave: "square",
    colorClass: "text-danger-text border-danger/35 bg-danger-soft",
  },
};

export const CUE_PREFERENCE_KEY = "getswydd:sound-voice-cues";
const CUE_SETTING_EVENT = "getswydd:cues-setting-change";
export const ARIA_ANNOUNCE_EVENT = "getswydd:aria-announce";
const AUTO_CUE_COOLDOWN_MS = 60_000;
const MAX_SPOKEN_CHARS = 160;

let hasUserGesture = false;
let gestureListenerAttached = false;
let lastAutoCueAt = 0;

function ensureGestureTracking(): void {
  if (typeof window === "undefined" || gestureListenerAttached) return;
  gestureListenerAttached = true;
  const markGesture = () => {
    hasUserGesture = true;
  };
  window.addEventListener("pointerdown", markGesture, { once: true, passive: true });
  window.addEventListener("keydown", markGesture, { once: true, passive: true });
}

export function resetAlertCueStateForTests(): void {
  hasUserGesture = false;
  lastAutoCueAt = 0;
}

export function markCueUserGesture(): void {
  hasUserGesture = true;
}

export function getCuesEnabledSnapshot(): boolean {
  if (typeof window === "undefined") return false;
  return window.localStorage.getItem(CUE_PREFERENCE_KEY) === "true";
}

function getServerCuesSnapshot(): boolean {
  return false;
}

function subscribeCuesSetting(cb: () => void): () => void {
  if (typeof window === "undefined") return () => {};
  const onStorage = (e: StorageEvent) => {
    if (e.key === CUE_PREFERENCE_KEY) cb();
  };
  window.addEventListener("storage", onStorage);
  window.addEventListener(CUE_SETTING_EVENT, cb);
  return () => {
    window.removeEventListener("storage", onStorage);
    window.removeEventListener(CUE_SETTING_EVENT, cb);
  };
}

export function setSoundAndVoiceCuesEnabled(enabled: boolean): void {
  if (typeof window === "undefined") return;
  hasUserGesture = true;
  window.localStorage.setItem(CUE_PREFERENCE_KEY, enabled ? "true" : "false");
  if (!enabled) {
    stopVoicePlayback();
  }
  window.dispatchEvent(new Event(CUE_SETTING_EVENT));
}

export function useSoundAndVoiceCuesEnabled(): boolean {
  return useSyncExternalStore(
    subscribeCuesSetting,
    getCuesEnabledSnapshot,
    getServerCuesSnapshot,
  );
}

export function announceAriaMessage(
  message: string,
  politeness: "polite" | "assertive" = "polite",
): void {
  if (typeof window === "undefined" || !message.trim()) return;
  window.dispatchEvent(
    new CustomEvent<{ message: string; politeness: "polite" | "assertive" }>(
      ARIA_ANNOUNCE_EVENT,
      { detail: { message: message.trim(), politeness } },
    ),
  );
}

export function sanitizeSpokenText(raw: string): string {
  const withoutUrls = raw
    .replace(/https?:\/\/\S+/gi, "")
    .replace(/\b[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\b/gi, "")
    .replace(/\s+/g, " ")
    .trim();
  if (withoutUrls.length <= MAX_SPOKEN_CHARS) return withoutUrls;
  return `${withoutUrls.slice(0, MAX_SPOKEN_CHARS - 3).trimEnd()}...`;
}

export function stopVoicePlayback(): void {
  if (typeof window === "undefined") return;
  if ("speechSynthesis" in window && typeof window.speechSynthesis?.cancel === "function") {
    window.speechSynthesis.cancel();
  }
}

export function playCueTone(
  type: AlertCueType,
  options?: { userInitiated?: boolean },
): boolean {
  if (typeof window === "undefined") return false;
  ensureGestureTracking();
  if (options?.userInitiated) {
    hasUserGesture = true;
  }
  if (!hasUserGesture) return false;

  const AudioCtx =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!AudioCtx) return false;

  const spec = ALERT_CUE_SPECS[type];
  try {
    const ctx = new AudioCtx();
    const now = ctx.currentTime;
    const stepSec = (spec.durationMs + 25) / 1000;

    spec.frequencies.forEach((freq, idx) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = spec.wave;
      osc.frequency.setValueAtTime(freq, now + idx * stepSec);
      gain.gain.setValueAtTime(0.001, now + idx * stepSec);
      gain.gain.exponentialRampToValueAtTime(0.07, now + idx * stepSec + 0.015);
      gain.gain.exponentialRampToValueAtTime(0.001, now + idx * stepSec + spec.durationMs / 1000);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now + idx * stepSec);
      osc.stop(now + idx * stepSec + spec.durationMs / 1000);
    });
    return true;
  } catch {
    return false;
  }
}

export function findMatchingSpeechVoice(
  voices: SpeechSynthesisVoice[],
  targetLang: string,
): SpeechSynthesisVoice | null {
  if (!voices.length) return null;
  const lower = targetLang.toLowerCase();
  const shortCode = lower.split("-")[0]!;
  return (
    voices.find((v) => v.lang.toLowerCase() === lower) ??
    voices.find((v) => v.lang.toLowerCase().startsWith(`${shortCode}-`)) ??
    voices.find((v) => v.lang.toLowerCase() === shortCode) ??
    null
  );
}

export interface SpeakCueResult {
  spoke: boolean;
  tonePlayed: boolean;
  voiceAvailable: boolean;
  bcp47: string;
}

export async function triggerAlertCue(params: {
  type: AlertCueType;
  text: string;
  locale: UiLocale | string;
  userInitiated?: boolean;
  speak?: boolean;
}): Promise<SpeakCueResult> {
  const bcp47 = toSpeechLocale(params.locale);
  const cleaned = sanitizeSpokenText(params.text);
  const politeness =
    params.type === "error" || params.type === "deadline" ? "assertive" : "polite";

  announceAriaMessage(cleaned, politeness);

  if (!params.userInitiated) {
    if (!getCuesEnabledSnapshot()) {
      return { spoke: false, tonePlayed: false, voiceAvailable: true, bcp47 };
    }
    const now = Date.now();
    if (now - lastAutoCueAt < AUTO_CUE_COOLDOWN_MS) {
      return { spoke: false, tonePlayed: false, voiceAvailable: true, bcp47 };
    }
    lastAutoCueAt = now;
  }

  const tonePlayed = playCueTone(params.type, { userInitiated: params.userInitiated });
  const shouldSpeak = params.speak !== false && Boolean(cleaned);

  if (
    !shouldSpeak ||
    typeof window === "undefined" ||
    !("speechSynthesis" in window) ||
    typeof window.SpeechSynthesisUtterance === "undefined"
  ) {
    return { spoke: false, tonePlayed, voiceAvailable: false, bcp47 };
  }

  const synth = window.speechSynthesis;
  let voices = synth.getVoices();
  if (!voices.length && typeof synth.addEventListener === "function") {
    voices = await new Promise<SpeechSynthesisVoice[]>((resolve) => {
      let settled = false;
      const done = () => {
        if (settled) return;
        settled = true;
        synth.removeEventListener("voiceschanged", done);
        resolve(synth.getVoices());
      };
      synth.addEventListener("voiceschanged", done);
      setTimeout(done, 250);
    });
  }

  const matchedVoice = findMatchingSpeechVoice(voices, bcp47);
  if (voices.length > 0 && !matchedVoice) {
    return { spoke: false, tonePlayed, voiceAvailable: false, bcp47 };
  }

  try {
    synth.cancel();
    const utterance = new window.SpeechSynthesisUtterance(cleaned);
    utterance.lang = bcp47;
    if (matchedVoice) {
      utterance.voice = matchedVoice;
    }
    utterance.rate = 1;
    utterance.volume = 0.9;
    synth.speak(utterance);
    return { spoke: true, tonePlayed, voiceAvailable: true, bcp47 };
  } catch {
    return { spoke: false, tonePlayed, voiceAvailable: false, bcp47 };
  }
}
