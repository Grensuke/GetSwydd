"use client";

import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { useTransition } from "react";

import { setLocaleCookieAction } from "@/app/actions/locale";
import { LOCALE_OPTIONS, type UiLocale } from "@/i18n/config";
import { apiClient } from "@/lib/api-client";
import { cn } from "@/lib/utils";

export interface LanguageSwitcherProps {
  /** Persist choice to user profile via PATCH /api/v1/me when logged in. */
  persistToAccount?: boolean;
  compact?: boolean;
  vertical?: boolean;
  className?: string;
}

export function LanguageSwitcher({
  persistToAccount = false,
  compact = false,
  vertical = false,
  className,
}: LanguageSwitcherProps) {
  const activeLocale = useLocale();
  const t = useTranslations("common");
  const router = useRouter();
  const [isPending, startTransition] = useTransition();

  function handleSelect(nextLocale: UiLocale) {
    if (nextLocale === activeLocale) return;
    startTransition(async () => {
      await setLocaleCookieAction(nextLocale);
      if (typeof document !== "undefined") {
        document.documentElement.lang = nextLocale;
        document.cookie = `NEXT_LOCALE=${nextLocale}; path=/; max-age=31536000; samesite=lax`;
      }
      if (persistToAccount) {
        try {
          await apiClient.PATCH("/api/v1/me", {
            body: { ui_language: nextLocale },
          });
        } catch {
          // Non-fatal: cookie already updated locally.
        }
      }
      router.refresh();
    });
  }

  return (
    <div
      role="group"
      aria-label={t("languageSwitcherLabel")}
      className={cn(
        "inline-flex items-center border border-border bg-surface p-0.5 shadow-xs",
        vertical ? "w-[58px] flex-col gap-0.5 rounded-[16px]" : "rounded-full",
        className,
      )}
    >
      {LOCALE_OPTIONS.map((opt) => {
        const selected = activeLocale === opt.code;
        return (
          <button
            key={opt.code}
            type="button"
            lang={opt.code}
            aria-pressed={selected}
            aria-label={opt.nativeLabel}
            disabled={isPending}
            onClick={() => handleSelect(opt.code)}
            data-testid={`lang-switch-${opt.code}`}
            className={cn(
              "inline-flex cursor-pointer items-center justify-center rounded-full font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
              vertical
                ? "min-h-[30px] w-full rounded-[12px] px-1 py-0.5 text-[10.5px] leading-tight"
                : compact
                  ? "min-h-[44px] min-w-[44px] px-2 py-1 text-[11px] md:min-h-[36px]"
                  : "min-h-[44px] min-w-[44px] px-3 py-1 text-[12px]",
              selected
                ? "bg-accent text-accent-fg shadow-xs"
                : "text-text-muted hover:bg-surface-muted hover:text-text",
            )}
          >
            {compact ? opt.shortLabel : opt.nativeLabel}
          </button>
        );
      })}
    </div>
  );
}
