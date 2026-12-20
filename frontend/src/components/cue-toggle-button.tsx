"use client";

import { Volume2, VolumeX } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import {
  setSoundAndVoiceCuesEnabled,
  triggerAlertCue,
  useSoundAndVoiceCuesEnabled,
} from "@/lib/alert-cues";
import { cn } from "@/lib/utils";

export function CueToggleButton({ className }: { className?: string }) {
  const enabled = useSoundAndVoiceCuesEnabled();
  const locale = useLocale();
  const t = useTranslations("cues");

  async function handleToggle() {
    const next = !enabled;
    setSoundAndVoiceCuesEnabled(next);
    if (next) {
      const res = await triggerAlertCue({
        type: "success",
        text: t("enabledAnnouncement"),
        locale,
        userInitiated: true,
      });
      if (!res.voiceAvailable) {
        toast.info(t("voiceUnavailableNote", { language: t(`localeName.${locale}`) }));
      }
    }
  }

  return (
    <button
      type="button"
      aria-pressed={enabled}
      aria-label={enabled ? t("toggleOffLabel") : t("toggleOnLabel")}
      title={enabled ? t("toggleOffLabel") : t("toggleOnLabel")}
      onClick={() => void handleToggle()}
      data-testid="header-cue-toggle"
      className={cn(
        "inline-flex h-11 w-11 cursor-pointer items-center justify-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:h-9 md:w-9",
        enabled
          ? "bg-[#183F60] text-[#ffffff] dark:bg-[#65bed0] dark:text-[#0b1c2c]"
          : "text-[#183F60]/70 hover:bg-[#183F60]/10 hover:text-[#183F60] dark:text-text-muted dark:hover:text-text",
        className,
      )}
    >
      {enabled ? (
        <Volume2 className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
      ) : (
        <VolumeX className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
      )}
    </button>
  );
}
