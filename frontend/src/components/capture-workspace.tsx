"use client";

import {
  AlertCircle,
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  ExternalLink,
  FilePlus2,
  Info,
  Loader2,
  Lock,
  Sparkles,
} from "lucide-react";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import { toast } from "sonner";

import { SkillChip } from "@/components/skill-chip";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import {
  apiClient,
  extractApiError,
  type CaptureConfirmResponse,
  type CaptureDuplicateMatch,
  type CapturePreviewResponse,
} from "@/lib/api-client";

const MIN_TEXT_CHARS = 80;
const MAX_TEXT_CHARS = 15_000;

interface EditFormState {
  title: string;
  company: string;
  location: string;
  is_remote: boolean;
  opportunity_type: "internship" | "job";
  apply_url: string;
  deadline: string;
  compensation_period: "monthly" | "annual" | "hourly" | "unknown";
  currency: string;
  amount_min: string;
  amount_max: string;
  required_skills_csv: string;
  preferred_skills_csv: string;
  description_text: string;
  auto_save: boolean;
}

function toEditFormState(preview: CapturePreviewResponse): EditFormState {
  const isIntern = preview.opportunity_type === "internship";
  const lo = isIntern ? preview.stipend_min : preview.salary_min;
  const hi = isIntern ? preview.stipend_max : preview.salary_max;
  return {
    title: preview.title,
    company: preview.company,
    location: preview.location_raw || preview.location || "",
    is_remote: preview.is_remote,
    opportunity_type: preview.opportunity_type,
    apply_url: preview.apply_url || "",
    deadline: preview.deadline || "",
    compensation_period: preview.compensation_period,
    currency: preview.currency || "INR",
    amount_min: lo !== null && lo !== undefined ? String(lo) : "",
    amount_max: hi !== null && hi !== undefined ? String(hi) : "",
    required_skills_csv: (preview.required_skills ?? []).join(", "),
    preferred_skills_csv: (preview.preferred_skills ?? []).join(", "),
    description_text: preview.description_text,
    auto_save: true,
  };
}

function parseSkillsCsv(raw: string): string[] {
  const seen = new Set<string>();
  const items: string[] = [];
  for (const part of raw.split(",")) {
    const clean = part.trim();
    if (!clean) continue;
    const low = clean.toLowerCase();
    if (seen.has(low)) continue;
    seen.add(low);
    items.push(clean);
  }
  return items;
}

function parseOptionalInt(raw: string): number | null {
  const cleaned = raw.trim();
  if (!cleaned) return null;
  const parsed = Number.parseInt(cleaned, 10);
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : null;
}

export function CaptureWorkspace() {
  const [pastedText, setPastedText] = useState("");
  const [applyUrlInput, setApplyUrlInput] = useState("");
  const [previewLoading, setPreviewLoading] = useState(false);
  const [confirmLoading, setConfirmLoading] = useState(false);

  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [preview, setPreview] = useState<CapturePreviewResponse | null>(null);
  const [form, setForm] = useState<EditFormState | null>(null);
  const [duplicateBanner, setDuplicateBanner] = useState<CaptureDuplicateMatch | null>(null);
  const [savedResult, setSavedResult] = useState<CaptureConfirmResponse | null>(null);

  const charCount = pastedText.length;

  async function handlePreviewSubmit(e: FormEvent) {
    e.preventDefault();
    setErrorMessage(null);
    setDuplicateBanner(null);
    setSavedResult(null);

    if (pastedText.trim().length < MIN_TEXT_CHARS) {
      setErrorMessage(`Please paste at least ${MIN_TEXT_CHARS} characters of the posting text.`);
      return;
    }

    setPreviewLoading(true);
    const { data, error, response } = await apiClient.POST("/api/v1/captures/preview", {
      body: {
        pasted_text: pastedText,
        apply_url: applyUrlInput.trim() || null,
      },
    });
    setPreviewLoading(false);

    if (error || !response.ok || !data) {
      const parsed = extractApiError(error, response.status);
      setErrorMessage(parsed.message);
      return;
    }

    setPreview(data);
    setForm(toEditFormState(data));
    setDuplicateBanner(data.duplicate_match ?? null);
  }

  async function handleConfirmSubmit(e: FormEvent) {
    e.preventDefault();
    if (!form) return;
    setErrorMessage(null);

    const lo = parseOptionalInt(form.amount_min);
    const hi = parseOptionalInt(form.amount_max);
    const isIntern = form.opportunity_type === "internship";

    setConfirmLoading(true);
    const { data, error, response } = await apiClient.POST("/api/v1/captures", {
      body: {
        title: form.title.trim(),
        company: form.company.trim(),
        location: form.location.trim() || null,
        is_remote: form.is_remote,
        opportunity_type: form.opportunity_type,
        apply_url: form.apply_url.trim() || null,
        description_text: form.description_text.trim(),
        deadline: form.deadline.trim() || null,
        stipend_min: isIntern ? lo : null,
        stipend_max: isIntern ? hi : null,
        salary_min: !isIntern ? lo : null,
        salary_max: !isIntern ? hi : null,
        currency: lo !== null ? form.currency.trim() || "INR" : null,
        compensation_period: form.compensation_period,
        required_skills: parseSkillsCsv(form.required_skills_csv),
        preferred_skills: parseSkillsCsv(form.preferred_skills_csv),
        auto_save: form.auto_save,
      },
    });
    setConfirmLoading(false);

    if (error || !response.ok || !data) {
      const parsed = extractApiError(error, response.status);
      setErrorMessage(parsed.message);
      return;
    }

    setSavedResult(data);
    toast.success(data.message);
  }

  function handleReset() {
    setPastedText("");
    setApplyUrlInput("");
    setPreview(null);
    setForm(null);
    setDuplicateBanner(null);
    setSavedResult(null);
    setErrorMessage(null);
  }

  const parsedPreviewSkills = form ? parseSkillsCsv(form.required_skills_csv) : [];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="accent">
              <Lock className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
              <span>Private to you</span>
            </Badge>
            <Badge variant="neutral">Paste text capture</Badge>
          </div>
          <h1 className="mt-2 text-[24px] font-semibold tracking-[-0.02em] text-text sm:text-[30px]">
            Add an opening manually
          </h1>
          <p className="mt-1 text-[16px] text-text-muted">
            Paste job details from Unstop or a company careers page to match against your skills
            and track deadlines privately. GetSwydd never visits or scrapes the link you paste.
          </p>
        </div>

        <Button asChild variant="outline" className="min-h-[44px] shrink-0">
          <Link href="/dashboard">
            <ArrowLeft className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
            <span>Back to dashboard</span>
          </Link>
        </Button>
      </div>

      {/* Inline Error Banner */}
      {errorMessage ? (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-[12px] border border-danger/35 bg-danger-soft px-4 py-3 text-[14px] text-danger-text"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <span>{errorMessage}</span>
        </div>
      ) : null}

      {/* Non-leaking Duplicate Match Banner */}
      {duplicateBanner ? (
        <div
          role="status"
          data-testid="capture-duplicate-banner"
          className="flex flex-col gap-3 rounded-[12px] border border-accent/30 bg-accent-soft px-4 py-3 text-[14px] text-text sm:flex-row sm:items-center sm:justify-between"
        >
          <div className="flex items-start gap-2.5">
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-accent" strokeWidth={1.75} aria-hidden="true" />
            <div>
              <p className="font-medium">{duplicateBanner.message}</p>
              <p className="text-text-muted">
                {duplicateBanner.title} — {duplicateBanner.company}
              </p>
            </div>
          </div>
          <Button asChild variant="outline" size="sm" className="min-h-[44px] sm:min-h-[36px] shrink-0">
            <Link href={`/jobs/${duplicateBanner.job_id}`}>
              <span>Open existing role</span>
              <ArrowRight className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
            </Link>
          </Button>
        </div>
      ) : null}

      {/* Step 3: Confirmed Save Result */}
      {savedResult ? (
        <Card data-testid="capture-success-card">
          <CardHeader>
            <div className="flex items-center gap-2 text-success-text">
              <CheckCircle2 className="h-5 w-5" strokeWidth={1.75} aria-hidden="true" />
              <CardTitle className="text-[18px]">
                {savedResult.already_existed ? "Existing opening linked" : "Added to your workspace"}
              </CardTitle>
            </div>
            <CardDescription>{savedResult.message}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="rounded-[8px] border border-border bg-surface-muted p-4 text-[14px]">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold text-text">{savedResult.title}</span>
                <span className="text-text-muted">at {savedResult.company}</span>
                <Badge variant="neutral">{savedResult.source_label}</Badge>
              </div>
              <p className="mt-2 text-text-muted">
                {savedResult.already_existed
                  ? "We linked the matching role already in your feed instead of creating a duplicate."
                  : savedResult.matched_immediately
                    ? "Scored and ranked against your confirmed profile on your dashboard."
                    : savedResult.filter_rejection_message ||
                      "Saved privately. Confirm your profile or review saved openings anytime."}
              </p>
              {!savedResult.already_existed &&
              !savedResult.matched_immediately &&
              savedResult.filter_rejection_message &&
              savedResult.filter_rejection_action !== "none" ? (
                <div
                  data-testid="capture-filter-rejection-banner"
                  className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-[8px] border border-warning/35 bg-warning-soft px-3 py-2.5 text-[13px] text-warning-text"
                >
                  <span>
                    {savedResult.filter_rejection_action === "profile"
                      ? "Confirm your resume profile to unlock matching for this role:"
                      : "Want to see openings like this in your main feed?"}
                  </span>
                  <Link
                    href={savedResult.filter_rejection_action === "profile" ? "/profile" : "/settings"}
                    className="font-semibold underline hover:opacity-85"
                  >
                    {savedResult.filter_rejection_action === "profile"
                      ? "Confirm profile"
                      : "Update preferences"}
                  </Link>
                </div>
              ) : null}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <Button asChild variant="primary" className="min-h-[44px]">
                <Link href={`/jobs/${savedResult.job_id}`}>
                  <span>View opening details</span>
                  <ArrowRight className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                </Link>
              </Button>
              <Button asChild variant="outline" className="min-h-[44px]">
                <Link href="/matches">Browse pool listings</Link>
              </Button>
              <Button asChild variant="ghost" className="min-h-[44px]">
                <Link href="/dashboard">Dashboard</Link>
              </Button>
              <Button type="button" variant="ghost" onClick={handleReset} className="min-h-[44px]">
                Add another opening
              </Button>
            </div>
          </CardContent>
        </Card>
      ) : null}

      {/* Step 1: Paste Posting Text & Optional Link */}
      {!savedResult && (!preview || !form) ? (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-[18px]">
              <FilePlus2 className="h-5 w-5 text-accent" strokeWidth={1.75} aria-hidden="true" />
              <span>Step 1 · Paste job text</span>
            </CardTitle>
            <CardDescription>
              Copy the role description, skills, stipend, and deadline text from the listing. HTML
              tags and personal emails/phone numbers are stripped automatically.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={handlePreviewSubmit} className="space-y-4">
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <label htmlFor="capture-pasted-text" className="text-[14px] font-medium text-text">
                    Posting text <span className="text-danger-text">*</span>
                  </label>
                  <span className="tabular-mono text-[12px] text-text-muted">
                    {charCount.toLocaleString("en-IN")} / {MAX_TEXT_CHARS.toLocaleString("en-IN")} chars
                  </span>
                </div>
                <Textarea
                  id="capture-pasted-text"
                  rows={10}
                  maxLength={MAX_TEXT_CHARS}
                  required
                  placeholder="Role: Backend Engineering Intern&#10;Company: KaveriCloud&#10;Location: Bengaluru (Hybrid)&#10;Skills: Python, FastAPI, PostgreSQL&#10;Stipend: Rs 30,000/month&#10;Deadline: 2026-12-28"
                  value={pastedText}
                  onChange={(e) => setPastedText(e.target.value)}
                />
                <p className="text-[12px] text-text-muted">
                  Minimum {MIN_TEXT_CHARS} characters. Direct capture from Internshala, Naukri, or
                  LinkedIn job listings is blocked by GetSwydd&apos;s source policy.
                </p>
              </div>

              <div className="space-y-2">
                <label htmlFor="capture-apply-url" className="text-[14px] font-medium text-text">
                  Apply link <span className="text-text-muted font-normal">(optional)</span>
                </label>
                <Input
                  id="capture-apply-url"
                  type="url"
                  placeholder="https://unstop.com/internships/..."
                  value={applyUrlInput}
                  onChange={(e) => setApplyUrlInput(e.target.value)}
                />
                <p className="text-[12px] text-text-muted">
                  Stored privately for your own Apply button. Leave blank if you only have text.
                </p>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
                <Button type="submit" variant="primary" disabled={previewLoading} className="min-h-[44px]">
                  {previewLoading ? (
                    <Loader2 className="h-4 w-4 animate-spin" strokeWidth={1.75} aria-hidden="true" />
                  ) : (
                    <Sparkles className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  )}
                  <span>{previewLoading ? "Extracting fields..." : "Extract & preview fields"}</span>
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      ) : null}

      {/* Step 2: Review & Edit Extracted Fields */}
      {!savedResult && preview && form ? (
        <Card data-testid="capture-preview-form">
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <CardTitle className="text-[18px]">Step 2 · Review &amp; edit details</CardTitle>
                <Badge variant="neutral">{preview.source_label}</Badge>
                {preview.used_llm ? (
                  <Badge variant="accent">
                    <Sparkles className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
                    <span>AI pre-filled</span>
                  </Badge>
                ) : (
                  <Badge variant="neutral">Text parsed</Badge>
                )}
              </div>

              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => {
                  setPreview(null);
                  setForm(null);
                }}
                className="min-h-[44px] sm:min-h-[36px]"
              >
                <ArrowLeft className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                <span>Edit pasted text</span>
              </Button>
            </div>
            <CardDescription>
              Check the extracted fields below. Any deadline you confirm here enables deadline
              reminders in your GetSwydd inbox. Remaining saves today:{" "}
              <span className="tabular-mono font-medium text-text">
                {preview.captures_remaining_today}
              </span>
              .
            </CardDescription>
          </CardHeader>

          <CardContent className="space-y-5">
            {preview.llm_fallback_reason ? (
              <div
                role="status"
                className="flex items-start gap-2 rounded-[8px] border border-border bg-surface-muted px-3.5 py-2.5 text-[14px] text-text-muted"
              >
                <Info className="mt-0.5 h-4 w-4 shrink-0 text-accent" strokeWidth={1.75} aria-hidden="true" />
                <span>{preview.llm_fallback_reason}</span>
              </div>
            ) : null}

            <form onSubmit={handleConfirmSubmit} className="space-y-4">
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <label htmlFor="edit-title" className="text-[14px] font-medium text-text">
                    Role title <span className="text-danger-text">*</span>
                  </label>
                  <Input
                    id="edit-title"
                    required
                    value={form.title}
                    onChange={(e) => setForm({ ...form, title: e.target.value })}
                  />
                </div>

                <div className="space-y-1.5">
                  <label htmlFor="edit-company" className="text-[14px] font-medium text-text">
                    Company <span className="text-danger-text">*</span>
                  </label>
                  <Input
                    id="edit-company"
                    required
                    value={form.company}
                    onChange={(e) => setForm({ ...form, company: e.target.value })}
                  />
                </div>
              </div>

              <div className="grid gap-4 sm:grid-cols-3">
                <div className="space-y-1.5">
                  <label htmlFor="edit-location" className="text-[14px] font-medium text-text">
                    City / location
                  </label>
                  <Input
                    id="edit-location"
                    placeholder="Bengaluru"
                    value={form.location}
                    onChange={(e) => setForm({ ...form, location: e.target.value })}
                  />
                </div>

                <div className="space-y-1.5">
                  <label htmlFor="edit-opp-type" className="text-[14px] font-medium text-text">
                    Opportunity type
                  </label>
                  <select
                    id="edit-opp-type"
                    value={form.opportunity_type}
                    onChange={(e) =>
                      setForm({
                        ...form,
                        opportunity_type:
                          e.target.value === "job" ? "job" : "internship",
                      })
                    }
                    className="flex h-11 w-full rounded-[8px] border border-border bg-surface px-3 text-[14px] text-text focus-visible:border-accent"
                  >
                    <option value="internship">Internship</option>
                    <option value="job">Entry role</option>
                  </select>
                </div>

                <div className="space-y-1.5">
                  <label htmlFor="edit-deadline" className="text-[14px] font-medium text-text">
                    Application deadline
                  </label>
                  <Input
                    id="edit-deadline"
                    type="date"
                    value={form.deadline}
                    onChange={(e) => setForm({ ...form, deadline: e.target.value })}
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-6 py-1">
                <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 text-[14px] text-text">
                  <input
                    type="checkbox"
                    checked={form.is_remote}
                    onChange={(e) => setForm({ ...form, is_remote: e.target.checked })}
                    className="h-4 w-4 rounded border-border accent-accent"
                  />
                  <span>Remote OK</span>
                </label>

                <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 text-[14px] text-text">
                  <input
                    type="checkbox"
                    checked={form.auto_save}
                    onChange={(e) => setForm({ ...form, auto_save: e.target.checked })}
                    className="h-4 w-4 rounded border-border accent-accent"
                  />
                  <span>Also bookmark in Saved tracker</span>
                </label>
              </div>

              <div className="space-y-1.5">
                <label htmlFor="edit-apply-url" className="text-[14px] font-medium text-text">
                  Apply link <span className="text-text-muted font-normal">(optional)</span>
                </label>
                <div className="flex items-center gap-2">
                  <Input
                    id="edit-apply-url"
                    type="url"
                    placeholder="https://..."
                    value={form.apply_url}
                    onChange={(e) => setForm({ ...form, apply_url: e.target.value })}
                  />
                  {form.apply_url.trim().startsWith("http") ? (
                    <Button asChild variant="outline" size="sm" className="min-h-[44px] shrink-0">
                      <a href={form.apply_url.trim()} target="_blank" rel="noopener noreferrer">
                        <ExternalLink className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                        <span className="sr-only">Open link</span>
                      </a>
                    </Button>
                  ) : null}
                </div>
              </div>

              <div className="grid gap-4 sm:grid-cols-3">
                <div className="space-y-1.5">
                  <label htmlFor="edit-comp-period" className="text-[14px] font-medium text-text">
                    Pay period
                  </label>
                  <select
                    id="edit-comp-period"
                    value={form.compensation_period}
                    onChange={(e) =>
                      setForm({
                        ...form,
                        compensation_period: e.target.value as EditFormState["compensation_period"],
                      })
                    }
                    className="flex h-11 w-full rounded-[8px] border border-border bg-surface px-3 text-[14px] text-text focus-visible:border-accent"
                  >
                    <option value="monthly">Monthly stipend</option>
                    <option value="annual">Annual CTC</option>
                    <option value="hourly">Hourly</option>
                    <option value="unknown">Unstated</option>
                  </select>
                </div>

                <div className="space-y-1.5">
                  <label htmlFor="edit-comp-min" className="text-[14px] font-medium text-text">
                    Min ({form.currency || "INR"})
                  </label>
                  <Input
                    id="edit-comp-min"
                    type="number"
                    min={0}
                    placeholder="30000"
                    value={form.amount_min}
                    onChange={(e) => setForm({ ...form, amount_min: e.target.value })}
                  />
                </div>

                <div className="space-y-1.5">
                  <label htmlFor="edit-comp-max" className="text-[14px] font-medium text-text">
                    Max ({form.currency || "INR"})
                  </label>
                  <Input
                    id="edit-comp-max"
                    type="number"
                    min={0}
                    placeholder="45000"
                    value={form.amount_max}
                    onChange={(e) => setForm({ ...form, amount_max: e.target.value })}
                  />
                </div>
              </div>

              <div className="space-y-2">
                <label htmlFor="edit-skills" className="text-[14px] font-medium text-text">
                  Required skills (comma-separated)
                </label>
                <Input
                  id="edit-skills"
                  placeholder="Python, FastAPI, PostgreSQL"
                  value={form.required_skills_csv}
                  onChange={(e) => setForm({ ...form, required_skills_csv: e.target.value })}
                />
                {parsedPreviewSkills.length > 0 ? (
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {parsedPreviewSkills.map((sk) => (
                      <SkillChip key={sk} name={sk} variant="matched" />
                    ))}
                  </div>
                ) : null}
              </div>

              <div className="space-y-1.5">
                <label htmlFor="edit-description" className="text-[14px] font-medium text-text">
                  Plain-text description
                </label>
                <Textarea
                  id="edit-description"
                  rows={6}
                  required
                  maxLength={MAX_TEXT_CHARS}
                  value={form.description_text}
                  onChange={(e) => setForm({ ...form, description_text: e.target.value })}
                />
              </div>

              <div className="flex flex-wrap items-center gap-3 pt-2">
                <Button type="submit" variant="primary" disabled={confirmLoading} className="min-h-[44px]">
                  {confirmLoading ? (
                    <Loader2 className="h-4 w-4 animate-spin" strokeWidth={1.75} aria-hidden="true" />
                  ) : (
                    <CheckCircle2 className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  )}
                  <span>{confirmLoading ? "Saving..." : "Save & match opening"}</span>
                </Button>

                <Button type="button" variant="outline" onClick={handleReset} className="min-h-[44px]">
                  Start over
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
