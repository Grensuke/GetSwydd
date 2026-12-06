"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { apiClient, extractApiError } from "@/lib/api-client";

export function UnsubscribePanel() {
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
        setErrorMessage(parsed.message);
        return;
      }
      setDone(true);
    } catch {
      setErrorMessage("Could not update your email preference right now. Please try again.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-[24px]">Email alert preferences</CardTitle>
        <CardDescription>
          Manage GetSwydd opportunity alert and daily digest emails.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {!token ? (
          <div
            role="alert"
            className="rounded-[8px] border border-border bg-surface-muted px-4 py-3 text-[14px] text-text-muted"
          >
            Missing unsubscribe token. Sign in and visit Settings to change your notification
            channels anytime.
          </div>
        ) : done ? (
          <div
            role="status"
            className="rounded-[8px] border border-success/30 bg-success-soft px-4 py-3 text-[14px] text-success-text"
          >
            Email notifications have been turned off. Your in-app notifications stay enabled, and you
            can re-enable email alerts anytime from Settings.
          </div>
        ) : (
          <div className="space-y-4">
            <p className="text-[14px] leading-relaxed text-text-muted">
              Click below to turn off GetSwydd email alerts (strong matches, deadline reminders, and
              daily digests). Simply opening this page does not change your preferences.
            </p>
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
              {submitting ? "Updating preferences..." : "Unsubscribe from emails"}
            </Button>
          </div>
        )}

        <div className="border-t border-border pt-4 text-[14px]">
          <Link href="/settings" className="font-medium text-accent hover:underline">
            Manage notification settings
          </Link>
        </div>
      </CardContent>
    </Card>
  );
}
