"use client";

import { AlertTriangle, Lock, Plus, ShieldCheck, Trash2 } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import {
  apiClient,
  extractApiError,
  type ApplicationAnswersPublic,
  type CustomAnswerInput,
  type WorkAuthorization,
} from "@/lib/api-client";

interface EditableCustomAnswer extends CustomAnswerInput {
  localKey: string;
}

export function ApplicationAnswersCard() {
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  const [requiredConsentVersion, setRequiredConsentVersion] = useState("2026-12-15-v3");
  const [savedConsentVersion, setSavedConsentVersion] = useState<string | null>(null);
  const [consentAccepted, setConsentAccepted] = useState(false);
  const [undecipherableFields, setUndecipherableFields] = useState<string[]>([]);

  const [phone, setPhone] = useState("");
  const [mailingAddress, setMailingAddress] = useState("");
  const [city, setCity] = useState("");
  const [postalCode, setPostalCode] = useState("");
  const [workAuth, setWorkAuth] = useState<WorkAuthorization | "">("");
  const [workAuthNote, setWorkAuthNote] = useState("");
  const [noticeDays, setNoticeDays] = useState("");
  const [earliestJoinDate, setEarliestJoinDate] = useState("");
  const [willingRelocate, setWillingRelocate] = useState<"unset" | "yes" | "no">("unset");
  const [cgpa, setCgpa] = useState("");
  const [linkedinUrl, setLinkedinUrl] = useState("");
  const [githubUrl, setGithubUrl] = useState("");
  const [portfolioUrl, setPortfolioUrl] = useState("");
  const [customAnswers, setCustomAnswers] = useState<EditableCustomAnswer[]>([]);

  function hydrate(data: ApplicationAnswersPublic) {
    setRequiredConsentVersion(data.required_consent_version);
    setSavedConsentVersion(data.consent_version ?? null);
    setConsentAccepted(
      Boolean(data.configured && data.consent_version === data.required_consent_version),
    );
    setUndecipherableFields(data.undecipherable_fields ?? []);
    setPhone(data.phone ?? "");
    setMailingAddress(data.mailing_address ?? "");
    setCity(data.city ?? "");
    setPostalCode(data.postal_code ?? "");
    setWorkAuth(data.work_authorization ?? "");
    setWorkAuthNote(data.work_authorization_note ?? "");
    setNoticeDays(
      typeof data.notice_period_days === "number" ? String(data.notice_period_days) : "",
    );
    setEarliestJoinDate(data.earliest_join_date ?? "");
    setWillingRelocate(
      data.willing_to_relocate === true
        ? "yes"
        : data.willing_to_relocate === false
          ? "no"
          : "unset",
    );
    setCgpa(data.cgpa_scale_10 !== undefined && data.cgpa_scale_10 !== null ? String(data.cgpa_scale_10) : "");
    setLinkedinUrl(data.linkedin_url ?? "");
    setGithubUrl(data.github_url ?? "");
    setPortfolioUrl(data.portfolio_url ?? "");
    setCustomAnswers(
      (data.custom_answers ?? []).map((item) => ({
        id: item.id,
        localKey: item.id,
        question_label: item.question_label,
        answer_text: item.answer_text,
      })),
    );
  }

  useEffect(() => {
    let active = true;
    void apiClient.GET("/api/v1/apply-answers").then(({ data, error, response }) => {
      if (!active) return;
      setLoading(false);
      if (error || !response.ok || !data) {
        setLoadError(extractApiError(error, response.status).message);
        return;
      }
      setLoadError(null);
      hydrate(data);
    });
    return () => {
      active = false;
    };
  }, []);

  function handleAddCustomAnswer() {
    if (customAnswers.length >= 30) return;
    const key = `new-${Date.now()}-${customAnswers.length}`;
    setCustomAnswers((prev) => [
      ...prev,
      { localKey: key, id: null, question_label: "", answer_text: "" },
    ]);
  }

  function handleRemoveCustomAnswer(localKey: string) {
    setCustomAnswers((prev) => prev.filter((item) => item.localKey !== localKey));
  }

  function handleUpdateCustomAnswer(
    localKey: string,
    field: "question_label" | "answer_text",
    value: string,
  ) {
    setCustomAnswers((prev) =>
      prev.map((item) => (item.localKey === localKey ? { ...item, [field]: value } : item)),
    );
  }

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!consentAccepted) {
      setSaveError("Please tick the Apply Kit encryption & privacy consent checkbox before saving.");
      return;
    }

    const parsedNotice = noticeDays.trim() ? Number.parseInt(noticeDays.trim(), 10) : null;
    if (
      parsedNotice !== null &&
      (Number.isNaN(parsedNotice) || parsedNotice < 0 || parsedNotice > 365)
    ) {
      setSaveError("Notice period must be between 0 and 365 days.");
      return;
    }

    const parsedCgpa = cgpa.trim() ? Number.parseFloat(cgpa.trim()) : null;
    if (
      parsedCgpa !== null &&
      (Number.isNaN(parsedCgpa) || parsedCgpa < 0 || parsedCgpa > 10)
    ) {
      setSaveError("CGPA must be between 0.00 and 10.00.");
      return;
    }

    const filteredCustom: CustomAnswerInput[] = [];
    for (const item of customAnswers) {
      const q = item.question_label.trim();
      const a = item.answer_text.trim();
      if (!q && !a) continue;
      if (q.length < 2 || !a) {
        setSaveError("Each custom Q&A entry needs both a question prompt and an answer.");
        return;
      }
      filteredCustom.push({
        id: item.id ?? null,
        question_label: q,
        answer_text: a,
      });
    }

    setSaving(true);
    setSaveError(null);

    const { data, error, response } = await apiClient.PUT("/api/v1/apply-answers", {
      body: {
        consent_accepted: true,
        consent_version: requiredConsentVersion,
        phone: phone.trim() || null,
        mailing_address: mailingAddress.trim() || null,
        city: city.trim() || null,
        postal_code: postalCode.trim() || null,
        work_authorization: workAuth || null,
        work_authorization_note: workAuthNote.trim() || null,
        notice_period_days: parsedNotice,
        earliest_join_date: earliestJoinDate.trim() || null,
        willing_to_relocate:
          willingRelocate === "yes" ? true : willingRelocate === "no" ? false : null,
        cgpa_scale_10: parsedCgpa !== null ? parsedCgpa.toFixed(2) : null,
        linkedin_url: linkedinUrl.trim() || null,
        github_url: githubUrl.trim() || null,
        portfolio_url: portfolioUrl.trim() || null,
        custom_answers: filteredCustom,
      },
    });
    setSaving(false);

    if (error || !response.ok || !data) {
      setSaveError(extractApiError(error, response.status).message);
      return;
    }

    hydrate(data);
    toast.success("Application answers encrypted and saved.");
  }

  return (
    <Card id="application-answers">
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle as="h2" className="flex items-center gap-2 text-[20px]">
              <Lock className="h-5 w-5 text-accent" strokeWidth={1.75} aria-hidden="true" />
              <span>Reusable Apply Kit answers</span>
            </CardTitle>
            <CardDescription className="mt-1">
              Store logistics and reusable answers for fast copy-paste in each job&apos;s Apply Kit.
              Phone, mailing address, and custom Q&amp;A templates are encrypted at rest and never
              sent to any AI or embedding model.
            </CardDescription>
          </div>
          <Badge variant={savedConsentVersion === requiredConsentVersion ? "success" : "neutral"}>
            {savedConsentVersion ? `Saved (${savedConsentVersion})` : "Not configured"}
          </Badge>
        </div>
      </CardHeader>
      <CardContent>
        {loading ? (
          <div className="space-y-3" aria-label="Loading application answers">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-20 w-full" />
            <Skeleton className="h-10 w-2/3" />
          </div>
        ) : loadError ? (
          <div className="rounded-[10px] border border-danger/30 bg-danger-soft p-3 text-[14px] text-danger-text">
            {loadError}
          </div>
        ) : (
          <form onSubmit={handleSave} className="space-y-5">
            {undecipherableFields.length > 0 ? (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-[10px] border border-warning/30 bg-warning-soft p-3 text-[14px] text-warning-text"
              >
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                <span>
                  Some previously encrypted fields ({undecipherableFields.join(", ")}) could not be
                  decrypted with the active key. Re-enter and save them below to restore access.
                </span>
              </div>
            ) : null}

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label htmlFor="apply-phone" className="block text-[14px] font-medium text-text">
                  Phone number <span className="text-[12px] text-text-muted">(Encrypted)</span>
                </label>
                <Input
                  id="apply-phone"
                  type="tel"
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  placeholder="+91 98765 43210"
                  maxLength={32}
                  className="mt-1"
                />
              </div>

              <div>
                <label htmlFor="apply-cgpa" className="block text-[14px] font-medium text-text">
                  Verified CGPA (/10)
                </label>
                <Input
                  id="apply-cgpa"
                  type="number"
                  step="0.01"
                  min="0"
                  max="10"
                  value={cgpa}
                  onChange={(e) => setCgpa(e.target.value)}
                  placeholder="8.65"
                  className="mt-1"
                />
              </div>

              <div className="sm:col-span-2">
                <label htmlFor="apply-address" className="block text-[14px] font-medium text-text">
                  Mailing address <span className="text-[12px] text-text-muted">(Encrypted)</span>
                </label>
                <textarea
                  id="apply-address"
                  rows={2}
                  value={mailingAddress}
                  onChange={(e) => setMailingAddress(e.target.value)}
                  maxLength={500}
                  placeholder="Hostel / street address used on application forms"
                  className="mt-1 w-full rounded-[8px] border border-border bg-bg px-3 py-2 text-[14px] text-text placeholder:text-text-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                />
              </div>

              <div>
                <label htmlFor="apply-city" className="block text-[14px] font-medium text-text">
                  Current city
                </label>
                <Input
                  id="apply-city"
                  value={city}
                  onChange={(e) => setCity(e.target.value)}
                  placeholder="Bengaluru"
                  maxLength={120}
                  className="mt-1"
                />
              </div>

              <div>
                <label htmlFor="apply-postal" className="block text-[14px] font-medium text-text">
                  Postal / PIN code
                </label>
                <Input
                  id="apply-postal"
                  value={postalCode}
                  onChange={(e) => setPostalCode(e.target.value)}
                  placeholder="560001"
                  maxLength={16}
                  className="mt-1"
                />
              </div>

              <div>
                <label htmlFor="apply-work-auth" className="block text-[14px] font-medium text-text">
                  Work authorization
                </label>
                <select
                  id="apply-work-auth"
                  value={workAuth}
                  onChange={(e) => setWorkAuth(e.target.value as WorkAuthorization | "")}
                  className="mt-1 flex min-h-[44px] w-full rounded-[8px] border border-border bg-bg px-3 py-2 text-[14px] text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  <option value="">Select authorization status</option>
                  <option value="india_authorized">Authorized in India (no sponsorship)</option>
                  <option value="requires_sponsorship">Requires sponsorship</option>
                  <option value="other_note">Other (specify note)</option>
                </select>
              </div>

              <div>
                <label htmlFor="apply-work-note" className="block text-[14px] font-medium text-text">
                  Authorization note (optional)
                </label>
                <Input
                  id="apply-work-note"
                  value={workAuthNote}
                  onChange={(e) => setWorkAuthNote(e.target.value)}
                  placeholder="Available for 6-month onsite internship"
                  maxLength={200}
                  className="mt-1"
                />
              </div>

              <div>
                <label htmlFor="apply-notice" className="block text-[14px] font-medium text-text">
                  Notice period (days)
                </label>
                <Input
                  id="apply-notice"
                  type="number"
                  min="0"
                  max="365"
                  value={noticeDays}
                  onChange={(e) => setNoticeDays(e.target.value)}
                  placeholder="0"
                  className="mt-1"
                />
              </div>

              <div>
                <label htmlFor="apply-join-date" className="block text-[14px] font-medium text-text">
                  Earliest joining date
                </label>
                <Input
                  id="apply-join-date"
                  type="date"
                  value={earliestJoinDate}
                  onChange={(e) => setEarliestJoinDate(e.target.value)}
                  className="mt-1"
                />
              </div>

              <div>
                <label htmlFor="apply-relocate" className="block text-[14px] font-medium text-text">
                  Willing to relocate
                </label>
                <select
                  id="apply-relocate"
                  value={willingRelocate}
                  onChange={(e) => setWillingRelocate(e.target.value as "unset" | "yes" | "no")}
                  className="mt-1 flex min-h-[44px] w-full rounded-[8px] border border-border bg-bg px-3 py-2 text-[14px] text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  <option value="unset">Not specified</option>
                  <option value="yes">Yes</option>
                  <option value="no">No</option>
                </select>
              </div>

              <div>
                <label htmlFor="apply-linkedin" className="block text-[14px] font-medium text-text">
                  LinkedIn URL
                </label>
                <Input
                  id="apply-linkedin"
                  type="url"
                  value={linkedinUrl}
                  onChange={(e) => setLinkedinUrl(e.target.value)}
                  placeholder="https://www.linkedin.com/in/your-handle"
                  maxLength={300}
                  className="mt-1"
                />
              </div>

              <div>
                <label htmlFor="apply-github" className="block text-[14px] font-medium text-text">
                  GitHub URL
                </label>
                <Input
                  id="apply-github"
                  type="url"
                  value={githubUrl}
                  onChange={(e) => setGithubUrl(e.target.value)}
                  placeholder="https://github.com/your-handle"
                  maxLength={300}
                  className="mt-1"
                />
              </div>

              <div>
                <label htmlFor="apply-portfolio" className="block text-[14px] font-medium text-text">
                  Portfolio URL
                </label>
                <Input
                  id="apply-portfolio"
                  type="url"
                  value={portfolioUrl}
                  onChange={(e) => setPortfolioUrl(e.target.value)}
                  placeholder="https://your-site.dev"
                  maxLength={300}
                  className="mt-1"
                />
              </div>
            </div>

            <div className="space-y-3 border-t border-border pt-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-[16px] font-semibold text-text">
                    Reusable custom Q&amp;A templates
                  </h3>
                  <p className="text-[12px] text-text-muted">
                    Encrypted at rest and never sent to any LLM or embedding model.
                  </p>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={handleAddCustomAnswer}
                  disabled={customAnswers.length >= 30}
                  className="min-h-[44px]"
                >
                  <Plus className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  <span>Add Q&amp;A ({customAnswers.length}/30)</span>
                </Button>
              </div>

              {customAnswers.map((item, idx) => (
                <div
                  key={item.localKey}
                  className="space-y-2 rounded-[10px] border border-border bg-bg p-3"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex-1">
                      <label
                        htmlFor={`qa-q-${item.localKey}`}
                        className="block text-[12px] font-medium text-text-muted"
                      >
                        Question {idx + 1}
                      </label>
                      <Input
                        id={`qa-q-${item.localKey}`}
                        value={item.question_label}
                        onChange={(e) =>
                          handleUpdateCustomAnswer(item.localKey, "question_label", e.target.value)
                        }
                        placeholder="e.g., Describe a backend project you built"
                        maxLength={200}
                        className="mt-1"
                      />
                    </div>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      aria-label={`Remove custom Q&A ${idx + 1}`}
                      onClick={() => handleRemoveCustomAnswer(item.localKey)}
                      className="mt-5 min-h-[44px] min-w-[44px] text-danger-text"
                    >
                      <Trash2 className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                    </Button>
                  </div>
                  <div>
                    <label
                      htmlFor={`qa-a-${item.localKey}`}
                      className="block text-[12px] font-medium text-text-muted"
                    >
                      Reusable answer {idx + 1}
                    </label>
                    <textarea
                      id={`qa-a-${item.localKey}`}
                      rows={2}
                      value={item.answer_text}
                      onChange={(e) =>
                        handleUpdateCustomAnswer(item.localKey, "answer_text", e.target.value)
                      }
                      placeholder="Your saved plain-text response"
                      maxLength={2000}
                      className="mt-1 w-full rounded-[8px] border border-border bg-surface px-3 py-2 text-[14px] text-text placeholder:text-text-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    />
                  </div>
                </div>
              ))}
            </div>

            <div className="rounded-[10px] border border-border bg-bg p-3.5">
              <div className="flex items-start gap-3">
                <Checkbox
                  id="apply-answers-consent"
                  checked={consentAccepted}
                  onCheckedChange={(checked) => setConsentAccepted(checked === true)}
                  aria-describedby="apply-answers-consent-text"
                  className="mt-0.5"
                />
                <label
                  id="apply-answers-consent-text"
                  htmlFor="apply-answers-consent"
                  className="cursor-pointer text-[12px] leading-[1.5] text-text-muted"
                >
                  I confirm these application details are accurate ({requiredConsentVersion}). Phone,
                  mailing address, and custom Q&amp;A entries are encrypted at rest, excluded from
                  matching and AI prompts, and revealed only for my Apply Kit checklists or export.
                </label>
              </div>
            </div>

            {saveError ? (
              <div
                role="alert"
                className="rounded-[8px] border border-danger/30 bg-danger-soft px-3 py-2 text-[14px] text-danger-text"
              >
                {saveError}
              </div>
            ) : null}

            <div className="flex flex-wrap items-center justify-end gap-3">
              <Button type="submit" disabled={saving} className="min-h-[44px]">
                <ShieldCheck className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                <span>{saving ? "Encrypting & saving..." : "Save Apply Kit answers"}</span>
              </Button>
            </div>
          </form>
        )}
      </CardContent>
    </Card>
  );
}
