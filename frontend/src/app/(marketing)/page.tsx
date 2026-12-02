import Link from "next/link";
import { ArrowRight, Check, Lock, ShieldCheck, Sparkles } from "lucide-react";

import { BrandWordmark } from "@/components/brand-wordmark";
import { CompanyAvatar } from "@/components/company-avatar";
import { DeadlineBadge } from "@/components/deadline-badge";
import { FitRing } from "@/components/fit-ring";
import { SkillChip } from "@/components/skill-chip";
import { ThemeToggle } from "@/components/theme-toggle";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";

const FAQS = [
  {
    q: "Which job sources does GetSwydd search?",
    a: "Only official public APIs and company ATS boards (Adzuna India, Greenhouse, and Lever, plus manual CSV imports for campus placements). We never scrape LinkedIn, Naukri, or Internshala.",
  },
  {
    q: "How do you avoid AI-invented skills?",
    a: "Every extracted skill must link to an exact evidence snippet from your resume text. Anything without verifiable evidence is dropped automatically, and you review and confirm your profile before matching starts.",
  },
  {
    q: "What happens to my resume data?",
    a: "Your resume text is parsed via Groq (primary) with Google Gemini used for embeddings and scanned-PDF fallback. Contact info is omitted from job-ranking prompts, and sensitive fields like DOB, gender, or government IDs are never stored.",
  },
  {
    q: "Does GetSwydd auto-apply without asking me?",
    a: "No. Phase 1 focuses purely on discovery, ranking, and deadline reminders. You always open the official apply link yourself.",
  },
];

export default function LandingPage() {
  return (
    <div className="min-h-screen bg-bg text-text">
      {/* Top Navbar */}
      <header className="sticky top-0 z-30 border-b border-border bg-surface/95 backdrop-blur-xs">
        <div className="mx-auto flex h-[68px] max-w-[1120px] items-center justify-between gap-3 px-4 sm:px-6">
          <BrandWordmark />
          <nav aria-label="Marketing navigation" className="hidden items-center gap-7 text-[14px] font-medium text-text-muted md:flex">
            <a href="#how-it-works" className="hover:text-text transition-colors">
              How it works
            </a>
            <a href="#privacy-control" className="hover:text-text transition-colors">
              Privacy
            </a>
            <a href="#faq" className="hover:text-text transition-colors">
              FAQ
            </a>
          </nav>
          <div className="flex shrink-0 items-center gap-2">
            <ThemeToggle />
            <Button asChild variant="ghost" size="sm" className="hidden sm:inline-flex">
              <Link href="/login">Log in</Link>
            </Button>
            <Button asChild size="sm">
              <Link href="/signup">Get started</Link>
            </Button>
          </div>
        </div>
      </header>

      <main>
        {/* Hero with subtle single radial aura */}
        <section
          className="relative border-b border-border"
          style={{
            backgroundImage:
              "radial-gradient(70% 55% at 72% 18%, color-mix(in oklab, var(--accent) 10%, transparent) 0%, transparent 70%)",
          }}
        >
          <div className="mx-auto grid max-w-[1120px] gap-12 px-4 py-14 sm:px-6 md:grid-cols-[1.05fr_0.95fr] md:items-center md:py-20">
            <div className="flex flex-col items-start">
              <Badge variant="accent" className="mb-5">
                Built for students in India · Phase 1
              </Badge>
              <h1 className="text-[36px] font-semibold leading-[1.08] tracking-[-0.03em] sm:text-[48px]">
                Your next internship, found while you sleep.
              </h1>
              <p className="mt-5 max-w-[500px] text-[18px] leading-[1.5] text-text-muted">
                Upload your resume once. GetSwydd reads it, finds opportunities that fit, and tells
                you before deadlines slip.
              </p>

              <div className="mt-7 flex flex-wrap items-center gap-3">
                <Button asChild size="lg">
                  <Link href="/signup">
                    Upload resume — free
                    <ArrowRight className="h-4 w-4" strokeWidth={1.75} />
                  </Link>
                </Button>
                <Button asChild variant="outline" size="lg">
                  <a href="#how-it-works">See how matching works</a>
                </Button>
              </div>

              <ul className="mt-6 flex flex-wrap items-center gap-x-5 gap-y-2 text-[12px] text-text-muted">
                <li className="inline-flex items-center gap-1.5">
                  <Check className="h-3.5 w-3.5 text-success" strokeWidth={2} />
                  Evidence-verified skills
                </li>
                <li className="inline-flex items-center gap-1.5">
                  <Check className="h-3.5 w-3.5 text-success" strokeWidth={2} />
                  Official APIs only
                </li>
                <li className="inline-flex items-center gap-1.5">
                  <Check className="h-3.5 w-3.5 text-success" strokeWidth={2} />
                  Groq &amp; Gemini privacy controls
                </li>
              </ul>
            </div>

            {/* Hero Visual Built From Real Product Components (Fictional Indian Companies) */}
            <div className="flex min-w-0 flex-col gap-4" aria-label="Sample student match preview">
              <div className="flex items-center justify-between gap-3 rounded-[12px] border border-border bg-surface px-4 py-3 text-[12px] shadow-[var(--shadow-float)]">
                <div className="flex min-w-0 items-center gap-2.5 font-medium">
                  <span className="h-2 w-2 shrink-0 rounded-full bg-success" aria-hidden="true" />
                  <span className="truncate">Resume parsed · 14 skills verified across 4 areas</span>
                </div>
                <span className="tabular-mono shrink-0 text-text-muted">12.4s</span>
              </div>

              <Card className="shadow-[var(--shadow-float)]">
                <CardContent className="flex flex-col gap-4">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex min-w-0 items-center gap-3">
                      <CompanyAvatar company="KaveriPay" />
                      <div className="min-w-0">
                        <div className="truncate text-[16px] font-semibold tracking-[-0.01em]">
                          Backend Engineering Intern
                        </div>
                        <div className="truncate text-[12px] text-text-muted">
                          KaveriPay · Bengaluru (Hybrid) ·{" "}
                          <span className="tabular-mono">₹40,000/mo</span>
                        </div>
                      </div>
                    </div>
                    <FitRing score={92} size="sm" />
                  </div>

                  <p className="text-[14px] text-text-muted">
                    Matches your FastAPI &amp; PostgreSQL campus mess tracker and Python readiness
                    for 2027 B.Tech CSE grads.
                  </p>

                  <div className="flex flex-wrap gap-2">
                    <SkillChip name="Python" variant="matched" />
                    <SkillChip name="FastAPI" variant="matched" />
                    <SkillChip name="PostgreSQL" variant="matched" />
                    <SkillChip name="Docker" variant="missing" />
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3 text-[12px]">
                    <DeadlineBadge daysRemaining={2} formattedDate="3 Dec" />
                    <span className="font-medium text-accent">Sample match card</span>
                  </div>
                </CardContent>
              </Card>

              <div className="flex items-center justify-between gap-3 rounded-[12px] border border-border bg-surface px-5 py-4 opacity-95">
                <div className="flex min-w-0 items-center gap-3">
                  <CompanyAvatar company="NimblyAPI" size="sm" />
                  <div className="min-w-0">
                    <div className="truncate text-[14px] font-semibold">API Platform Intern</div>
                    <div className="truncate text-[12px] text-text-muted">
                      NimblyAPI · Hyderabad · <span className="tabular-mono">₹55,000/mo</span>
                    </div>
                  </div>
                </div>
                <div className="flex shrink-0 items-center gap-3">
                  <span className="tabular-mono hidden text-[12px] text-text-muted sm:inline">
                    Closes in 5d
                  </span>
                  <Badge variant="success" className="tabular-mono font-semibold">
                    88
                  </Badge>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* How it works */}
        <section id="how-it-works" className="mx-auto max-w-[1120px] px-4 py-16 sm:px-6">
          <div className="mb-10 max-w-xl">
            <h2 className="text-[30px] font-semibold leading-[1.2] tracking-[-0.02em]">
              How GetSwydd works
            </h2>
            <p className="mt-2 text-[16px] text-text-muted">
              Calm daily prioritization instead of fifty open job-board tabs.
            </p>
          </div>
          <div className="grid gap-6 md:grid-cols-3">
            <Card>
              <CardContent className="flex flex-col gap-2">
                <span className="tabular-mono text-[12px] font-semibold text-accent">01 / INGEST</span>
                <h3 className="text-[18px] font-semibold">Upload &amp; verify once</h3>
                <p className="text-[14px] text-text-muted">
                  Every extracted skill links to an exact line in your resume text — zero
                  hallucinated claims.
                </p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="flex flex-col gap-2">
                <span className="tabular-mono text-[12px] font-semibold text-accent">02 / MATCH</span>
                <h3 className="text-[18px] font-semibold">Daily ranked shortlist</h3>
                <p className="text-[14px] text-text-muted">
                  Official Indian and remote tech sources filtered by stipend, grad year, and stack
                  overlap.
                </p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="flex flex-col gap-2">
                <span className="tabular-mono text-[12px] font-semibold text-accent">03 / NOTIFY</span>
                <h3 className="text-[18px] font-semibold">Never miss a cutoff</h3>
                <p className="text-[14px] text-text-muted">
                  Morning IST digests and T-3 / T-1 deadline nudges for opportunities you saved.
                </p>
              </CardContent>
            </Card>
          </div>
        </section>

        {/* You Stay in Control (Privacy & Trust) */}
        <section id="privacy-control" className="border-y border-border bg-surface">
          <div className="mx-auto max-w-[1120px] px-4 py-16 sm:px-6">
            <div className="mb-10 max-w-2xl">
              <h2 className="text-[30px] font-semibold leading-[1.2] tracking-[-0.02em]">
                You stay in control
              </h2>
              <p className="mt-2 text-[16px] text-text-muted">
                Designed for students with minimal data collection and full transparency about AI
                processing.
              </p>
            </div>
            <div className="grid gap-6 md:grid-cols-3">
              <div className="rounded-[12px] border border-border bg-bg p-5">
                <Sparkles className="mb-3 h-5 w-5 text-accent" strokeWidth={1.75} />
                <h3 className="text-[16px] font-semibold">What we extract</h3>
                <p className="mt-1.5 text-[14px] text-text-muted">
                  Education, projects, experience, and evidence-verified skills. Contact details are
                  excluded from job-matching prompts.
                </p>
              </div>
              <div className="rounded-[12px] border border-border bg-bg p-5">
                <ShieldCheck className="mb-3 h-5 w-5 text-success" strokeWidth={1.75} />
                <h3 className="text-[16px] font-semibold">What we never store</h3>
                <p className="mt-1.5 text-[14px] text-text-muted">
                  Date of birth, age, gender, religion, caste, marital status, nationality, photo,
                  parents&apos; details, or government IDs.
                </p>
              </div>
              <div className="rounded-[12px] border border-border bg-bg p-5">
                <Lock className="mb-3 h-5 w-5 text-accent" strokeWidth={1.75} />
                <h3 className="text-[16px] font-semibold">Clear retention &amp; control</h3>
                <p className="mt-1.5 text-[14px] text-text-muted">
                  Unconfirmed resumes are planned to expire in 30 days and old matches in 90 days.
                  Self-serve JSON export and deletion controls are coming soon.
                </p>
              </div>
            </div>
          </div>
        </section>

        {/* FAQ */}
        <section id="faq" className="mx-auto max-w-[1120px] px-4 py-16 sm:px-6">
          <h2 className="mb-8 text-[30px] font-semibold leading-[1.2] tracking-[-0.02em]">
            Frequently asked questions
          </h2>
          <div className="grid gap-4 md:grid-cols-2">
            {FAQS.map((item) => (
              <Card key={item.q}>
                <CardContent className="flex flex-col gap-2">
                  <h3 className="text-[16px] font-semibold">{item.q}</h3>
                  <p className="text-[14px] text-text-muted">{item.a}</p>
                </CardContent>
              </Card>
            ))}
          </div>
        </section>
      </main>

      <footer className="border-t border-border bg-surface">
        <div className="mx-auto flex max-w-[1120px] flex-col items-start justify-between gap-4 px-4 py-8 text-[14px] text-text-muted sm:flex-row sm:items-center sm:px-6">
          <BrandWordmark size="sm" />
          <div className="flex flex-wrap items-center gap-6">
            <Link href="/privacy" className="hover:text-text">
              Privacy
            </Link>
            <Link href="/terms" className="hover:text-text">
              Terms
            </Link>
            <Link href="/login" className="hover:text-text">
              Log in
            </Link>
            <Link href="/signup" className="hover:text-text">
              Sign up
            </Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
