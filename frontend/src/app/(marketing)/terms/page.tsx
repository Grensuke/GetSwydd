import Link from "next/link";

import { BrandWordmark } from "@/components/brand-wordmark";
import { ThemeToggle } from "@/components/theme-toggle";
import { Card, CardContent } from "@/components/ui/card";

export default function TermsPage() {
  return (
    <div className="min-h-screen bg-bg text-text">
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex h-[68px] max-w-[1120px] items-center justify-between px-4 sm:px-6">
          <BrandWordmark />
          <div className="flex items-center gap-3">
            <ThemeToggle />
            <Link href="/" className="text-[14px] font-medium text-accent hover:underline">
              Home
            </Link>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-3xl px-4 py-12 sm:px-6">
        <h1 className="text-[36px] font-semibold tracking-[-0.03em]">Terms of Use</h1>
        <p className="mt-2 text-[14px] text-text-muted">Phase 1 Pre-Release</p>
        <Card className="mt-8">
          <CardContent className="flex flex-col gap-4 text-[14px] leading-relaxed text-text-muted">
            <p>
              GetSwydd helps students organize resumes and discover publicly listed internships and
              jobs from permitted official APIs. All outbound applications happen on the employer or
              job source&apos;s official page.
            </p>
            <p>
              Deadlines and fit scores are decision aids only; always verify final eligibility and
              dates directly on the official apply page.
            </p>
          </CardContent>
        </Card>
      </main>
    </div>
  );
}
