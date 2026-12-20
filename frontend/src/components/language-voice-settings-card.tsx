"use client";

import { Compass, Globe, Volume2, VolumeX } from "lucide-react";
import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";

import { dispatchReplayOnboarding } from "@/components/first-run-onboarding";
import { LanguageSwitcher } from "@/components/language-switcher";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  setSoundAndVoiceCuesEnabled,
  triggerAlertCue,
  useSoundAndVoiceCuesEnabled,
} from "@/lib/alert-cues";
import { isUiLocale, type UiLocale } from "@/i18n/config";
import { cn } from "@/lib/utils";

export function LanguageVoiceSettingsCard() {
  const tSettings = useTranslations("settings");
  const tCues = useTranslations("cues");
  const tTour = useTranslations("onboardingTour");
  const locale = useLocale();
  const safeLocale: UiLocale = isUiLocale(locale) ? locale : "en";
  const cuesEnabled = useSoundAndVoiceCuesEnabled();
  const [voiceUnavailableNote, setVoiceUnavailableNote] = useState<string | null>(null);

  function handleToggleCues() {
    const next = !cuesEnabled;
    setSoundAndVoiceCuesEnabled(next);
    if (next) {
      const res = triggerAlertCue({
        type: "success",
        text: tCues("enabledAnnouncement"),
        locale: safeLocale,
        userInitiated: true,
        speak: false,
      });
      void res;
    }
  }

  async function handleTestVoice() {
    setVoiceUnavailableNote(null);
    const res = await triggerAlertCue({
      type: "deadline",
      text: tCues("testSampleSentence"),
      locale: safeLocale,
      userInitiated: true,
      speak: true,
    });
    if (!res.voiceAvailable) {
      setVoiceUnavailableNote(
        tCues("voiceUnavailableNote", {
          language: tCues(`localeName.${safeLocale}`),
        }),
      );
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle as="h2" className="flex items-center gap-2 text-[18px]">
          <Globe className="h-5 w-5 text-accent" strokeWidth={1.75} aria-hidden="true" />
          <span>{tSettings("languageSectionTitle")}</span>
        </CardTitle>
        <CardDescription>{tSettings("languageSectionDesc")}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        {/* Display & email language */}
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <span className="text-[14px] font-medium text-text">
            {tSettings("interfaceLanguageLabel")}
          </span>
          <LanguageSwitcher persistToAccount />
        </div>

        {/* Sound & voice alerts toggle + Test voice button */}
        <div className="space-y-3 border-t border-border pt-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="space-y-0.5">
              <p className="text-[14px] font-medium text-text">{tCues("soundVoiceHeading")}</p>
              <p className="text-[13px] text-text-muted">{tCues("soundVoiceDesc")}</p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                role="switch"
                aria-checked={cuesEnabled}
                aria-label={tCues("toggleSwitchLabel")}
                onClick={handleToggleCues}
                className={cn(
                  "inline-flex min-h-[44px] cursor-pointer items-center gap-2 rounded-[8px] border px-3.5 text-[13px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
                  cuesEnabled
                    ? "border-accent bg-accent-soft text-accent"
                    : "border-border bg-surface-muted text-text-muted",
                )}
              >
                {cuesEnabled ? (
                  <Volume2 className="h-4 w-4" aria-hidden="true" />
                ) : (
                  <VolumeX className="h-4 w-4" aria-hidden="true" />
                )}
                <span>{cuesEnabled ? tCues("toggleOffLabel") : tCues("toggleOnLabel")}</span>
              </button>

              <Button
                type="button"
                variant="outline"
                onClick={handleTestVoice}
                className="min-h-[44px]"
              >
                <Volume2 className="h-4 w-4" aria-hidden="true" />
                <span>{tCues("testVoiceButton")}</span>
              </Button>
            </div>
          </div>

          {voiceUnavailableNote ? (
            <p
              role="status"
              className="rounded-[8px] border border-warning/30 bg-warning-soft px-3 py-2 text-[13px] text-warning-text"
            >
              {voiceUnavailableNote}
            </p>
          ) : null}
        </div>

        {/* Replay 5-step onboarding tour */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
          <p className="text-[13px] text-text-muted">{tTour("steps.step5.body")}</p>
          <Button
            type="button"
            variant="outline"
            onClick={dispatchReplayOnboarding}
            className="min-h-[44px]"
          >
            <Compass className="h-4 w-4" aria-hidden="true" />
            <span>{tTour("replayButton")}</span>
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
