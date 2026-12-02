"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { UnsavedChangesDialog } from "@/components/unsaved-changes-dialog";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { apiClient, extractApiError, type UserPublic } from "@/lib/api-client";
import { useUnsavedChangesGuard } from "@/lib/use-unsaved-changes";

const COMMON_TIMEZONES = [
  "Asia/Kolkata",
  "UTC",
  "Asia/Dubai",
  "Asia/Singapore",
  "Europe/London",
  "America/New_York",
  "America/Los_Angeles",
] as const;

export function SettingsForm({ initialUser }: { initialUser: UserPublic }) {
  const router = useRouter();
  const [fullName, setFullName] = useState(initialUser.full_name);
  const [timezone, setTimezone] = useState(initialUser.timezone);
  const [saving, setSaving] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [savedMessage, setSavedMessage] = useState<string | null>(null);

  const isDirty =
    fullName.trim() !== initialUser.full_name || timezone.trim() !== initialUser.timezone;
  const unsavedGuard = useUnsavedChangesGuard(isDirty);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setErrorMessage(null);
    setSavedMessage(null);

    const { error, response } = await apiClient.PATCH("/api/v1/me", {
      body: {
        full_name: fullName.trim(),
        timezone: timezone.trim(),
      },
    });
    setSaving(false);

    if (error || !response.ok) {
      const parsed = extractApiError(error, response.status);
      setErrorMessage(parsed.message);
      return;
    }

    setSavedMessage("Account preferences updated.");
    router.refresh();
  }

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle className="text-[18px]">Profile details</CardTitle>
          <CardDescription>
            Keep your name and preferred digest timezone up to date.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="space-y-1.5">
              <label htmlFor="settings-email" className="block text-[14px] font-medium text-text">
                Email address
              </label>
              <Input
                id="settings-email"
                type="email"
                value={initialUser.email}
                disabled
                readOnly
                className="bg-surface-muted text-text-muted"
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor="settings-full-name" className="block text-[14px] font-medium text-text">
                Full name
              </label>
              <Input
                id="settings-full-name"
                name="full_name"
                type="text"
                required
                minLength={2}
                maxLength={120}
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor="settings-timezone" className="block text-[14px] font-medium text-text">
                Timezone (IANA)
              </label>
              <select
                id="settings-timezone"
                name="timezone"
                value={timezone}
                onChange={(e) => setTimezone(e.target.value)}
                className="flex h-11 w-full rounded-[8px] border border-border bg-surface px-3 py-2 text-[14px] text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2 focus-visible:ring-offset-bg"
              >
                {COMMON_TIMEZONES.includes(timezone as (typeof COMMON_TIMEZONES)[number]) ? null : (
                  <option value={timezone}>{timezone}</option>
                )}
                {COMMON_TIMEZONES.map((tz) => (
                  <option key={tz} value={tz}>
                    {tz}
                  </option>
                ))}
              </select>
            </div>

            {errorMessage ? (
              <p role="alert" className="rounded-[8px] bg-danger-soft px-3 py-2 text-[14px] text-danger-text">
                {errorMessage}
              </p>
            ) : null}

            {savedMessage ? (
              <p role="status" className="rounded-[8px] bg-success-soft px-3 py-2 text-[14px] text-success-text">
                {savedMessage}
              </p>
            ) : null}

            <Button type="submit" disabled={saving} className="min-h-[44px]">
              {saving ? "Saving..." : "Save changes"}
            </Button>
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-[18px]">Consent &amp; data controls</CardTitle>
          <CardDescription>
            Consent version <span className="font-mono">{initialUser.consent_version}</span> recorded on{" "}
            {new Date(initialUser.consent_at).toLocaleDateString("en-IN", {
              year: "numeric",
              month: "short",
              day: "numeric",
            })}
            .
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3 text-[14px] text-text-muted">
          <p>
            This preview build is for owner/development testing only. Self-serve JSON export and
            immediate account deletion controls are coming soon; until then, contact the operator
            for deletion.
          </p>
        </CardContent>
      </Card>

      <UnsavedChangesDialog
        open={unsavedGuard.dialogOpen}
        onStay={unsavedGuard.cancelLeave}
        onDiscardAndLeave={unsavedGuard.confirmLeave}
      />
    </div>
  );
}
