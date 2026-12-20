"use client";

import {
  Bell,
  FileText,
  Kanban,
  Search,
  Sparkles,
  Upload,
  Volume2,
  X,
} from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { LanguageSwitcher } from "@/components/language-switcher";
import { Button } from "@/components/ui/button";
import { triggerAlertCue } from "@/lib/alert-cues";
import { apiClient } from "@/lib/api-client";

export const REPLAY_ONBOARDING_EVENT = "getswydd:replay-onboarding";

export function dispatchReplayOnboarding(): void {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event(REPLAY_ONBOARDING_EVENT));
  }
}

export interface FirstRunOnboardingProps {
  initialCompletedAt?: string | null;
}

const STEP_ICONS = [Upload, Search, FileText, Kanban, Bell] as const;

export function FirstRunOnboarding({ initialCompletedAt }: FirstRunOnboardingProps) {
  const locale = useLocale();
  const t = useTranslations("onboardingTour");
  const tCues = useTranslations("cues");
  const [open, setOpen] = useState<boolean>(() => !initialCompletedAt);
  const [stepIdx, setStepIdx] = useState(0);
  const [completedPersisted, setCompletedPersisted] = useState<boolean>(Boolean(initialCompletedAt));
  const [voiceWarning, setVoiceWarning] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    function handleReplay() {
      previousFocusRef.current = document.activeElement as HTMLElement | null;
      setStepIdx(0);
      setVoiceWarning(null);
      setOpen(true);
    }
    window.addEventListener(REPLAY_ONBOARDING_EVENT, handleReplay);
    return () => window.removeEventListener(REPLAY_ONBOARDING_EVENT, handleReplay);
  }, []);

  useEffect(() => {
    if (!open) return;
    const container = dialogRef.current;
    if (!container) return;

    const focusables = Array.from(
      container.querySelectorAll<HTMLElement>(
        'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])',
      ),
    );
    focusables[0]?.focus();

    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        void closeAndMarkComplete();
        return;
      }
      if (e.key !== "Tab" || !container) return;
      const nodes = Array.from(
        container.querySelectorAll<HTMLElement>(
          'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ),
      );
      if (nodes.length === 0) return;
      const first = nodes[0]!;
      const last = nodes[nodes.length - 1]!;
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }

    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, stepIdx]);

  async function closeAndMarkComplete() {
    setOpen(false);
    previousFocusRef.current?.focus();
    if (!completedPersisted) {
      setCompletedPersisted(true);
      try {
        await apiClient.PATCH("/api/v1/me", {
          body: { onboarding_completed: true },
        });
      } catch {
        // Non-blocking fallback
      }
    }
  }

  async function handleListenStep() {
    const stepNum = stepIdx + 1;
    const text = `${t(`steps.step${stepNum}.title`)}. ${t(`steps.step${stepNum}.body`)}`;
    const res = await triggerAlertCue({
      type: "new_match",
      text,
      locale,
      userInitiated: true,
    });
    if (!res.voiceAvailable) {
      const msg = tCues("voiceUnavailableNote", {
        language: tCues(`localeName.${locale}`),
      });
      setVoiceWarning(msg);
      toast.info(msg);
    } else {
      setVoiceWarning(null);
    }
  }

  if (!open) return null;

  const totalSteps = 5;
  const stepNum = stepIdx + 1;
  const StepIcon = STEP_ICONS[stepIdx] ?? Sparkles;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="onboarding-tour-title"
      data-testid="first-run-onboarding-dialog"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm"
    >
      <div
        ref={dialogRef}
        className="w-full max-w-lg rounded-[24px] border border-border bg-surface p-6 text-text shadow-2xl"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2">
            <span className="inline-flex h-10 w-10 items-center justify-center rounded-full bg-accent-soft text-accent">
              <StepIcon className="h-5 w-5" aria-hidden="true" />
            </span>
            <div>
              <p
                data-testid="onboarding-step-progress"
                className="font-mono text-[12px] font-semibold uppercase tracking-[0.04em] text-text-muted"
              >
                {t("stepCounter", { current: stepNum, total: totalSteps })}
              </p>
              <h2
                id="onboarding-tour-title"
                className="text-[20px] font-semibold leading-snug text-text"
              >
                {t(`steps.step${stepNum}.title`)}
              </h2>
            </div>
          </div>

          <button
            type="button"
            aria-label={t("closeLabel")}
            onClick={() => void closeAndMarkComplete()}
            className="inline-flex h-11 w-11 shrink-0 cursor-pointer items-center justify-center rounded-full border border-border text-text-muted hover:bg-surface-muted hover:text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <p className="mt-4 text-[15px] leading-[1.6] text-text-muted">
          {t(`steps.step${stepNum}.body`)}
        </p>

        {stepNum === 5 ? (
          <div className="mt-4 rounded-[12px] border border-border bg-surface-muted p-3">
            <p className="mb-2 text-[12px] font-medium text-text">{t("chooseLanguageNow")}</p>
            <LanguageSwitcher persistToAccount />
          </div>
        ) : null}

        {voiceWarning ? (
          <p role="status" className="mt-3 text-[13px] text-warning-text">
            {voiceWarning}
          </p>
        ) : null}

        <div className="mt-5 flex items-center gap-1.5" aria-hidden="true">
          {Array.from({ length: totalSteps }, (_, idx) => (
            <span
              key={idx}
              className={
                idx <= stepIdx
                  ? "h-1.5 flex-1 rounded-full bg-accent"
                  : "h-1.5 flex-1 rounded-full bg-surface-muted"
              }
            />
          ))}
        </div>

        <div className="mt-6 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => void handleListenStep()}
              data-testid="onboarding-listen-btn"
              className="min-h-[44px]"
            >
              <Volume2 className="h-4 w-4" aria-hidden="true" />
              <span>{t("listen")}</span>
            </Button>

            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => void closeAndMarkComplete()}
              data-testid="onboarding-skip-btn"
              className="min-h-[44px]"
            >
              {t("skip")}
            </Button>
          </div>

          <div className="flex items-center gap-2">
            {stepIdx > 0 ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setStepIdx((s) => Math.max(0, s - 1))}
                data-testid="onboarding-back-btn"
                className="min-h-[44px]"
              >
                {t("back")}
              </Button>
            ) : null}

            {stepIdx < totalSteps - 1 ? (
              <Button
                type="button"
                size="sm"
                onClick={() => setStepIdx((s) => Math.min(totalSteps - 1, s + 1))}
                data-testid="onboarding-next-btn"
                className="min-h-[44px]"
              >
                {t("next")}
              </Button>
            ) : (
              <Button
                type="button"
                size="sm"
                onClick={() => void closeAndMarkComplete()}
                data-testid="onboarding-finish-btn"
                className="min-h-[44px]"
              >
                {t("finish")}
              </Button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
