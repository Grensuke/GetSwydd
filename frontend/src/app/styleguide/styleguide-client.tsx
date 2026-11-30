"use client";

import { AlertTriangle, CheckCircle2, ExternalLink, RefreshCw, Upload } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { BrandWordmark } from "@/components/brand-wordmark";
import { CompanyAvatar } from "@/components/company-avatar";
import { DeadlineBadge } from "@/components/deadline-badge";
import { EmptyState } from "@/components/empty-state";
import { FitRing } from "@/components/fit-ring";
import { SkillChip } from "@/components/skill-chip";
import { ThemeToggle } from "@/components/theme-toggle";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";

const COLOR_SWATCHES = [
  { name: "bg", hexLight: "#FAFAFB", hexDark: "#0B0D14", className: "bg-bg" },
  { name: "surface", hexLight: "#FFFFFF", hexDark: "#12151F", className: "bg-surface" },
  { name: "surface-muted", hexLight: "#F3F4F8", hexDark: "#181C29", className: "bg-surface-muted" },
  { name: "accent", hexLight: "#4F46E5", hexDark: "#818CF8", className: "bg-accent" },
  { name: "accent-soft", hexLight: "#EEF0FF", hexDark: "#1C1F3D", className: "bg-accent-soft" },
  { name: "success", hexLight: "#059669", hexDark: "#34D399", className: "bg-success" },
  { name: "success-soft", hexLight: "#ECFDF5", hexDark: "#0F2922", className: "bg-success-soft" },
  { name: "warning", hexLight: "#D97706", hexDark: "#FBBF24", className: "bg-warning" },
  { name: "warning-soft", hexLight: "#FFFBEB", hexDark: "#2D220D", className: "bg-warning-soft" },
  { name: "danger", hexLight: "#E11D48", hexDark: "#FB7185", className: "bg-danger" },
  { name: "danger-soft", hexLight: "#FFF1F2", hexDark: "#2F141D", className: "bg-danger-soft" },
];

const TYPE_SCALE = [
  { px: 60, cls: "text-[60px] leading-[1.05] tracking-[-0.03em] font-semibold", sample: "60px Hero" },
  { px: 48, cls: "text-[48px] leading-[1.08] tracking-[-0.03em] font-semibold", sample: "Your next internship" },
  { px: 36, cls: "text-[36px] leading-[1.15] tracking-[-0.03em] font-semibold", sample: "Daily shortlist" },
  { px: 30, cls: "text-[30px] leading-[1.2] tracking-[-0.02em] font-semibold", sample: "Profile evidence" },
  { px: 24, cls: "text-[24px] leading-[1.25] tracking-[-0.02em] font-semibold", sample: "Backend Engineering Intern" },
  { px: 20, cls: "text-[20px] leading-[1.3] tracking-[-0.02em] font-semibold", sample: "Section heading" },
  { px: 18, cls: "text-[18px] leading-[1.4] tracking-[-0.01em] font-medium", sample: "Card title & subhead" },
  { px: 16, cls: "text-[16px] leading-[1.5]", sample: "Body text (16px) — clear, calm, and legible on phones." },
  { px: 14, cls: "text-[14px] leading-[1.5]", sample: "Secondary body & UI controls (14px)." },
  { px: 12, cls: "text-[12px] leading-[1.5]", sample: "Metadata, chips, and tabular counts (12px)." },
];

export function StyleguideClient() {
  const [inputValue, setInputValue] = useState("aarav.sharma@pesu.edu");

  return (
    <TooltipProvider>
      <div className="min-h-screen bg-bg text-text">
        <header className="sticky top-0 z-30 border-b border-border bg-surface">
          <div className="mx-auto flex h-[68px] max-w-[1120px] items-center justify-between gap-2 px-4 sm:gap-4 sm:px-6">
            <div className="flex min-w-0 items-center gap-2 sm:gap-3">
              <BrandWordmark />
              <Badge variant="accent" className="hidden sm:inline-flex">Styleguide</Badge>
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                onClick={() => toast.success("Profile saved — matching runs next at 06:00 IST.")}
              >
                Toast
              </Button>
              <ThemeToggle />
            </div>
          </div>
        </header>

        <main className="mx-auto flex max-w-[1120px] flex-col gap-10 px-4 py-8 sm:px-6 md:py-12">
          {/* Brand & Overview */}
          <section className="flex flex-col gap-3">
            <h1 className="text-[36px] font-semibold leading-[1.15] tracking-[-0.03em]">
              GetSwydd Design System
            </h1>
            <p className="max-w-2xl text-[16px] text-text-muted">
              OKLCH tokens, Geist typography, restyled Radix primitives, and product components verified in Light and Dark mode.
            </p>
          </section>

          {/* 1. Color Tokens */}
          <section className="flex flex-col gap-4">
            <h2 className="text-[20px] font-semibold tracking-[-0.02em]">Color Tokens</h2>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4">
              {COLOR_SWATCHES.map((swatch) => (
                <div
                  key={swatch.name}
                  className="flex flex-col gap-2 rounded-[12px] border border-border bg-surface p-3"
                >
                  <div className={`h-12 w-full rounded-[8px] border border-border ${swatch.className}`} />
                  <div className="text-[14px] font-medium">{swatch.name}</div>
                  <div className="tabular-mono text-[12px] text-text-muted">
                    L {swatch.hexLight} · D {swatch.hexDark}
                  </div>
                </div>
              ))}
            </div>
          </section>

          {/* 2. Typography Scale */}
          <section className="flex flex-col gap-4">
            <h2 className="text-[20px] font-semibold tracking-[-0.02em]">Type Scale (Geist Sans &amp; Mono)</h2>
            <Card>
              <CardContent className="flex flex-col gap-4 divide-y divide-border">
                {TYPE_SCALE.map((row) => (
                  <div key={row.px} className="flex flex-col gap-1 pt-4 first:pt-0 overflow-hidden">
                    <span className="tabular-mono text-[12px] text-text-muted">{row.px}px</span>
                    <div className={`${row.cls} truncate`}>{row.sample}</div>
                  </div>
                ))}
              </CardContent>
            </Card>
          </section>

          {/* 3. Buttons, Inputs & Badges */}
          <section className="grid gap-6 md:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>Buttons &amp; Interactive States</CardTitle>
                <CardDescription>Minimum 44px touch targets on primary controls.</CardDescription>
              </CardHeader>
              <CardContent className="flex flex-col gap-4">
                <div className="flex flex-wrap gap-3">
                  <Button variant="primary">Primary Action</Button>
                  <Button variant="outline">Outline</Button>
                  <Button variant="ghost">Ghost</Button>
                  <Button variant="danger">Delete Account</Button>
                </div>
                <div className="flex flex-wrap gap-3">
                  <Button disabled>Disabled</Button>
                  <Button variant="outline" size="sm">
                    <RefreshCw className="h-4 w-4" strokeWidth={1.75} />
                    Refresh
                  </Button>
                  <Dialog>
                    <DialogTrigger asChild>
                      <Button variant="outline" size="sm">Open Dialog</Button>
                    </DialogTrigger>
                    <DialogContent>
                      <DialogTitle>Confirm permanent deletion</DialogTitle>
                      <DialogDescription>
                        This removes your account, uploaded resumes, parsed profile, and match history immediately.
                      </DialogDescription>
                      <div className="mt-5 flex justify-end gap-2">
                        <Button variant="outline" size="sm">Cancel</Button>
                        <Button variant="danger" size="sm">Delete permanently</Button>
                      </div>
                    </DialogContent>
                  </Dialog>
                </div>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>Inputs &amp; Validation States</CardTitle>
                <CardDescription>Accessible focus rings, labels, and inline errors.</CardDescription>
              </CardHeader>
              <CardContent className="flex flex-col gap-4">
                <div className="flex flex-col gap-1.5">
                  <label htmlFor="sg-email" className="text-[14px] font-medium">
                    College Email
                  </label>
                  <Input
                    id="sg-email"
                    value={inputValue}
                    onChange={(e) => setInputValue(e.target.value)}
                  />
                </div>
                <div className="flex flex-col gap-1.5">
                  <label htmlFor="sg-err" className="text-[14px] font-medium">
                    Resume Upload Error State
                  </label>
                  <Input id="sg-err" hasError defaultValue="locked_resume.pdf" readOnly />
                  <p className="text-[12px] text-danger-text">
                    We couldn&apos;t read that PDF — it looks password-protected. Upload an unlocked PDF or DOCX under 5 MB.
                  </p>
                </div>
                <div className="flex flex-col gap-1.5">
                  <label htmlFor="sg-disabled" className="text-[14px] font-medium">
                    Disabled Input
                  </label>
                  <Input id="sg-disabled" disabled value="Disabled input" readOnly />
                </div>
              </CardContent>
            </Card>
          </section>

          {/* 4. Product Components & Semantic Badges */}
          <section className="flex flex-col gap-4">
            <h2 className="text-[20px] font-semibold tracking-[-0.02em]">
              Product Components &amp; Seeded Student Data
            </h2>
            <div className="grid gap-6 md:grid-cols-2">
              <Card>
                <CardHeader>
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex min-w-0 items-center gap-3">
                      <CompanyAvatar company="Razorpay" />
                      <div className="min-w-0">
                        <CardTitle className="truncate">
                          Backend Engineering Intern — Payments &amp; Distributed Systems
                        </CardTitle>
                        <CardDescription className="truncate">
                          Razorpay · Bengaluru (Hybrid) · <span className="tabular-mono">₹40,000/mo</span>
                        </CardDescription>
                      </div>
                    </div>
                    <FitRing score={92} size="sm" />
                  </div>
                </CardHeader>
                <CardContent className="flex flex-col gap-4">
                  <p className="text-[14px] text-text-muted">
                    Matches your FastAPI &amp; PostgreSQL campus mess tracker and Python internship readiness for 2027 grads.
                  </p>
                  <div className="flex flex-wrap gap-2">
                    <SkillChip name="Python" variant="matched" />
                    <SkillChip name="FastAPI" variant="matched" active />
                    <SkillChip name="Node.js" variant="inferred" />
                    <SkillChip name="Redis" variant="missing" />
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
                    <DeadlineBadge daysRemaining={2} formattedDate="2 Dec" />
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <Button variant="primary" size="sm">
                          Apply on Greenhouse
                          <ExternalLink className="h-3.5 w-3.5" strokeWidth={1.75} />
                        </Button>
                      </TooltipTrigger>
                      <TooltipContent>Opens official company board in a new tab</TooltipContent>
                    </Tooltip>
                  </div>
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle>Semantic Badges, Fit Rings &amp; Deadlines</CardTitle>
                  <CardDescription>Darker light-mode badge text meets WCAG AA (&ge; 4.84:1).</CardDescription>
                </CardHeader>
                <CardContent className="flex flex-col gap-5">
                  <div className="flex flex-wrap items-center gap-4">
                    <FitRing score={92} showLabel />
                    <FitRing score={64} showLabel />
                    <FitRing score={42} showLabel />
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <DeadlineBadge daysRemaining={0} formattedDate="Today" />
                    <DeadlineBadge daysRemaining={5} formattedDate="5 Dec" />
                    <DeadlineBadge daysRemaining={null} confidence="none" />
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Badge variant="success">
                      <CheckCircle2 className="h-3.5 w-3.5 text-success" strokeWidth={1.75} />
                      Confirmed profile
                    </Badge>
                    <Badge variant="warning">
                      <AlertTriangle className="h-3.5 w-3.5 text-warning" strokeWidth={1.75} />
                      Needs review
                    </Badge>
                    <Badge variant="danger">Parse failed</Badge>
                  </div>
                </CardContent>
              </Card>
            </div>
          </section>

          {/* 5. Loading, Empty, Error & Success States */}
          <section className="flex flex-col gap-4">
            <h2 className="text-[20px] font-semibold tracking-[-0.02em]">
              Loading, Empty, Error &amp; Success States
            </h2>
            <Tabs defaultValue="loading">
              <TabsList className="max-w-full flex-wrap">
                <TabsTrigger value="loading">Loading Skeleton</TabsTrigger>
                <TabsTrigger value="empty">Empty State</TabsTrigger>
                <TabsTrigger value="status">Error &amp; Success</TabsTrigger>
              </TabsList>
              <TabsContent value="loading">
                <Card>
                  <CardContent className="flex flex-col gap-3">
                    <div className="flex items-center gap-3">
                      <Skeleton className="h-10 w-10 rounded-[8px]" />
                      <div className="flex flex-1 flex-col gap-2">
                        <Skeleton className="h-4 w-48" />
                        <Skeleton className="h-3 w-32" />
                      </div>
                    </div>
                    <Skeleton className="h-12 w-full" />
                  </CardContent>
                </Card>
              </TabsContent>
              <TabsContent value="empty">
                <EmptyState
                  title="No saved opportunities yet"
                  description="Bookmark roles from today's shortlist so GetSwydd can nudge you before deadlines slip."
                  action={
                    <Button variant="outline" size="sm">
                      <Upload className="h-4 w-4" strokeWidth={1.75} />
                      Upload resume
                    </Button>
                  }
                />
              </TabsContent>
              <TabsContent value="status">
                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="rounded-[12px] border border-danger/30 bg-danger-soft p-4 text-[14px] text-danger-text">
                    <strong>Upload failed:</strong> File exceeds 5 MB limit. Compress your PDF and try again.
                  </div>
                  <div className="rounded-[12px] border border-success/30 bg-success-soft p-4 text-[14px] text-success-text">
                    <strong>Profile confirmed:</strong> Matching will prioritize 2027 backend &amp; full-stack internships.
                  </div>
                </div>
              </TabsContent>
            </Tabs>
          </section>
        </main>
      </div>
    </TooltipProvider>
  );
}
