"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader } from "@/components/ui/card";
import { apiClient, extractApiError } from "@/lib/api-client";
import { mapApiErrorToKey } from "@/lib/i18n/errors";

export function UnsubscribePanel() {
  const t = useTranslations("notifications");
  const tErr = useTranslations("errors");
  const searchParams = useSearchParams();
  const token = searchParams.get("token");

  const [submitting, setSubmitting] = useState(false);
  const [done, setDone] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  async function handleConfirmUnsubscribe() {
    if (!token) return;
    setSubmitting(true);
    setErrorMessage(null);
    try {
      const { error, response } = await apiClient.POST("/api/v1/notifications/unsubscribe", {
        params: { query: { token } },
      });
      if (error || !response.ok) {
        const parsed = extractApiError(error, response.status);
        setErrorMessage(tErr(mapApiErrorToKey(parsed.code, response.status)));
        return;
      }
      setDone(true);
    } catch {
      setErrorMessage(tErr("networkError"));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <h1 className="text-[24px] font-semibold leading-[1.2] tracking-[-0.02em] text-text">
          {t("unsubHeading")}
        </h1>
        <CardDescription>{t("unsubPageDesc")}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {!token ? (
          <div
            role="alert"
            className="rounded-[8px] border border-border bg-surface-muted px-4 py-3 text-[14px] text-text-muted"
          >
            {t("unsubInvalid")}
          </div>
        ) : done ? (
          <div
            role="status"
            className="rounded-[8px] border border-success/30 bg-success-soft px-4 py-3 text-[14px] text-success-text"
          >
            <p className="font-medium">{t("unsubDoneTitle")}</p>
            <p className="mt-1">{t("unsubDoneBody")}</p>
          </div>
        ) : (
          <div className="space-y-4">
            <p className="text-[14px] leading-relaxed text-text-muted">{t("unsubPrompt")}</p>
            {errorMessage ? (
              <p
                role="alert"
                className="rounded-[8px] border border-danger/30 bg-danger-soft px-4 py-3 text-[14px] text-danger-text"
              >
                {errorMessage}
              </p>
            ) : null}
            <Button
              type="button"
              onClick={handleConfirmUnsubscribe}
              disabled={submitting}
              className="min-h-[44px]"
            >
              {submitting ? t("unsubUpdating") : t("unsubConfirmBtn")}
            </Button>
          </div>
        )}

        <div className="border-t border-border pt-4 text-[14px]">
          <Link href="/settings" className="font-medium text-accent hover:underline">
            {t("unsubManageLink")}
          </Link>
        </div>
      </CardContent>
    </Card>
  );
}
