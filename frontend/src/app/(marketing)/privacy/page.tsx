import Link from "next/link";

import { BrandWordmark } from "@/components/brand-wordmark";
import { ThemeToggle } from "@/components/theme-toggle";
import { Card, CardContent } from "@/components/ui/card";

export default function PrivacyPage() {
  return (
    <div className="min-h-screen bg-bg text-text">
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex h-[68px] max-w-[1120px] items-center justify-between px-4 sm:px-6">
          <BrandWordmark />
          <div className="flex items-center gap-3">
            <ThemeToggle />
            <Link href="/signup" className="text-[14px] font-medium text-accent hover:underline">
              Back to sign up
            </Link>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-3xl px-4 py-12 sm:px-6">
        <h1 className="text-[36px] font-semibold tracking-[-0.03em]">Privacy &amp; Data Notice</h1>
        <p className="mt-2 text-[14px] text-text-muted">Consent Version: 2026-12-01-v2</p>
        <div
          role="note"
          className="mt-4 rounded-[10px] border border-border bg-warning-soft px-4 py-3 text-[14px] text-warning-text"
        >
          <strong>Draft &mdash; not legal advice.</strong> This notice describes pre-release data
          handling for owner/development testing only; no claims of formal legal compliance are made.
        </div>
        <Card className="mt-6">
          <CardContent className="flex flex-col gap-5 text-[14px] leading-relaxed text-text-muted">
            <section>
              <h2 className="text-[18px] font-semibold text-text">1. What we extract and why</h2>
              <p className="mt-1.5">
                GetSwydd extracts your education, projects, experience, and skills from uploaded
                PDF or DOCX resumes to match and rank relevant internships and entry-level roles.
                Contact details are excluded from job-ranking prompts.
              </p>
            </section>
            <section>
              <h2 className="text-[18px] font-semibold text-text">2. Forbidden fields</h2>
              <p className="mt-1.5">
                We drop and never store date of birth, age, gender, religion, caste, marital
                status, nationality, photo, parents&apos; details, or any government ID number.
              </p>
            </section>
            <section>
              <h2 className="text-[18px] font-semibold text-text">3. Third-party AI processors</h2>
              <p className="mt-1.5">
                Resume parsing and ranking use <strong>Groq</strong> as our primary LLM processor
                (which does not train on customer data under its DPA; Zero Data Retention should be
                enabled before production traffic). <strong>Google Gemini</strong> is used for
                embeddings, scanned-PDF fallback, and outage fallback, and is blocked for real user
                data while running on the free tier.
              </p>
            </section>
            <section>
              <h2 className="text-[18px] font-semibold text-text">4. Retention, export &amp; deletion</h2>
              <p className="mt-1.5">
                Unconfirmed inactive resumes expire after 30 days, and unsaved matches or read
                notifications expire after 90 days. Confirmed profiles remain until you delete your
                account. You can download a full JSON export or permanently delete your account
                (with password re-authentication) anytime from Settings, or turn off emails via the
                one-click unsubscribe link in any notification email.
              </p>
            </section>
          </CardContent>
        </Card>
      </main>
    </div>
  );
}
