import Link from "next/link";
import { getTranslations } from "next-intl/server";

import { BrandWordmark } from "@/components/brand-wordmark";
import { LanguageSwitcher } from "@/components/language-switcher";
import { Button } from "@/components/ui/button";

export default async function NotFoundPage() {
  const t = await getTranslations("common");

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
        <p className="font-mono text-[13px] font-semibold uppercase tracking-[0.18em] text-text-muted">
          404
        </p>
        <h1 className="mt-2 text-[28px] font-bold tracking-tight text-text">
          {t("notFoundTitle")}
        </h1>
        <p className="mt-2 text-[14px] leading-relaxed text-text-muted">{t("notFoundBody")}</p>
        <Button asChild className="mt-6 min-h-[44px]">
          <Link href="/dashboard">{t("notFoundBack")}</Link>
        </Button>
      </main>
    </div>
  );
}
