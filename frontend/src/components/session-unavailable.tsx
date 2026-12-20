import Link from "next/link";
import { AlertTriangle } from "lucide-react";
import { getTranslations } from "next-intl/server";

import { BrandWordmark } from "@/components/brand-wordmark";
import { ThemeToggle } from "@/components/theme-toggle";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export async function SessionUnavailable({ retryHref = "/dashboard" }: { retryHref?: string }) {
  const t = await getTranslations("common");
  return (
    <div className="flex min-h-screen flex-col bg-bg text-text">
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex h-[64px] max-w-[1120px] items-center justify-between px-4 sm:px-6">
          <BrandWordmark href="/" size="sm" />
          <ThemeToggle />
        </div>
      </header>
      <main id="main-content" tabIndex={-1} className="flex flex-1 items-center justify-center px-4 py-10 sm:px-6 focus:outline-none">
        <Card className="w-full max-w-[440px]" role="alert">
          <CardHeader>
            <div className="mb-2 flex h-10 w-10 items-center justify-center rounded-[10px] bg-warning-soft text-warning-text">
              <AlertTriangle className="h-5 w-5" strokeWidth={1.75} aria-hidden="true" />
            </div>
            <CardTitle className="text-[20px]">{t("sessionUnavailableTitle")}</CardTitle>
            <CardDescription>{t("sessionUnavailableBody")}</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-3">
            <Button asChild className="min-h-[44px]">
              <a href={retryHref}>{t("tryAgain")}</a>
            </Button>
            <Button asChild variant="outline" className="min-h-[44px]">
              <Link href="/">{t("backToHome")}</Link>
            </Button>
          </CardContent>
        </Card>
      </main>
    </div>
  );
}
