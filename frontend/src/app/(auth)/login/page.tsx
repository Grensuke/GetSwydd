"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import * as z from "zod";

import { PasswordInput } from "@/components/password-input";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { apiClient, extractApiError } from "@/lib/api-client";
import { sanitizeNextPath } from "@/lib/redirect";

const loginSchema = z.object({
  email: z.email("Please enter a valid email address."),
  password: z.string().min(1, "Please enter your password."),
});

type LoginValues = z.infer<typeof loginSchema>;

function NextPathSync({ onChange }: { onChange: (nextPath: string) => void }) {
  const searchParams = useSearchParams();
  const rawNext = searchParams.get("next");
  useEffect(() => {
    onChange(sanitizeNextPath(rawNext, "/dashboard"));
  }, [rawNext, onChange]);
  return null;
}

export default function LoginPage() {
  const router = useRouter();
  const [nextPath, setNextPath] = useState("/dashboard");
  const [serverError, setServerError] = useState<string | null>(null);

  const form = useForm<LoginValues>({
    resolver: zodResolver(loginSchema),
    defaultValues: { email: "", password: "" },
  });

  async function onSubmit(values: LoginValues) {
    setServerError(null);
    const { error, response } = await apiClient.POST("/api/v1/auth/login", {
      body: values,
    });
    if (error) {
      setServerError(extractApiError(error, response.status).message);
      return;
    }
    router.push(nextPath);
    router.refresh();
  }

  const { errors, isSubmitting } = form.formState;

  return (
    <Card>
      <Suspense fallback={null}>
        <NextPathSync onChange={setNextPath} />
      </Suspense>
      <CardHeader>
        <CardTitle className="text-[24px]">Welcome back</CardTitle>
        <CardDescription>Sign in to view today&apos;s ranked internships and cutoffs.</CardDescription>
      </CardHeader>
      <CardContent>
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
            <label htmlFor="login-email" className="text-[14px] font-medium">
              Email
            </label>
            <Input
              id="login-email"
              type="email"
              autoComplete="email"
              placeholder="aarav@college.edu.in"
              hasError={Boolean(errors.email)}
              {...form.register("email")}
            />
            {errors.email ? (
              <p className="text-[12px] text-danger-text">{errors.email.message}</p>
            ) : null}
          </div>

          <div className="flex flex-col gap-1.5">
            <div className="flex items-center justify-between">
              <label htmlFor="login-password" className="text-[14px] font-medium">
                Password
              </label>
              <Link href="/forgot-password" className="text-[12px] font-medium text-accent hover:underline">
                Forgot password?
              </Link>
            </div>
            <PasswordInput
              id="login-password"
              autoComplete="current-password"
              hasError={Boolean(errors.password)}
              {...form.register("password")}
            />
            {errors.password ? (
              <p className="text-[12px] text-danger-text">{errors.password.message}</p>
            ) : null}
          </div>

          <Button type="submit" disabled={isSubmitting} className="w-full">
            {isSubmitting ? "Signing in..." : "Log in"}
          </Button>

          <p className="text-center text-[14px] text-text-muted">
            New to GetSwydd?{" "}
            <Link href="/signup" className="font-medium text-accent hover:underline">
              Create an account
            </Link>
          </p>
        </form>
      </CardContent>
    </Card>
  );
}
