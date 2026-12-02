"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { useForm } from "react-hook-form";
import * as z from "zod";

import { PasswordInput } from "@/components/password-input";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { apiClient, extractApiError } from "@/lib/api-client";

const schema = z.object({
  new_password: z.string().min(8, "Password must be at least 8 characters."),
});

type Values = z.infer<typeof schema>;

function ResetPasswordInner() {
  const searchParams = useSearchParams();
  const token = searchParams.get("token") || "";
  const [done, setDone] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);

  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { new_password: "" },
  });

  async function onSubmit(values: Values) {
    if (!token) {
      setServerError("Reset link is missing its token. Request a new password reset.");
      return;
    }
    setServerError(null);
    const { error, response } = await apiClient.POST("/api/v1/auth/reset-password", {
      body: { token, new_password: values.new_password },
    });
    if (error) {
      setServerError(extractApiError(error, response.status).message);
      return;
    }
    setDone(true);
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-[24px]">Choose a new password</CardTitle>
        <CardDescription>Minimum 8 characters. Existing sessions will be signed out.</CardDescription>
      </CardHeader>
      <CardContent>
        {done ? (
          <div className="flex flex-col gap-4">
            <div className="rounded-[8px] border border-success/30 bg-success-soft px-3.5 py-3 text-[14px] text-success-text">
              Password updated. You can now sign in with your new password.
            </div>
            <Button asChild>
              <Link href="/login">Go to log in</Link>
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
                New password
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
            <Button type="submit" disabled={form.formState.isSubmitting}>
              {form.formState.isSubmitting ? "Updating..." : "Update password"}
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
