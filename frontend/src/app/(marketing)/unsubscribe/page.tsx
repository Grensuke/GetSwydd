import Link from "next/link";
import { Suspense } from "react";

import { BrandWordmark } from "@/components/brand-wordmark";
import { ThemeToggle } from "@/components/theme-toggle";
import { UnsubscribePanel } from "@/components/unsubscribe-panel";

export default function UnsubscribePage() {
  return (
    <div className="min-h-screen bg-bg text-text">
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex h-[68px] max-w-[1120px] items-center justify-between px-4 sm:px-6">
          <BrandWordmark />
          <div className="flex items-center gap-3">
            <ThemeToggle />
            <Link href="/settings" className="text-[14px] font-medium text-accent hover:underline">
              Settings
            </Link>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-lg px-4 py-12 sm:px-6">
        <Suspense
          fallback={<div className="h-[220px] animate-pulse rounded-[12px] bg-surface-muted" />}
        >
          <UnsubscribePanel />
        </Suspense>
      </main>
    </div>
  );
}
