"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import {
  ArrowLeft,
  ArrowRight,
  Briefcase,
  FileCheck2,
  FileUp,
  GraduationCap,
  X,
} from "lucide-react";
import gsap from "gsap";
import { useReducedMotion } from "motion/react";
import Image from "next/image";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  Suspense,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ChangeEvent,
  type CSSProperties,
  type DragEvent,
  type KeyboardEvent,
} from "react";
import { Controller, useForm, useWatch } from "react-hook-form";
import { useLocale, useTranslations } from "next-intl";
import * as z from "zod";

import Heatwave from "@/app/(marketing)/Heatwave";
import { LanguageSwitcher } from "@/components/language-switcher";
import { PasswordInput } from "@/components/password-input";
import { validateResumeSelection } from "@/components/resume-upload-dropzone";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { apiClient, extractApiError, uploadResumeFile } from "@/lib/api-client";
import { mapApiErrorToKey } from "@/lib/i18n/errors";
import { sanitizeNextPath } from "@/lib/redirect";

type SignupValues = {
  full_name: string;
  email: string;
  role_type: "student" | "professional";
  password: string;
  confirm_password: string;
  timezone: string;
  consent_accepted: boolean;
  terms_accepted: boolean;
};
type ViewportTier = "mobile" | "desktop";
type OnboardingStep = 0 | 1 | 2 | 3;

const TOTAL_STEPS = 4;

const FORM_LIGHT_TOKENS = {
  "--bg": "#ffffff",
  "--surface": "#ffffff",
  "--surface-muted": "#f1f3f5",
  "--border": "rgba(24, 63, 96, 0.32)",
  "--text": "#111111",
  "--text-muted": "rgba(17, 17, 17, 0.65)",
  "--accent": "#183F60",
  "--accent-fg": "#ffffff",
  "--accent-soft": "#eef2f4",
  "--danger": "#b42318",
  "--danger-text": "#b42318",
  "--danger-soft": "#fef3f2",
} as CSSProperties;

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  return `${(kb / 1024).toFixed(2)} MB`;
}

function NextPathSync({ onChange }: { onChange: (nextPath: string) => void }) {
  const searchParams = useSearchParams();
  const rawNext = searchParams.get("next");
  useEffect(() => {
    onChange(sanitizeNextPath(rawNext, "/dashboard"));
  }, [rawNext, onChange]);
  return null;
}

export default function SignupPage() {
  const t = useTranslations("auth");
  const tCommon = useTranslations("common");
  const tErr = useTranslations("errors");
  const locale = useLocale();
  const router = useRouter();
  const shouldReduceMotion = useReducedMotion();
  const [nextPath, setNextPath] = useState("/dashboard");
  const [step, setStep] = useState<OnboardingStep>(0);
  const [tier, setTier] = useState<ViewportTier>("desktop");
  const [serverError, setServerError] = useState<string | null>(null);
  const [accountCreated, setAccountCreated] = useState(false);

  const [resumeFile, setResumeFile] = useState<File | null>(null);
  const [resumeError, setResumeError] = useState<string | null>(null);
  const [dragActive, setDragActive] = useState(false);
  const [submitLabel, setSubmitLabel] = useState<string | null>(null);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const stepPanelRef = useRef<HTMLDivElement | null>(null);
  const progressBarRef = useRef<HTMLDivElement | null>(null);

  const signupSchema = useMemo(
    () =>
      z
        .object({
          full_name: z.string().trim().min(2, t("signupErrName")),
          email: z.email(t("signupErrEmail")),
          role_type: z.enum(["student", "professional"]),
          password: z.string().min(8, t("signupErrPasswordLen")),
          confirm_password: z.string().min(1, t("signupErrPasswordConfirm")),
          timezone: z.string().min(1),
          consent_accepted: z.boolean().refine((val) => val === true, {
            message: t("signupErrPrivacy"),
          }),
          terms_accepted: z.boolean().refine((val) => val === true, {
            message: t("signupErrTerms"),
          }),
        })
        .refine((data) => data.password === data.confirm_password, {
          path: ["confirm_password"],
          message: t("signupErrPasswordMatch"),
        }),
    [t],
  );

  useEffect(() => {
    const update = () => {
      setTier(window.innerWidth < 768 ? "mobile" : "desktop");
    };
    update();
    const ro = new ResizeObserver(update);
    ro.observe(document.documentElement);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    const panel = stepPanelRef.current;
    if (!panel) return;
    const mm = gsap.matchMedia();

    mm.add("(prefers-reduced-motion: no-preference)", () => {
      const ctx = gsap.context(() => {
        if (step === 0) {
          const welcomeTargets = panel.querySelectorAll<HTMLElement>("[data-gsap-welcome]");
          if (welcomeTargets.length > 0) {
            gsap.fromTo(
              welcomeTargets,
              { opacity: 0, y: 18 },
              {
                opacity: 1,
                y: 0,
                duration: 0.55,
                stagger: 0.09,
                ease: "power3.out",
              },
            );
          }
        } else {
          gsap.fromTo(
            panel,
            { opacity: 0, x: 18 },
            { opacity: 1, x: 0, duration: 0.36, ease: "power2.out" },
          );
        }

        if (progressBarRef.current) {
          gsap.to(progressBarRef.current, {
            width: `${((step + 1) / TOTAL_STEPS) * 100}%`,
            duration: 0.35,
            ease: "power2.out",
          });
        }
      }, panel);

      return () => ctx.revert();
    });

    mm.add("(prefers-reduced-motion: reduce)", () => {
      if (progressBarRef.current) {
        progressBarRef.current.style.width = `${((step + 1) / TOTAL_STEPS) * 100}%`;
      }
    });

    return () => mm.revert();
  }, [step]);

  const form = useForm<SignupValues>({
    resolver: zodResolver(signupSchema),
    defaultValues: {
      full_name: "",
      email: "",
      role_type: "student",
      password: "",
      confirm_password: "",
      timezone: "Asia/Kolkata",
      consent_accepted: false,
      terms_accepted: false,
    },
  });

  function handleSelectResume(file: File | undefined) {
    if (!file) return;
    const err = validateResumeSelection(file);
    if (err) {
      setResumeError(err);
      return;
    }
    setResumeError(null);
    setResumeFile(file);
  }

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    handleSelectResume(file);
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragActive(false);
    handleSelectResume(event.dataTransfer.files?.[0]);
  }

  async function handleNextStep() {
    setServerError(null);
    if (step === 0) {
      setStep(1);
      return;
    }
    if (step === 1) {
      const ok = await form.trigger(["full_name", "email", "role_type"]);
      if (ok) setStep(2);
      return;
    }
    if (step === 2) {
      const ok = await form.trigger(["password", "confirm_password"]);
      if (ok) setStep(3);
    }
  }

  function handleStepKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Enter") {
      event.preventDefault();
      void handleNextStep();
    }
  }

  async function onSubmit(values: SignupValues) {
    setServerError(null);

    if (!accountCreated) {
      setSubmitLabel(t("signupCreating"));
      const uiLanguage = locale === "te" || locale === "hi" ? locale : "en";
      const { error, response } = await apiClient.POST("/api/v1/auth/signup", {
        body: {
          full_name: values.full_name,
          email: values.email,
          password: values.password,
          timezone: values.timezone,
          consent_accepted: values.consent_accepted,
          ui_language: uiLanguage,
        },
      });
      if (error) {
        setSubmitLabel(null);
        const parsed = extractApiError(error, response.status);
        setServerError(tErr(mapApiErrorToKey(parsed.code, response.status)));
        return;
      }
      setAccountCreated(true);

      // Persist initial role focus cleanly if user chose Working professional
      if (values.role_type === "professional") {
        try {
          await apiClient.PUT("/api/v1/preferences", {
            body: {
              opportunity_types: ["job"],
              desired_roles: [],
              locations: [],
              remote_ok: true,
              notification_channels: ["inapp", "email"],
              digest_time_local: "08:00",
              deadline_reminder_days: [3, 1],
            },
          });
        } catch {
          // Non-blocking preference initialization; student can adjust later in /settings
        }
      }
    }

    if (resumeFile) {
      setSubmitLabel(t("signupUploadingResume"));
      const uploadRes = await uploadResumeFile(resumeFile);
      if (uploadRes.error) {
        setSubmitLabel(null);
        setServerError(
          t("signupResumeUploadFailed", { reason: uploadRes.error.message }),
        );
        return;
      }
      router.push("/onboarding");
      router.refresh();
      return;
    }

    router.push(nextPath);
    router.refresh();
  }

  const { errors, isSubmitting } = form.formState;
  const roleType = useWatch({ control: form.control, name: "role_type" });

  return (
    <main
      id="main-content"
      tabIndex={-1}
      style={FORM_LIGHT_TOKENS}
      className="relative isolate flex min-h-[100dvh] w-full items-center justify-center overflow-hidden bg-[#ffffff] px-4 py-6 text-[#111111] sm:px-8 sm:py-10"
    >
      {/* Full-viewport blurred bottom Heatwave background matching Login page */}
      <div
        className={`pointer-events-auto absolute inset-0 z-0 ${
          tier === "desktop" ? "scale-105 blur-[10px] brightness-95" : ""
        }`}
      >
        <Heatwave
          colors={["#183F60", "#277ea3", "#65bed0", "#b9e3df", "#eaf4e6"]}
          backgroundColor="#ffffffff"
          source="bottom"
          originX={0.5}
          originY={0.02}
          spacing={1}
          spread={tier === "mobile" ? 1.35 : 2.1}
          stretch={tier === "mobile" ? 1 : 0.85}
          fill={0.38}
          heat={1.08}
          speed={1}
          intro={!shouldReduceMotion}
          paused={Boolean(shouldReduceMotion)}
          mouseInteraction={true}
          clickWave={true}
        />
      </div>

      {/* Centered floating rounded white split card matching Login page */}
      <div className="relative z-10 grid w-full max-w-[420px] grid-cols-1 overflow-hidden rounded-[24px] bg-[#ffffff] p-3 shadow-[0_32px_90px_rgba(16,46,71,0.28)] sm:p-4 md:max-w-[960px] md:grid-cols-[1.02fr_1fr]">
        {/* Left pane inside card (desktop): crisp right-to-left Heatwave */}
        <div className="relative hidden min-h-[540px] overflow-hidden rounded-[18px] bg-[#ffffff] md:block lg:min-h-[580px]">
          {tier === "desktop" ? (
            <Heatwave
              colors={["#183F60", "#277ea3", "#65bed0", "#b9e3df", "#eaf4e6"]}
              backgroundColor="#ffffffff"
              source="right"
              originX={1}
              originY={0.5}
              spacing={1}
              spread={1.08}
              heat={1}
              speed={1}
              intro={!shouldReduceMotion}
              paused={Boolean(shouldReduceMotion)}
              mouseInteraction={true}
              clickWave={true}
            />
          ) : null}
        </div>

        {/* Right pane: Top Back + Log in, GSAP 4-step Onboarding, Bottom Lockup */}
        <section
          aria-label="Create your GetSwydd account"
          className="flex flex-col justify-between px-4 py-5 sm:px-7 sm:py-6 md:px-9 md:py-7 lg:px-11 lg:py-8"
        >
          <Suspense fallback={null}>
            <NextPathSync onChange={setNextPath} />
          </Suspense>

          {/* Top Bar + Step Indicator */}
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-3">
              {step === 0 ? (
                <Link
                  href="/"
                  className="inline-flex min-h-[44px] items-center gap-1.5 text-[13px] font-medium text-[#111111]/80 transition-colors hover:text-[#111111] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#183F60]"
                >
                  <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{t("back")}</span>
                </Link>
              ) : (
                <button
                  type="button"
                  onClick={() => {
                    setServerError(null);
                    setStep((prev) => (prev > 0 ? ((prev - 1) as OnboardingStep) : 0));
                  }}
                  className="inline-flex min-h-[44px] cursor-pointer items-center gap-1.5 text-[13px] font-medium text-[#111111]/80 transition-colors hover:text-[#111111] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#183F60]"
                >
                  <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{t("back")}</span>
                </button>
              )}

              <div className="flex flex-wrap items-center gap-2.5 text-[12px]">
                <LanguageSwitcher compact />
                <span className="font-mono text-[#111111]/70">
                  {`0${step + 1} / 0${TOTAL_STEPS}`}
                </span>
                <Link
                  href="/login"
                  className="font-medium text-[#183F60] hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#183F60]"
                >
                  {t("loginLink")}
                </Link>
              </div>
            </div>

            <div
              role="progressbar"
              aria-label={t("signupProgressLabel")}
              aria-valuemin={1}
              aria-valuemax={TOTAL_STEPS}
              aria-valuenow={step + 1}
              className="h-1 w-full overflow-hidden rounded-full bg-[#183F60]/10"
            >
              <div
                ref={progressBarRef}
                className="h-full rounded-full bg-[#183F60]"
                style={{ width: `${((step + 1) / TOTAL_STEPS) * 100}%` }}
              />
            </div>
          </div>

          {/* Center GSAP Step Panel */}
          <div className="my-auto py-5 md:py-6">
            <form onSubmit={form.handleSubmit(onSubmit)} noValidate>
              {serverError ? (
                <div
                  role="alert"
                  className="mb-4 rounded-[10px] border border-danger/30 bg-danger-soft px-3.5 py-2.5 text-[13px] text-danger-text"
                >
                  <span>{serverError}</span>
                  {accountCreated ? (
                    <div className="mt-2">
                      <Link
                        href="/onboarding"
                        className="font-medium text-[#183F60] underline underline-offset-2"
                      >
                        {t("signupContinueOnboarding")}
                      </Link>
                    </div>
                  ) : null}
                </div>
              ) : null}

              <div ref={stepPanelRef} key={step}>
                {step === 0 ? (
                  <div className="space-y-4">
                    <p
                      data-gsap-welcome
                      className="font-mono text-[11px] font-medium uppercase tracking-[0.2em] text-[#183F60]"
                    >
                      {t("signupEyebrow")}
                    </p>
                    <h1
                      data-gsap-welcome
                      className="font-sans text-[clamp(1.9rem,3.3vw,2.6rem)] font-bold leading-[1.12] tracking-[-0.03em] text-[#000000]"
                    >
                      {t("signupStep1Welcome")}
                    </h1>
                    <p
                      data-gsap-welcome
                      className="max-w-sm text-[14px] leading-relaxed text-[#111111]/70"
                    >
                      {t("signupStep1Sub")}
                    </p>
                    <div data-gsap-welcome className="pt-2">
                      <Button
                        type="button"
                        onClick={() => void handleNextStep()}
                        className="h-11 w-full rounded-[10px] bg-[#111111] text-[14px] font-medium text-[#ffffff] hover:bg-[#183F60]"
                      >
                        <span>{tCommon("next")}</span>
                        <ArrowRight className="h-4 w-4" aria-hidden="true" />
                      </Button>
                    </div>
                  </div>
                ) : null}

                {step === 1 ? (
                  <div className="space-y-4">
                    <div>
                      <p className="text-[13px] font-medium text-[#111111]/65">
                        {t("stepCounter", { current: 2, total: TOTAL_STEPS })}
                      </p>
                      <h1 className="mt-1 font-sans text-[clamp(1.65rem,2.8vw,2.15rem)] font-bold leading-[1.12] tracking-[-0.03em] text-[#000000]">
                        {t("signupStep2Heading")}
                      </h1>
                    </div>

                    <div className="space-y-3">
                      <div>
                        <label
                          htmlFor="signup-name"
                          className="mb-1 block text-[12px] font-medium text-[#111111]/75"
                        >
                          {t("signupNameLabel")}
                        </label>
                        <Input
                          id="signup-name"
                          autoComplete="name"
                          placeholder={t("signupNamePlaceholder")}
                          hasError={Boolean(errors.full_name)}
                          onKeyDown={handleStepKeyDown}
                          className="h-11 rounded-[10px] border-transparent bg-[#f1f3f5] px-4 text-[14px] text-[#111111] placeholder:text-[#111111]/45 focus-visible:border-[#183F60]/40 focus-visible:bg-[#ffffff]"
                          {...form.register("full_name")}
                        />
                        {errors.full_name ? (
                          <p className="mt-1 text-[12px] text-danger-text">
                            {errors.full_name.message}
                          </p>
                        ) : null}
                      </div>

                      <div>
                        <label
                          htmlFor="signup-email"
                          className="mb-1 block text-[12px] font-medium text-[#111111]/75"
                        >
                          {t("signupEmailLabel")}
                        </label>
                        <Input
                          id="signup-email"
                          type="email"
                          autoComplete="email"
                          placeholder={t("signupEmailPlaceholder")}
                          hasError={Boolean(errors.email)}
                          onKeyDown={handleStepKeyDown}
                          className="h-11 rounded-[10px] border-transparent bg-[#f1f3f5] px-4 text-[14px] text-[#111111] placeholder:text-[#111111]/45 focus-visible:border-[#183F60]/40 focus-visible:bg-[#ffffff]"
                          {...form.register("email")}
                        />
                        {errors.email ? (
                          <p className="mt-1 text-[12px] text-danger-text">
                            {errors.email.message}
                          </p>
                        ) : null}
                      </div>

                      <div>
                        <span className="mb-1.5 block text-[12px] font-medium text-[#111111]/75">
                          {t("signupRoleLabel")}
                        </span>
                        <div
                          role="radiogroup"
                          aria-label={t("signupRoleLabel")}
                          className="grid grid-cols-2 gap-2.5"
                        >
                          {(
                            [
                              {
                                value: "student",
                                label: t("signupStudent"),
                                hint: t("signupStudentHint"),
                                Icon: GraduationCap,
                              },
                              {
                                value: "professional",
                                label: t("signupProfessional"),
                                hint: t("signupProfHint"),
                                Icon: Briefcase,
                              },
                            ] as const
                          ).map(({ value, label, hint, Icon }) => {
                            const selected = roleType === value;
                            return (
                              <button
                                key={value}
                                type="button"
                                role="radio"
                                aria-checked={selected}
                                onClick={() =>
                                  form.setValue("role_type", value, { shouldValidate: true })
                                }
                                className={`flex min-h-[44px] cursor-pointer flex-col items-start rounded-[10px] border px-3 py-2.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#183F60] ${
                                  selected
                                    ? "border-[#183F60] bg-[#eaf4e6]/70 text-[#183F60]"
                                    : "border-[#111111]/12 bg-[#f1f3f5]/70 text-[#111111] hover:border-[#183F60]/40"
                                }`}
                              >
                                <Icon className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                                <span className="mt-1.5 text-[13px] font-semibold leading-tight">
                                  {label}
                                </span>
                                <span className="mt-0.5 text-[11px] text-[#111111]/60">
                                  {hint}
                                </span>
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    </div>

                    <Button
                      type="button"
                      onClick={() => void handleNextStep()}
                      className="h-11 w-full rounded-[10px] bg-[#111111] text-[14px] font-medium text-[#ffffff] hover:bg-[#183F60]"
                    >
                      <span>{tCommon("next")}</span>
                      <ArrowRight className="h-4 w-4" aria-hidden="true" />
                    </Button>
                  </div>
                ) : null}

                {step === 2 ? (
                  <div className="space-y-4">
                    <div>
                      <p className="text-[13px] font-medium text-[#111111]/65">
                        {t("stepCounter", { current: 3, total: TOTAL_STEPS })}
                      </p>
                      <h1 className="mt-1 font-sans text-[clamp(1.65rem,2.8vw,2.15rem)] font-bold leading-[1.12] tracking-[-0.03em] text-[#000000]">
                        {t("signupStep3Heading")}
                      </h1>
                    </div>

                    <div className="space-y-3">
                      <div>
                        <label
                          htmlFor="signup-password"
                          className="mb-1 block text-[12px] font-medium text-[#111111]/75"
                        >
                          {t("signupPasswordLabel")}
                        </label>
                        <PasswordInput
                          id="signup-password"
                          autoComplete="new-password"
                          placeholder={t("signupPasswordPlaceholder")}
                          hasError={Boolean(errors.password)}
                          onKeyDown={handleStepKeyDown}
                          className="h-11 rounded-[10px] border-transparent bg-[#f1f3f5] px-4 text-[14px] text-[#111111] placeholder:text-[#111111]/45 focus-visible:border-[#183F60]/40 focus-visible:bg-[#ffffff]"
                          {...form.register("password")}
                        />
                        {errors.password ? (
                          <p className="mt-1 text-[12px] text-danger-text">
                            {errors.password.message}
                          </p>
                        ) : null}
                      </div>

                      <div>
                        <label
                          htmlFor="signup-confirm-password"
                          className="mb-1 block text-[12px] font-medium text-[#111111]/75"
                        >
                          {t("signupConfirmLabel")}
                        </label>
                        <PasswordInput
                          id="signup-confirm-password"
                          autoComplete="new-password"
                          placeholder={t("signupConfirmPlaceholder")}
                          hasError={Boolean(errors.confirm_password)}
                          onKeyDown={handleStepKeyDown}
                          className="h-11 rounded-[10px] border-transparent bg-[#f1f3f5] px-4 text-[14px] text-[#111111] placeholder:text-[#111111]/45 focus-visible:border-[#183F60]/40 focus-visible:bg-[#ffffff]"
                          {...form.register("confirm_password")}
                        />
                        {errors.confirm_password ? (
                          <p className="mt-1 text-[12px] text-danger-text">
                            {errors.confirm_password.message}
                          </p>
                        ) : null}
                      </div>
                    </div>

                    <Button
                      type="button"
                      onClick={() => void handleNextStep()}
                      className="h-11 w-full rounded-[10px] bg-[#111111] text-[14px] font-medium text-[#ffffff] hover:bg-[#183F60]"
                    >
                      <span>{tCommon("next")}</span>
                      <ArrowRight className="h-4 w-4" aria-hidden="true" />
                    </Button>
                  </div>
                ) : null}

                {step === 3 ? (
                  <div className="space-y-4">
                    <div>
                      <p className="text-[13px] font-medium text-[#111111]/65">
                        {t("stepCounter", { current: 4, total: TOTAL_STEPS })}
                      </p>
                      <h1 className="mt-1 font-sans text-[clamp(1.65rem,2.8vw,2.15rem)] font-bold leading-[1.12] tracking-[-0.03em] text-[#000000]">
                        {t("signupStep4Heading")}
                      </h1>
                    </div>

                    {/* Optional Resume Picker */}
                    <div
                      onDragOver={(event) => {
                        event.preventDefault();
                        setDragActive(true);
                      }}
                      onDragLeave={() => setDragActive(false)}
                      onDrop={handleDrop}
                      className={`rounded-[12px] border border-dashed p-3.5 transition-colors ${
                        dragActive
                          ? "border-[#183F60] bg-[#eaf4e6]/70"
                          : "border-[#183F60]/25 bg-[#f1f3f5]/70"
                      }`}
                    >
                      <input
                        ref={fileInputRef}
                        id="signup-resume-input"
                        type="file"
                        accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                        onChange={handleFileChange}
                        className="sr-only"
                        aria-label={t("signupStep3Title")}
                      />

                      {resumeFile ? (
                        <div className="flex items-center justify-between gap-3">
                          <div className="flex min-w-0 items-center gap-2.5">
                            <FileCheck2
                              className="h-5 w-5 shrink-0 text-[#183F60]"
                              aria-hidden="true"
                            />
                            <div className="min-w-0">
                              <p className="truncate text-[13px] font-semibold text-[#111111]">
                                {resumeFile.name}
                              </p>
                              <p className="text-[11px] text-[#111111]/60">
                                {t("signupResumeReady", { size: formatFileSize(resumeFile.size) })}
                              </p>
                            </div>
                          </div>
                          <button
                            type="button"
                            onClick={() => {
                              setResumeFile(null);
                              setResumeError(null);
                            }}
                            aria-label={t("signupRemoveFile")}
                            className="inline-flex h-10 w-10 shrink-0 cursor-pointer items-center justify-center rounded-md text-[#111111]/65 hover:bg-[#111111]/10 hover:text-[#111111]"
                          >
                            <X className="h-4 w-4" aria-hidden="true" />
                          </button>
                        </div>
                      ) : (
                        <div className="flex flex-col items-start justify-between gap-2.5 sm:flex-row sm:items-center">
                          <div className="flex items-center gap-2.5">
                            <FileUp
                              className="h-5 w-5 shrink-0 text-[#183F60]"
                              aria-hidden="true"
                            />
                            <div>
                              <p className="text-[13px] font-semibold text-[#111111]">
                                {t("signupStep3Title")}
                              </p>
                              <p className="text-[11px] text-[#111111]/65">
                                {t("signupResumeHint")}
                              </p>
                            </div>
                          </div>
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => fileInputRef.current?.click()}
                            className="min-h-[44px] shrink-0 border-[#183F60]/25 bg-[#ffffff] text-[#111111] hover:bg-[#eaf4e6]"
                          >
                            {t("signupChooseFile")}
                          </Button>
                        </div>
                      )}
                    </div>

                    {resumeError ? (
                      <p role="alert" className="text-[12px] text-danger-text">
                        {resumeError}
                      </p>
                    ) : null}

                    {/* Two separate single-sentence consent checkboxes with respective hyperlinks */}
                    <div className="space-y-2.5 rounded-[12px] border border-[#183F60]/15 bg-[#f1f3f5]/60 p-3.5">
                      <Controller
                        control={form.control}
                        name="consent_accepted"
                        render={({ field }) => (
                          <div>
                            <div className="flex items-start gap-2.5">
                              <Checkbox
                                id="signup-privacy-consent"
                                checked={field.value}
                                onCheckedChange={(checked) => field.onChange(checked === true)}
                                className="mt-0.5"
                              />
                              <label
                                htmlFor="signup-privacy-consent"
                                className="cursor-pointer text-[12px] leading-snug text-[#111111]/85"
                              >
                                {t.rich("signupPrivacyRich", {
                                  privacyLink: (chunks) => (
                                    <Link
                                      href="/privacy"
                                      target="_blank"
                                      rel="noopener noreferrer"
                                      className="font-semibold text-[#183F60] underline underline-offset-2"
                                    >
                                      {chunks}
                                    </Link>
                                  ),
                                })}
                              </label>
                            </div>
                            {errors.consent_accepted ? (
                              <p className="mt-1 pl-7 text-[11px] text-danger-text">
                                {errors.consent_accepted.message}
                              </p>
                            ) : null}
                          </div>
                        )}
                      />

                      <Controller
                        control={form.control}
                        name="terms_accepted"
                        render={({ field }) => (
                          <div>
                            <div className="flex items-start gap-2.5">
                              <Checkbox
                                id="signup-terms-consent"
                                checked={field.value}
                                onCheckedChange={(checked) => field.onChange(checked === true)}
                                className="mt-0.5"
                              />
                              <label
                                htmlFor="signup-terms-consent"
                                className="cursor-pointer text-[12px] leading-snug text-[#111111]/85"
                              >
                                {t.rich("signupTermsRich", {
                                  termsLink: (chunks) => (
                                    <Link
                                      href="/terms"
                                      target="_blank"
                                      rel="noopener noreferrer"
                                      className="font-semibold text-[#183F60] underline underline-offset-2"
                                    >
                                      {chunks}
                                    </Link>
                                  ),
                                })}
                              </label>
                            </div>
                            {errors.terms_accepted ? (
                              <p className="mt-1 pl-7 text-[11px] text-danger-text">
                                {errors.terms_accepted.message}
                              </p>
                            ) : null}
                          </div>
                        )}
                      />
                    </div>

                    <Button
                      type="submit"
                      disabled={isSubmitting}
                      className="h-11 w-full rounded-[10px] bg-[#111111] text-[14px] font-medium text-[#ffffff] hover:bg-[#183F60]"
                    >
                      <span>{isSubmitting ? (submitLabel ?? t("signupCreating")) : tCommon("next")}</span>
                      <ArrowRight className="h-4 w-4" aria-hidden="true" />
                    </Button>
                  </div>
                ) : null}
              </div>
            </form>
          </div>

          {/* Bottom black Monogram Logo + black GetSwydd wordmark lockup matching Login */}
          <div className="flex items-center gap-3 pt-2">
            <Image
              src="/Interlocking getSwydd Monogram Logo.png"
              alt={tCommon("brandName")}
              width={1670}
              height={942}
              priority
              className="h-auto w-9 shrink-0 select-none brightness-0"
            />
            <span lang="en" className="text-[20px] font-bold tracking-[-0.04em] text-[#000000]">
              {tCommon("brandName")}
            </span>
            <span className="hidden border-l border-[#000000]/15 pl-3 text-[11px] leading-[1.3] text-[#000000]/65 sm:inline-block">
              {t("brandSloganLine1")}
              <br />
              {t("brandSloganLine2")}
            </span>
          </div>
        </section>
      </div>
    </main>
  );
}
