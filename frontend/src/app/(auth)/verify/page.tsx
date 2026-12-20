"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { apiClient, extractApiError } from "@/lib/api-client";
import { mapApiErrorToKey } from "@/lib/i18n/errors";

const verifyCache = new Map<string, Promise<{ ok: boolean; errorKey?: string }>>();

function verifyTokenOnce(token: string): Promise<{ ok: boolean; errorKey?: string }> {
  const existing = verifyCache.get(token);
  if (existing) return existing;

  const promise = (async () => {
    const { error, response } = await apiClient.POST("/api/v1/auth/verify-email", {
      body: { token },
    });
    if (error) {
      return { ok: false, errorKey: mapApiErrorToKey(extractApiError(error, response.status).code, response.status) };
    }
    return { ok: true };
  })();
  verifyCache.set(token, promise);
  return promise;
}

function VerifyEmailInner() {
  const t = useTranslations("auth");
  const tErr = useTranslations("errors");
  const searchParams = useSearchParams();
  const token = searchParams.get("token");

  const [status, setStatus] = useState<"idle" | "verifying" | "verified" | "error">(
    token ? "verifying" : "idle",
  );
  const [message, setMessage] = useState<string | null>(null);
  const [resendEmail, setResendEmail] = useState("");
  const [resendStatus, setResendStatus] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    let active = true;
    (async () => {
      const result = await verifyTokenOnce(token);
      if (!active) return;
      if (!result.ok) {
        setStatus("error");
        setMessage(result.errorKey ? tErr(result.errorKey) : t("verifyError"));
      } else {
        setStatus("verified");
        setMessage(t("verifySuccess"));
      }
    })();
    return () => {
      active = false;
    };
  }, [token, t, tErr]);

  async function handleResend(e: React.FormEvent) {
    e.preventDefault();
    setResendStatus(null);
    const { error, response } = await apiClient.POST("/api/v1/auth/resend-verification", {
      body: { email: resendEmail || undefined },
    });
    if (error) {
      const parsed = extractApiError(error, response.status);
      setResendStatus(tErr(mapApiErrorToKey(parsed.code, response.status)));
      return;
    }
    setResendStatus(t("verifyResendSent"));
  }

  return (
    <Card>
      <CardHeader>
        <h1 className="text-[24px] font-semibold leading-[1.2] tracking-[-0.02em] text-text">
          {t("verifyTitle")}
        </h1>
        <CardDescription>{t("verifySuccess")}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {status === "verifying" ? (
          <div className="rounded-[8px] border border-border bg-surface-muted px-3.5 py-3 text-[14px] text-text-muted">
            {t("verifyChecking")}
          </div>
        ) : null}

        {status === "verified" && message ? (
          <div className="flex flex-col gap-4">
            <div className="rounded-[8px] border border-success/30 bg-success-soft px-3.5 py-3 text-[14px] text-success-text">
              {message}
            </div>
            <Button asChild className="min-h-[44px] w-full">
              <Link href="/dashboard">{t("verifyContinue")}</Link>
            </Button>
          </div>
        ) : null}

        {status === "error" && message ? (
          <div
            role="alert"
            className="rounded-[8px] border border-danger/30 bg-danger-soft px-3.5 py-3 text-[14px] text-danger-text"
          >
            {message}
          </div>
        ) : null}

        {status !== "verified" ? (
          <form onSubmit={handleResend} className="flex flex-col gap-3 border-t border-border pt-4">
            <label htmlFor="resend-email" className="text-[14px] font-medium">
              {t("verifyResendLabel")}
            </label>
            <Input
              id="resend-email"
              type="email"
              placeholder={t("verifyResendPlaceholder")}
              value={resendEmail}
              onChange={(e) => setResendEmail(e.target.value)}
            />
            <Button type="submit" variant="outline" className="min-h-[44px]">
              {t("verifyResendBtn")}
            </Button>
            {resendStatus ? (
              <p className="text-[12px] text-text-muted" role="status">
                {resendStatus}
              </p>
            ) : null}
          </form>
        ) : null}
      </CardContent>
    </Card>
  );
}

export default function VerifyPage() {
  return (
    <Suspense fallback={<div className="h-[260px] animate-pulse rounded-[12px] bg-surface-muted" />}>
      <VerifyEmailInner />
    </Suspense>
  );
}
