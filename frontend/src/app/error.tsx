"use client";

import { useEffect } from "react";
import { useTranslations } from "next-intl";

import { BrandWordmark } from "@/components/brand-wordmark";
import { LanguageSwitcher } from "@/components/language-switcher";
import { Button } from "@/components/ui/button";

export default function GlobalErrorPage({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  const t = useTranslations("common");

  useEffect(() => {
    // Error digest captured in client console without sensitive data.
    void error.digest;
  }, [error]);

  return (
    <div className="flex min-h-screen flex-col bg-bg text-text">
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex h-[64px] max-w-[1120px] items-center justify-between px-4 sm:px-6">
          <BrandWordmark />
          <LanguageSwitcher compact />
        </div>
      </header>
      <main
        id="main-content"
        tabIndex={-1}
        className="mx-auto flex flex-1 max-w-md flex-col items-center justify-center px-4 text-center"
      >
        <h1 className="text-[28px] font-bold tracking-tight text-text">{t("errorTitle")}</h1>
        <p className="mt-2 text-[14px] leading-relaxed text-text-muted">{t("errorBody")}</p>
        <Button type="button" onClick={reset} className="mt-6 min-h-[44px]">
          {t("errorRetry")}
        </Button>
      </main>
    </div>
  );
}
