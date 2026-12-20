"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useMemo, useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslations } from "next-intl";
import * as z from "zod";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { apiClient, extractApiError } from "@/lib/api-client";
import { mapApiErrorToKey } from "@/lib/i18n/errors";

type Values = { email: string };

export default function ForgotPasswordPage() {
  const t = useTranslations("auth");
  const tErr = useTranslations("errors");
  const [doneMessage, setDoneMessage] = useState<string | null>(null);
  const [serverError, setServerError] = useState<string | null>(null);

  const schema = useMemo(
    () => z.object({ email: z.email(t("loginErrEmail")) }),
    [t],
  );

  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { email: "" },
  });

  async function onSubmit(values: Values) {
    setServerError(null);
    const { error, response } = await apiClient.POST("/api/v1/auth/forgot-password", {
      body: values,
    });
    if (error) {
      const parsed = extractApiError(error, response.status);
      setServerError(tErr(mapApiErrorToKey(parsed.code, response.status)));
      return;
    }
    setDoneMessage(t("forgotSuccess"));
  }

  return (
    <Card>
      <CardHeader>
        <h1 className="text-[24px] font-semibold leading-[1.2] tracking-[-0.02em] text-text">
          {t("forgotTitle")}
        </h1>
        <CardDescription>{t("forgotSub")}</CardDescription>
      </CardHeader>
      <CardContent>
        {doneMessage ? (
          <div className="flex flex-col gap-4">
            <div className="rounded-[8px] border border-success/30 bg-success-soft px-3.5 py-3 text-[14px] text-success-text">
              {doneMessage}
            </div>
            <Button asChild variant="outline" className="min-h-[44px]">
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
              <label htmlFor="forgot-email" className="text-[14px] font-medium">
                {t("forgotEmailLabel")}
              </label>
              <Input
                id="forgot-email"
                type="email"
                autoComplete="email"
                placeholder={t("signupEmailPlaceholder")}
                hasError={Boolean(form.formState.errors.email)}
                {...form.register("email")}
              />
              {form.formState.errors.email ? (
                <p className="text-[12px] text-danger-text">
                  {form.formState.errors.email.message}
                </p>
              ) : null}
            </div>
            <Button type="submit" disabled={form.formState.isSubmitting} className="min-h-[44px]">
              {form.formState.isSubmitting ? t("forgotSending") : t("forgotSubmit")}
            </Button>
            <p className="text-center text-[14px] text-text-muted">
              {t("forgotRemembered")}{" "}
              <Link href="/login" className="font-medium text-accent hover:underline">
                {t("loginLink")}
              </Link>
            </p>
          </form>
        )}
      </CardContent>
    </Card>
  );
}
