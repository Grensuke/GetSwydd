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
        <div
          role="note"
          className="mt-4 rounded-[10px] border border-border bg-warning-soft px-4 py-3 text-[14px] text-warning-text"
        >
          <strong>Draft &mdash; not legal advice.</strong> These terms are a pre-release placeholder for
          owner/development testing only and will be reviewed before public launch.
        </div>
        <Card className="mt-6">
          <CardContent className="flex flex-col gap-4 text-[14px] leading-relaxed text-text-muted">
            <p>
              GetSwydd helps students organize resumes and discover publicly listed internships and
              jobs from official Greenhouse/Lever company career boards and Jobs by Adzuna, plus
              private listings that you paste or capture from an active browser tab (such as Unstop)
              with the Save to GetSwydd extension. We never scrape LinkedIn, Naukri, Internshala, or
              Unstop APIs.
            </p>
            <p>
              GetSwydd generates optional, evidence-grounded tailored resume sections and cover
              letters strictly from facts you have confirmed in your profile (blocking unsupported
              claims deterministically), and never automatically submits applications or sends email
              on your behalf. All outbound applications happen on the original apply page or your
              own Gmail compose tab with your explicit review.
            </p>
            <p>
              Deadlines and fit scores are decision aids only; always verify final eligibility and
              dates directly on the original apply page.
            </p>
          </CardContent>
        </Card>
      </main>
    </div>
  );
}
