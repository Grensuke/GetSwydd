"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useState } from "react";
import { useForm } from "react-hook-form";
import * as z from "zod";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { apiClient, extractApiError } from "@/lib/api-client";

const schema = z.object({
  email: z.email("Please enter a valid email address."),
});

type Values = z.infer<typeof schema>;

export default function ForgotPasswordPage() {
  const [doneMessage, setDoneMessage] = useState<string | null>(null);
  const [serverError, setServerError] = useState<string | null>(null);

  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { email: "" },
  });

  async function onSubmit(values: Values) {
    setServerError(null);
    const { data, error, response } = await apiClient.POST("/api/v1/auth/forgot-password", {
      body: values,
    });
    if (error) {
      setServerError(extractApiError(error, response.status).message);
      return;
    }
    setDoneMessage(
      data?.message || "If an account matches that email, a password reset link has been sent.",
    );
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-[24px]">Reset your password</CardTitle>
        <CardDescription>
          Enter your email and we&apos;ll send a one-time link to set a new password.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {doneMessage ? (
          <div className="flex flex-col gap-4">
            <div className="rounded-[8px] border border-success/30 bg-success-soft px-3.5 py-3 text-[14px] text-success-text">
              {doneMessage}
            </div>
            <Button asChild variant="outline">
              <Link href="/login">Back to log in</Link>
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
                Email
              </label>
              <Input
                id="forgot-email"
                type="email"
                autoComplete="email"
                placeholder="aarav@college.edu.in"
                hasError={Boolean(form.formState.errors.email)}
                {...form.register("email")}
              />
              {form.formState.errors.email ? (
                <p className="text-[12px] text-danger-text">
                  {form.formState.errors.email.message}
                </p>
              ) : null}
            </div>
            <Button type="submit" disabled={form.formState.isSubmitting}>
              {form.formState.isSubmitting ? "Sending..." : "Send reset link"}
            </Button>
            <p className="text-center text-[14px] text-text-muted">
              Remembered it?{" "}
              <Link href="/login" className="font-medium text-accent hover:underline">
                Log in
              </Link>
            </p>
          </form>
        )}
      </CardContent>
    </Card>
  );
}
