"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Controller, useForm } from "react-hook-form";
import * as z from "zod";

import { PasswordInput } from "@/components/password-input";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { apiClient, extractApiError } from "@/lib/api-client";
import { sanitizeNextPath } from "@/lib/redirect";

const signupSchema = z.object({
  full_name: z.string().trim().min(2, "Please enter your full name."),
  email: z.email("Please enter a valid email address."),
  password: z.string().min(8, "Password must be at least 8 characters."),
  timezone: z.string().min(1),
  consent_accepted: z.boolean().refine((val) => val === true, {
    message: "Please accept the data processing notice to continue.",
  }),
});

type SignupValues = z.infer<typeof signupSchema>;

function NextPathSync({ onChange }: { onChange: (nextPath: string) => void }) {
  const searchParams = useSearchParams();
  const rawNext = searchParams.get("next");
  useEffect(() => {
    onChange(sanitizeNextPath(rawNext, "/dashboard"));
  }, [rawNext, onChange]);
  return null;
}

export default function SignupPage() {
  const router = useRouter();
  const [nextPath, setNextPath] = useState("/dashboard");
  const [serverError, setServerError] = useState<string | null>(null);

  const form = useForm<SignupValues>({
    resolver: zodResolver(signupSchema),
    defaultValues: {
      full_name: "",
      email: "",
      password: "",
      timezone: "Asia/Kolkata",
      consent_accepted: false,
    },
  });

  async function onSubmit(values: SignupValues) {
    setServerError(null);
    const { error, response } = await apiClient.POST("/api/v1/auth/signup", {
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
        <CardTitle className="text-[24px]">Create your account</CardTitle>
        <CardDescription>
          Upload your resume once and get ranked internship matches in your inbox.
        </CardDescription>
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
            <label htmlFor="signup-name" className="text-[14px] font-medium">
              Full name
            </label>
            <Input
              id="signup-name"
              autoComplete="name"
              placeholder="Aarav Sharma"
              hasError={Boolean(errors.full_name)}
              {...form.register("full_name")}
            />
            {errors.full_name ? (
              <p className="text-[12px] text-danger-text">{errors.full_name.message}</p>
            ) : null}
          </div>

          <div className="flex flex-col gap-1.5">
            <label htmlFor="signup-email" className="text-[14px] font-medium">
              Email
            </label>
            <Input
              id="signup-email"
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
            <label htmlFor="signup-password" className="text-[14px] font-medium">
              Password
            </label>
            <PasswordInput
              id="signup-password"
              autoComplete="new-password"
              placeholder="At least 8 characters"
              hasError={Boolean(errors.password)}
              {...form.register("password")}
            />
            {errors.password ? (
              <p className="text-[12px] text-danger-text">{errors.password.message}</p>
            ) : null}
          </div>

          <div className="rounded-[10px] border border-border bg-bg p-3.5">
            <Controller
              control={form.control}
              name="consent_accepted"
              render={({ field }) => (
                <div className="flex items-start gap-3">
                  <Checkbox
                    id="signup-consent"
                    checked={field.value}
                    onCheckedChange={(checked) => field.onChange(checked === true)}
                    aria-describedby="signup-consent-text"
                    className="mt-0.5"
                  />
                  <label
                    id="signup-consent-text"
                    htmlFor="signup-consent"
                    className="text-[12px] leading-[1.5] text-text-muted cursor-pointer"
                  >
                    I agree to GetSwydd extracting my skills, education, projects, and work
                    experience from my uploaded resume to match me with internships and jobs. I
                    understand that resume parsing, job re-ranking, and pasted-posting extraction run
                    via <strong className="text-text">Groq</strong> (with Zero Data Retention
                    enabled), semantic matching runs locally on GetSwydd&apos;s servers, and{" "}
                    <strong className="text-text">Google Gemini</strong> is blocked for real user
                    data on the free tier. My contact details are excluded from matching prompts,
                    and optional Apply Kit details (phone, address, custom Q&amp;A) are encrypted at
                    rest and never sent to any AI model. GetSwydd never stores government IDs, date
                    of birth, gender, religion, or photos. Unconfirmed resumes expire after 30 days,
                    inactive matches and notifications expire after 90 days, and confirmed profiles
                    stay until deleted. You can export your data as JSON or delete your account
                    anytime from Settings.{" "}
                    <Link href="/privacy" className="font-medium text-accent hover:underline">
                      Read privacy notice
                    </Link>
                    .
                  </label>
                </div>
              )}
            />
            {errors.consent_accepted ? (
              <p className="mt-2 text-[12px] text-danger-text">{errors.consent_accepted.message}</p>
            ) : null}
          </div>

          <Button type="submit" disabled={isSubmitting} className="w-full">
            {isSubmitting ? "Creating account..." : "Create account"}
          </Button>

          <p className="text-center text-[14px] text-text-muted">
            Already have an account?{" "}
            <Link href="/login" className="font-medium text-accent hover:underline">
              Log in
            </Link>
          </p>
        </form>
      </CardContent>
    </Card>
  );
}
