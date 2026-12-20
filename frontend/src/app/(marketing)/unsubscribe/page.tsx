import Link from "next/link";
import { Suspense } from "react";
import { getTranslations } from "next-intl/server";

import { BrandWordmark } from "@/components/brand-wordmark";
import { LanguageSwitcher } from "@/components/language-switcher";
import { ThemeToggle } from "@/components/theme-toggle";
import { UnsubscribePanel } from "@/components/unsubscribe-panel";

export default async function UnsubscribePage() {
  const t = await getTranslations("notifications");
  return (
    <div className="min-h-screen bg-bg text-text">
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex h-[68px] max-w-[1120px] items-center justify-between gap-2 px-4 sm:px-6">
          <BrandWordmark />
          <div className="flex items-center gap-2 sm:gap-3">
            <LanguageSwitcher compact />
            <ThemeToggle />
            <Link href="/settings" className="min-h-[44px] inline-flex items-center text-[14px] font-medium text-accent hover:underline">
              {t("unsubSettingsLink")}
            </Link>
          </div>
        </div>
      </header>
      <main id="main-content" tabIndex={-1} className="mx-auto max-w-lg px-4 py-12 sm:px-6">
        <Suspense
          fallback={<div className="h-[220px] animate-pulse rounded-[12px] bg-surface-muted" />}
        >
          <UnsubscribePanel />
        </Suspense>
      </main>
    </div>
  );
}
