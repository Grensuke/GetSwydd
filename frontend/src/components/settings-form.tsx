"use client";

import { useQueryClient } from "@tanstack/react-query";
import { Download, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { UnsavedChangesDialog } from "@/components/unsaved-changes-dialog";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { apiClient, extractApiError, type UserPublic } from "@/lib/api-client";
import { formatApiError } from "@/lib/i18n/errors";
import { formatLocalizedDate } from "@/lib/i18n/format";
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
  const t = useTranslations("settings");
  const tCommon = useTranslations("common");
  const tErr = useTranslations("errors");
  const locale = useLocale();
  const router = useRouter();
  const queryClient = useQueryClient();
  const [fullName, setFullName] = useState(initialUser.full_name);
  const [timezone, setTimezone] = useState(initialUser.timezone);
  const [saving, setSaving] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [savedMessage, setSavedMessage] = useState<string | null>(null);

  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);

  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deletePassword, setDeletePassword] = useState("");
  const [deleteConfirm, setDeleteConfirm] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const isDirty =
    fullName.trim() !== initialUser.full_name || timezone.trim() !== initialUser.timezone;
  const unsavedGuard = useUnsavedChangesGuard(isDirty);

  async function handleExport() {
    setExporting(true);
    setExportError(null);
    try {
      const { data, error, response } = await apiClient.GET("/api/v1/me/export");
      if (error || !response.ok || !data) {
        const parsed = extractApiError(error, response.status);
        setExportError(tErr(formatApiError(parsed.code, response.status)));
        return;
      }

      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      const todayIso = new Date().toISOString().slice(0, 10);
      anchor.href = url;
      anchor.download = `getswydd-export-${todayIso}.json`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
      toast.success(t("exportReadyToast"));
    } catch {
      setExportError(t("exportFailedMsg"));
    } finally {
      setExporting(false);
    }
  }

  async function handleDeleteAccount(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!deletePassword) {
      setDeleteError(t("deleteEnterPassErr"));
      return;
    }
    if (deleteConfirm.trim() !== "DELETE") {
      setDeleteError(t("deleteConfirmWordErr"));
      return;
    }

    setDeleting(true);
    setDeleteError(null);
    const { error, response } = await apiClient.DELETE("/api/v1/me", {
      body: {
        password: deletePassword,
        confirmation: deleteConfirm.trim(),
      },
    });
    setDeleting(false);

    if (error || !response.ok) {
      const parsed = extractApiError(error, response.status);
      setDeleteError(
        parsed.code === "INVALID_CREDENTIALS"
          ? tErr("incorrectPassword")
          : tErr(formatApiError(parsed.code, response.status)),
      );
      return;
    }

    queryClient.clear();
    setDeleteOpen(false);
    toast.success(t("deletedAccountToast"));
    router.replace("/signup");
    router.refresh();
  }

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
      setErrorMessage(tErr(formatApiError(parsed.code, response.status)));
      return;
    }

    setSavedMessage(t("accountUpdatedMsg"));
    router.refresh();
  }

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle as="h2" className="text-[18px]">{t("profileDetailsTitle")}</CardTitle>
          <CardDescription>{t("profileDetailsDesc")}</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="space-y-1.5">
              <label htmlFor="settings-email" className="block text-[14px] font-medium text-text">
                {t("emailAddressLabel")}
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
                {t("fullNameLabel")}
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
                {t("timezoneLabel")}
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
              {saving ? tCommon("saving") : t("saveChangesBtn")}
            </Button>
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle as="h2" className="text-[18px]">{t("privacyCardTitle")}</CardTitle>
          <CardDescription>
            {t("privacyCardConsent", {
              version: initialUser.consent_version,
              date: formatLocalizedDate(initialUser.consent_at, locale) || initialUser.consent_at,
            })}
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4 text-[14px] text-text-muted">
          <p>{t("privacyCardDesc")}</p>
          {exportError ? (
            <p role="alert" className="rounded-[8px] bg-danger-soft px-3 py-2 text-[14px] text-danger-text">
              {exportError}
            </p>
          ) : null}
          <Button
            type="button"
            variant="outline"
            onClick={handleExport}
            disabled={exporting}
            className="min-h-[44px]"
          >
            <Download className="h-4 w-4" aria-hidden="true" />
            {exporting ? t("exportingButton") : t("exportButton")}
          </Button>
        </CardContent>
      </Card>

      <Card className="border-danger/40">
        <CardHeader>
          <CardTitle as="h2" className="text-[18px] text-danger-text">{t("dangerZoneTitle")}</CardTitle>
          <CardDescription>{t("dangerZoneDesc")}</CardDescription>
        </CardHeader>
        <CardContent>
          <Button
            type="button"
            variant="danger"
            onClick={() => {
              setDeletePassword("");
              setDeleteConfirm("");
              setDeleteError(null);
              setDeleteOpen(true);
            }}
            className="min-h-[44px]"
          >
            <Trash2 className="h-4 w-4" aria-hidden="true" />
            {t("deleteAccountButton")}
          </Button>
        </CardContent>
      </Card>

      <Dialog open={deleteOpen} onOpenChange={setDeleteOpen}>
        <DialogContent>
          <DialogTitle>{t("deleteDialogTitle")}</DialogTitle>
          <DialogDescription>{t("deleteDialogDesc")}</DialogDescription>
          <form onSubmit={handleDeleteAccount} className="mt-4 space-y-4">
            <div className="space-y-1.5">
              <label
                htmlFor="delete-account-password"
                className="block text-[14px] font-medium text-text"
              >
                {t("currentPasswordLabel")}
              </label>
              <Input
                id="delete-account-password"
                name="password"
                type="password"
                required
                autoComplete="current-password"
                value={deletePassword}
                onChange={(e) => setDeletePassword(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <label
                htmlFor="delete-account-confirm"
                className="block text-[14px] font-medium text-text"
              >
                {t("deleteConfirmLabel")}
              </label>
              <Input
                id="delete-account-confirm"
                name="confirmation"
                type="text"
                required
                placeholder="DELETE"
                value={deleteConfirm}
                onChange={(e) => setDeleteConfirm(e.target.value)}
              />
            </div>

            {deleteError ? (
              <p role="alert" className="rounded-[8px] bg-danger-soft px-3 py-2 text-[14px] text-danger-text">
                {deleteError}
              </p>
            ) : null}

            <div className="flex flex-wrap justify-end gap-2 pt-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => setDeleteOpen(false)}
                disabled={deleting}
                className="min-h-[44px]"
              >
                {tCommon("cancel")}
              </Button>
              <Button
                type="submit"
                variant="danger"
                disabled={deleting}
                className="min-h-[44px]"
              >
                {deleting ? t("deletingBtn") : t("deleteConfirmBtn")}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      <UnsavedChangesDialog
        open={unsavedGuard.dialogOpen}
        onStay={unsavedGuard.cancelLeave}
        onDiscardAndLeave={unsavedGuard.confirmLeave}
      />
    </div>
  );
}
