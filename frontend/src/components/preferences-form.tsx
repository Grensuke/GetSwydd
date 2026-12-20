"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { AlertCircle, Bell, Briefcase, MapPin, Plus, Save, X } from "lucide-react";
import { useState } from "react";
import { useForm, useWatch, type Resolver } from "react-hook-form";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { UnsavedChangesDialog } from "@/components/unsaved-changes-dialog";
import {
  apiClient,
  extractApiError,
  type PreferencesPublic,
  type PreferencesUpdate,
} from "@/lib/api-client";
import {
  CANONICAL_INDIAN_CITIES,
  isRemoteKeyword,
  preferencesFormSchema,
  REMINDER_DAY_OPTIONS,
  SUGGESTED_ROLES,
  type PreferencesFormValues,
} from "@/lib/schemas/preferences";
import { useUnsavedChangesGuard } from "@/lib/use-unsaved-changes";
import { cn } from "@/lib/utils";

function toFormValues(
  prefs: PreferencesPublic | null,
  defaultGradYear?: number | null,
): PreferencesFormValues {
  return {
    opportunity_types: prefs?.opportunity_types ?? ["internship", "job"],
    desired_roles: [...(prefs?.desired_roles ?? [])],
    locations: [...(prefs?.locations ?? [])],
    remote_ok: prefs?.remote_ok ?? true,
    min_stipend_inr:
      prefs?.min_stipend_inr !== null && prefs?.min_stipend_inr !== undefined
        ? String(prefs.min_stipend_inr)
        : "",
    min_salary_inr:
      prefs?.min_salary_inr !== null && prefs?.min_salary_inr !== undefined
        ? String(prefs.min_salary_inr)
        : "",
    graduation_year:
      prefs?.graduation_year !== null && prefs?.graduation_year !== undefined
        ? String(prefs.graduation_year)
        : defaultGradYear
          ? String(defaultGradYear)
          : "",
    notification_channels: prefs?.notification_channels ?? ["inapp", "email"],
    digest_time_local: prefs?.digest_time_local ?? "08:00",
    deadline_reminder_days: [...(prefs?.deadline_reminder_days ?? [3, 1])],
    quiet_hours_start: prefs?.quiet_hours_start ?? "",
    quiet_hours_end: prefs?.quiet_hours_end ?? "",
  };
}

export function PreferencesForm({
  initialPreferences,
  timezone = "Asia/Kolkata",
  suggestedGradYear = null,
  enableUnsavedGuard = false,
  submitLabel,
  onSaved,
}: {
  initialPreferences: PreferencesPublic | null;
  timezone?: string;
  suggestedGradYear?: number | null;
  enableUnsavedGuard?: boolean;
  submitLabel?: string;
  onSaved?: (updated: PreferencesPublic) => void;
}) {
  const t = useTranslations("settings");
  const tCommon = useTranslations("common");
  const effectiveSubmitLabel = submitLabel ?? t("prefsSaveBtn");
  const [roleDraft, setRoleDraft] = useState("");
  const [cityDraft, setCityDraft] = useState("");
  const [cityWarning, setCityWarning] = useState<string | null>(null);
  const [serverError, setServerError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const form = useForm<PreferencesFormValues>({
    resolver: zodResolver(preferencesFormSchema) as unknown as Resolver<PreferencesFormValues>,
    defaultValues: toFormValues(initialPreferences, suggestedGradYear),
  });

  const unsavedGuard = useUnsavedChangesGuard(enableUnsavedGuard && form.formState.isDirty);

  const oppTypes = useWatch({ control: form.control, name: "opportunity_types" });
  const desiredRoles = useWatch({ control: form.control, name: "desired_roles" });
  const locations = useWatch({ control: form.control, name: "locations" });
  const remoteOk = useWatch({ control: form.control, name: "remote_ok" });
  const channels = useWatch({ control: form.control, name: "notification_channels" });
  const reminderDays = useWatch({ control: form.control, name: "deadline_reminder_days" });

  function toggleOppType(kind: "internship" | "job") {
    const exists = oppTypes.includes(kind);
    const next = exists ? oppTypes.filter((t) => t !== kind) : [...oppTypes, kind];
    form.setValue("opportunity_types", next, { shouldDirty: true, shouldValidate: true });
  }

  function addRole(raw: string) {
    const clean = raw.trim();
    if (!clean) return;
    if (desiredRoles.some((r) => r.toLowerCase() === clean.toLowerCase())) {
      setRoleDraft("");
      return;
    }
    if (desiredRoles.length >= 15) return;
    form.setValue("desired_roles", [...desiredRoles, clean], { shouldDirty: true });
    setRoleDraft("");
  }

  function addCity(raw: string) {
    const clean = raw.trim();
    if (!clean) return;
    if (isRemoteKeyword(clean)) {
      setCityWarning(t("prefsCityRemoteWarn"));
      return;
    }
    setCityWarning(null);
    if (locations.some((c) => c.toLowerCase() === clean.toLowerCase())) {
      setCityDraft("");
      return;
    }
    if (locations.length >= 15) return;
    form.setValue("locations", [...locations, clean], {
      shouldDirty: true,
      shouldValidate: true,
    });
    setCityDraft("");
  }

  function toggleChannel(channel: "inapp" | "email") {
    const next = channels.includes(channel)
      ? channels.filter((c) => c !== channel)
      : [...channels, channel];
    form.setValue("notification_channels", next, { shouldDirty: true });
  }

  function toggleReminderDay(day: number) {
    const next = reminderDays.includes(day)
      ? reminderDays.filter((d) => d !== day)
      : [...reminderDays, day].sort((a, b) => b - a);
    form.setValue("deadline_reminder_days", next, { shouldDirty: true });
  }

  async function onSubmit(values: PreferencesFormValues) {
    setSaving(true);
    setServerError(null);
    setCityWarning(null);

    const payload: PreferencesUpdate = {
      opportunity_types: values.opportunity_types,
      desired_roles: values.desired_roles,
      locations: values.locations,
      remote_ok: values.remote_ok,
      min_stipend_inr: values.min_stipend_inr.trim()
        ? Number.parseInt(values.min_stipend_inr.trim(), 10)
        : null,
      min_salary_inr: values.min_salary_inr.trim()
        ? Number.parseInt(values.min_salary_inr.trim(), 10)
        : null,
      graduation_year: values.graduation_year.trim()
        ? Number.parseInt(values.graduation_year.trim(), 10)
        : null,
      notification_channels: values.notification_channels,
      digest_time_local: values.digest_time_local,
      deadline_reminder_days: values.deadline_reminder_days,
      quiet_hours_start: values.quiet_hours_start.trim() || null,
      quiet_hours_end: values.quiet_hours_end.trim() || null,
    };

    const { data, error, response } = await apiClient.PUT("/api/v1/preferences", { body: payload });
    setSaving(false);

    if (error || !response.ok || !data) {
      const parsed = extractApiError(error, response.status);
      setServerError(parsed.message);
      toast.error(parsed.message);
      return;
    }

    form.reset(toFormValues(data));
    toast.success(t("prefsSavedToast"));
    onSaved?.(data);
  }

  return (
    <>
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle as="h2" className="flex items-center gap-2 text-[18px]">
                <Briefcase className="h-5 w-5 text-accent" strokeWidth={1.75} />
                {t("prefsCardTitle")}
              </CardTitle>
              <CardDescription className="mt-1">{t("prefsCardDesc")}</CardDescription>
            </div>
            {form.formState.isDirty ? <Badge variant="accent">{t("prefsUnsavedBadge")}</Badge> : null}
          </div>
        </CardHeader>

        <CardContent>
          <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-6">
            {/* Opportunity types */}
            <div className="space-y-2">
              <p className="text-[14px] font-medium text-text">{t("prefsOppTypes")}</p>
              <div className="flex flex-wrap gap-2">
                {(["internship", "job"] as const).map((kind) => {
                  const selected = oppTypes.includes(kind);
                  return (
                    <button
                      key={kind}
                      type="button"
                      aria-pressed={selected}
                      onClick={() => toggleOppType(kind)}
                      className={cn(
                        "inline-flex min-h-[44px] items-center rounded-[8px] border px-4 text-[14px] font-medium transition-colors cursor-pointer",
                        selected
                          ? "border-accent bg-accent-soft text-accent"
                          : "border-border bg-surface text-text-muted hover:text-text",
                      )}
                    >
                      {kind === "internship" ? t("prefsInternships") : t("prefsFullTime")}
                    </button>
                  );
                })}
              </div>
              {form.formState.errors.opportunity_types?.message ? (
                <p className="text-[12px] text-danger-text">
                  {form.formState.errors.opportunity_types.message}
                </p>
              ) : null}
            </div>

            {/* Desired Roles */}
            <div className="space-y-2.5">
              <label htmlFor="pref-role-input" className="block text-[14px] font-medium text-text">
                {t("prefsTargetRoles", { count: desiredRoles.length })}
              </label>
              <div className="flex gap-2">
                <Input
                  id="pref-role-input"
                  value={roleDraft}
                  placeholder={t("prefsRolePlaceholder")}
                  onChange={(e) => setRoleDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      addRole(roleDraft);
                    }
                  }}
                />
                <Button type="button" variant="outline" onClick={() => addRole(roleDraft)} className="min-h-[44px]">
                  <Plus className="h-4 w-4" strokeWidth={1.75} />
                  {t("prefsAddBtn")}
                </Button>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {SUGGESTED_ROLES.map((role) => {
                  const added = desiredRoles.some((r) => r.toLowerCase() === role.toLowerCase());
                  if (added) return null;
                  return (
                    <button
                      key={role}
                      type="button"
                      lang="en"
                      onClick={() => addRole(role)}
                      className="rounded-full border border-border bg-surface-muted px-2.5 py-1 text-[12px] text-text-muted hover:border-accent hover:text-text cursor-pointer"
                    >
                      + {role}
                    </button>
                  );
                })}
              </div>
              {desiredRoles.length > 0 ? (
                <div className="flex flex-wrap gap-2">
                  {desiredRoles.map((role) => (
                    <span
                      key={role}
                      lang="en"
                      className="inline-flex items-center gap-1.5 rounded-full border border-accent/20 bg-accent-soft px-3 py-1 text-[12px] font-medium text-accent"
                    >
                      {role}
                      <button
                        type="button"
                        aria-label={t("prefsRemoveRoleAria", { role })}
                        onClick={() =>
                          form.setValue(
                            "desired_roles",
                            desiredRoles.filter((r) => r !== role),
                            { shouldDirty: true },
                          )
                        }
                        className="rounded-full hover:bg-accent/15 cursor-pointer"
                      >
                        <X className="h-3 w-3" strokeWidth={1.75} />
                      </button>
                    </span>
                  ))}
                </div>
              ) : null}
            </div>

            {/* Locations + Open to remote */}
            <div className="space-y-3 border-t border-border pt-5">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <label
                  htmlFor="pref-city-input"
                  className="flex items-center gap-1.5 text-[14px] font-medium text-text"
                >
                  <MapPin className="h-4 w-4 text-accent" strokeWidth={1.75} />
                  {t("prefsCities", { count: locations.length })}
                </label>

                <button
                  type="button"
                  role="switch"
                  aria-checked={remoteOk}
                  onClick={() => form.setValue("remote_ok", !remoteOk, { shouldDirty: true })}
                  className={cn(
                    "inline-flex min-h-[44px] items-center gap-2 rounded-[8px] border px-3.5 text-[13px] font-medium transition-colors cursor-pointer",
                    remoteOk
                      ? "border-success/30 bg-success-soft text-success-text"
                      : "border-border bg-surface-muted text-text-muted",
                  )}
                >
                  <span>
                    {t("prefsRemoteSwitch", { answer: remoteOk ? t("prefsYes") : t("prefsNo") })}
                  </span>
                </button>
              </div>

              <div className="flex gap-2">
                <Input
                  id="pref-city-input"
                  value={cityDraft}
                  placeholder={t("prefsCityPlaceholder")}
                  onChange={(e) => {
                    setCityDraft(e.target.value);
                    if (cityWarning) setCityWarning(null);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      addCity(cityDraft);
                    }
                  }}
                />
                <Button type="button" variant="outline" onClick={() => addCity(cityDraft)} className="min-h-[44px]">
                  <Plus className="h-4 w-4" strokeWidth={1.75} />
                  {t("prefsAddBtn")}
                </Button>
              </div>

              {cityWarning ? (
                <p role="alert" className="text-[12px] text-warning-text">
                  {cityWarning}
                </p>
              ) : null}

              <div className="flex flex-wrap gap-1.5">
                {CANONICAL_INDIAN_CITIES.slice(0, 8).map((city) => {
                  const selected = locations.some((c) => c.toLowerCase() === city.toLowerCase());
                  if (selected) return null;
                  return (
                    <button
                      key={city}
                      type="button"
                      lang="en"
                      onClick={() => addCity(city)}
                      className="rounded-full border border-border bg-surface-muted px-2.5 py-1 text-[12px] text-text-muted hover:border-accent hover:text-text cursor-pointer"
                    >
                      + {city}
                    </button>
                  );
                })}
              </div>

              {locations.length > 0 ? (
                <div className="flex flex-wrap gap-2">
                  {locations.map((city) => (
                    <span
                      key={city}
                      lang="en"
                      className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface-muted px-3 py-1 text-[12px] font-medium text-text"
                    >
                      {city}
                      <button
                        type="button"
                        aria-label={t("prefsRemoveCityAria", { city })}
                        onClick={() =>
                          form.setValue(
                            "locations",
                            locations.filter((c) => c !== city),
                            { shouldDirty: true },
                          )
                        }
                        className="rounded-full hover:bg-border/50 cursor-pointer"
                      >
                        <X className="h-3 w-3" strokeWidth={1.75} />
                      </button>
                    </span>
                  ))}
                </div>
              ) : null}
            </div>

            {/* Compensation & Graduation Year */}
            <div className="grid items-end gap-4 border-t border-border pt-5 sm:grid-cols-3">
              <div className="space-y-1.5">
                <label htmlFor="pref-min-stipend" className="block text-[14px] font-medium text-text">
                  {t("prefsMinStipend")}
                </label>
                <Input
                  id="pref-min-stipend"
                  inputMode="numeric"
                  placeholder="e.g. 20000"
                  hasError={Boolean(form.formState.errors.min_stipend_inr)}
                  {...form.register("min_stipend_inr")}
                />
                {form.formState.errors.min_stipend_inr?.message ? (
                  <p className="text-[12px] text-danger-text">
                    {form.formState.errors.min_stipend_inr.message}
                  </p>
                ) : null}
              </div>

              <div className="space-y-1.5">
                <label htmlFor="pref-min-salary" className="block text-[14px] font-medium text-text">
                  {t("prefsMinSalary")}
                </label>
                <Input
                  id="pref-min-salary"
                  inputMode="numeric"
                  placeholder="e.g. 800000"
                  hasError={Boolean(form.formState.errors.min_salary_inr)}
                  {...form.register("min_salary_inr")}
                />
                {form.formState.errors.min_salary_inr?.message ? (
                  <p className="text-[12px] text-danger-text">
                    {form.formState.errors.min_salary_inr.message}
                  </p>
                ) : null}
              </div>

              <div className="space-y-1.5">
                <label htmlFor="pref-grad-year" className="block text-[14px] font-medium text-text">
                  {t("prefsGradYear")}
                </label>
                <Input
                  id="pref-grad-year"
                  inputMode="numeric"
                  placeholder="e.g. 2027"
                  hasError={Boolean(form.formState.errors.graduation_year)}
                  {...form.register("graduation_year")}
                />
                {form.formState.errors.graduation_year?.message ? (
                  <p className="text-[12px] text-danger-text">
                    {form.formState.errors.graduation_year.message}
                  </p>
                ) : null}
              </div>
            </div>

            {/* Notifications & Digest Timing */}
            <div className="space-y-4 border-t border-border pt-5">
              <div className="flex items-center gap-2">
                <Bell className="h-4 w-4 text-accent" strokeWidth={1.75} />
                <h3 className="text-[15px] font-semibold text-text">
                  {t("prefsAlertsHeading")}
                </h3>
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-2">
                  <p className="text-[13px] font-medium text-text">{t("prefsChannels")}</p>
                  <div className="flex flex-wrap gap-2">
                    {(["inapp", "email"] as const).map((ch) => {
                      const active = channels.includes(ch);
                      return (
                        <button
                          key={ch}
                          type="button"
                          aria-pressed={active}
                          onClick={() => toggleChannel(ch)}
                          className={cn(
                            "inline-flex min-h-[44px] shrink-0 whitespace-nowrap items-center rounded-[8px] border px-3.5 text-[13px] font-medium cursor-pointer",
                            active
                              ? "border-accent bg-accent-soft text-accent"
                              : "border-border bg-surface text-text-muted",
                          )}
                        >
                          {ch === "inapp" ? t("prefsInapp") : t("prefsEmailDigest")}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="space-y-1.5">
                  <label htmlFor="pref-digest-time" className="block text-[13px] font-medium text-text">
                    {t("prefsDigestTime", { tz: timezone })}
                  </label>
                  <Input
                    id="pref-digest-time"
                    type="time"
                    hasError={Boolean(form.formState.errors.digest_time_local)}
                    {...form.register("digest_time_local")}
                  />
                </div>
              </div>

              <div className="space-y-2">
                <p className="text-[13px] font-medium text-text">{t("prefsReminders")}</p>
                <div className="flex flex-wrap gap-2">
                  {REMINDER_DAY_OPTIONS.map((day) => {
                    const active = reminderDays.includes(day);
                    return (
                      <button
                        key={day}
                        type="button"
                        aria-pressed={active}
                        onClick={() => toggleReminderDay(day)}
                        className={cn(
                          "inline-flex min-h-[40px] items-center rounded-full border px-3 font-mono text-[12px] font-medium cursor-pointer",
                          active
                            ? "border-accent bg-accent-soft text-accent"
                            : "border-border bg-surface text-text-muted",
                        )}
                      >
                        {t("prefsReminderDay", { days: day })}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <label htmlFor="pref-quiet-start" className="block text-[13px] font-medium text-text">
                    {t("prefsQuietStart")}
                  </label>
                  <Input
                    id="pref-quiet-start"
                    type="time"
                    hasError={Boolean(form.formState.errors.quiet_hours_start)}
                    {...form.register("quiet_hours_start")}
                  />
                </div>
                <div className="space-y-1.5">
                  <label htmlFor="pref-quiet-end" className="block text-[13px] font-medium text-text">
                    {t("prefsQuietEnd")}
                  </label>
                  <Input
                    id="pref-quiet-end"
                    type="time"
                    hasError={Boolean(form.formState.errors.quiet_hours_end)}
                    {...form.register("quiet_hours_end")}
                  />
                  {form.formState.errors.quiet_hours_end?.message ? (
                    <p className="text-[12px] text-danger-text">
                      {form.formState.errors.quiet_hours_end.message}
                    </p>
                  ) : null}
                </div>
              </div>
            </div>

            {serverError ? (
              <p
                role="alert"
                className="flex items-center gap-2 rounded-[8px] bg-danger-soft px-3 py-2 text-[14px] text-danger-text"
              >
                <AlertCircle className="h-4 w-4 shrink-0" strokeWidth={1.75} />
                <span>{serverError}</span>
              </p>
            ) : null}

            <Button type="submit" disabled={saving} className="min-h-[44px]">
              <Save className="h-4 w-4" strokeWidth={1.75} />
              {saving ? tCommon("saving") : effectiveSubmitLabel}
            </Button>
          </form>
        </CardContent>
      </Card>

      {enableUnsavedGuard ? (
        <UnsavedChangesDialog
          open={unsavedGuard.dialogOpen}
          onStay={unsavedGuard.cancelLeave}
          onDiscardAndLeave={unsavedGuard.confirmLeave}
        />
      ) : null}
    </>
  );
}
