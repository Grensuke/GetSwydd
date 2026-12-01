"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { apiClient, extractApiError } from "@/lib/api-client";

function VerifyEmailInner() {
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
      const { error, response } = await apiClient.POST("/api/v1/auth/verify-email", {
        body: { token },
      });
      if (!active) return;
      if (error) {
        setStatus("error");
        setMessage(extractApiError(error, response.status).message);
      } else {
        setStatus("verified");
        setMessage("Your email is verified. Deadline reminders and daily digests are now unlocked.");
      }
    })();
    return () => {
      active = false;
    };
  }, [token]);

  async function handleResend(e: React.FormEvent) {
    e.preventDefault();
    setResendStatus(null);
    const { data, error, response } = await apiClient.POST("/api/v1/auth/resend-verification", {
      body: { email: resendEmail || undefined },
    });
    if (error) {
      setResendStatus(extractApiError(error, response.status).message);
      return;
    }
    setResendStatus(data?.message || "Verification email sent if account is unverified.");
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-[24px]">Email verification</CardTitle>
        <CardDescription>
          Confirm your email address to enable deadline reminders and daily digests.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {status === "verifying" ? (
          <div className="rounded-[8px] border border-border bg-surface-muted px-3.5 py-3 text-[14px] text-text-muted">
            Verifying your link...
          </div>
        ) : null}

        {status === "verified" && message ? (
          <div className="flex flex-col gap-4">
            <div className="rounded-[8px] border border-success/30 bg-success-soft px-3.5 py-3 text-[14px] text-success-text">
              {message}
            </div>
            <Button asChild className="w-full">
              <Link href="/dashboard">Continue to dashboard</Link>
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
              Need a new verification link?
            </label>
            <Input
              id="resend-email"
              type="email"
              placeholder="Enter your signup email"
              value={resendEmail}
              onChange={(e) => setResendEmail(e.target.value)}
            />
            <Button type="submit" variant="outline">
              Resend verification email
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
