"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslations } from "next-intl";
import * as z from "zod";

import { PasswordInput } from "@/components/password-input";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader } from "@/components/ui/card";
import { apiClient, extractApiError } from "@/lib/api-client";
import { mapApiErrorToKey } from "@/lib/i18n/errors";

type Values = { new_password: string };

function ResetPasswordInner() {
  const t = useTranslations("auth");
  const tErr = useTranslations("errors");
  const searchParams = useSearchParams();
  const token = searchParams.get("token") || "";
  const [done, setDone] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);

  const schema = useMemo(
    () => z.object({ new_password: z.string().min(8, t("signupErrPasswordLen")) }),
    [t],
  );

  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { new_password: "" },
  });

  async function onSubmit(values: Values) {
    if (!token) {
      setServerError(t("resetMissingToken"));
      return;
    }
    setServerError(null);
    const { error, response } = await apiClient.POST("/api/v1/auth/reset-password", {
      body: { token, new_password: values.new_password },
    });
    if (error) {
      const parsed = extractApiError(error, response.status);
      setServerError(tErr(mapApiErrorToKey(parsed.code, response.status)));
      return;
    }
    setDone(true);
  }

  return (
    <Card>
      <CardHeader>
        <h1 className="text-[24px] font-semibold leading-[1.2] tracking-[-0.02em] text-text">
          {t("resetTitle")}
        </h1>
        <CardDescription>{t("resetSub")}</CardDescription>
      </CardHeader>
      <CardContent>
        {done ? (
          <div className="flex flex-col gap-4">
            <div className="rounded-[8px] border border-success/30 bg-success-soft px-3.5 py-3 text-[14px] text-success-text">
              {t("resetSuccess")}
            </div>
            <Button asChild className="min-h-[44px]">
              <Link href="/login">{t("resetGoToLogin")}</Link>
            </Button>
          </div>
        ) : (
          <form onSubmit={form.handleSubmit(onSubmit)} className="flex flex-col gap-4" noValidate>
            {serverError ? (
              <div
                role="alert"
                className="rounded-[8px] border border-danger/30 bg-danger-soft px-3.5 py-2.5 text-[14px] text-danger-text"
              >
                {serverError}
              </div>
            ) : null}
            <div className="flex flex-col gap-1.5">
              <label htmlFor="reset-pass" className="text-[14px] font-medium">
                {t("resetNewPassword")}
              </label>
              <PasswordInput
                id="reset-pass"
                autoComplete="new-password"
                hasError={Boolean(form.formState.errors.new_password)}
                {...form.register("new_password")}
              />
              {form.formState.errors.new_password ? (
                <p className="text-[12px] text-danger-text">
                  {form.formState.errors.new_password.message}
                </p>
              ) : null}
            </div>
            <Button type="submit" disabled={form.formState.isSubmitting} className="min-h-[44px]">
              {form.formState.isSubmitting ? t("resetUpdating") : t("resetSubmit")}
            </Button>
          </form>
        )}
      </CardContent>
    </Card>
  );
}

export default function ResetPasswordPage() {
  return (
    <Suspense fallback={<div className="h-[280px] animate-pulse rounded-[12px] bg-surface-muted" />}>
      <ResetPasswordInner />
    </Suspense>
  );
}
