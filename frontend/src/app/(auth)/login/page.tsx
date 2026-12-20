"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { ArrowLeft } from "lucide-react";
import Image from "next/image";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState, type CSSProperties } from "react";
import { useForm } from "react-hook-form";
import { useReducedMotion } from "motion/react";
import { useTranslations } from "next-intl";
import * as z from "zod";

import Heatwave from "@/app/(marketing)/Heatwave";
import { setLocaleCookieAction } from "@/app/actions/locale";
import { LanguageSwitcher } from "@/components/language-switcher";
import { PasswordInput } from "@/components/password-input";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { apiClient, extractApiError } from "@/lib/api-client";
import { mapApiErrorToKey } from "@/lib/i18n/errors";
import { sanitizeNextPath } from "@/lib/redirect";

type LoginValues = { email: string; password: string };

type ViewportTier = "mobile" | "desktop";

const FORM_LIGHT_TOKENS = {
  "--bg": "#ffffff",
  "--surface": "#ffffff",
  "--surface-muted": "#f1f3f5",
  "--border": "rgba(17, 17, 17, 0.12)",
  "--text": "#111111",
  "--text-muted": "rgba(17, 17, 17, 0.62)",
  "--accent": "#111111",
  "--accent-fg": "#ffffff",
  "--accent-soft": "#eef2f4",
} as CSSProperties;

function NextPathSync({
  onChange,
}: {
  onChange: (nextState: { path: string; explicit: boolean }) => void;
}) {
  const searchParams = useSearchParams();
  const rawNext = searchParams.get("next");
  useEffect(() => {
    const clean = sanitizeNextPath(rawNext, "/dashboard");
    onChange({ path: clean, explicit: Boolean(rawNext && rawNext.trim()) });
  }, [rawNext, onChange]);
  return null;
}

export default function LoginPage() {
  const t = useTranslations("auth");
  const tCommon = useTranslations("common");
  const tErr = useTranslations("errors");
  const router = useRouter();
  const shouldReduceMotion = useReducedMotion();
  const [nextTarget, setNextTarget] = useState<{ path: string; explicit: boolean }>({
    path: "/dashboard",
    explicit: false,
  });
  const [serverError, setServerError] = useState<string | null>(null);
  const [tier, setTier] = useState<ViewportTier>("desktop");

  const loginSchema = useMemo(
    () =>
      z.object({
        email: z.email(t("loginErrEmail")),
        password: z.string().min(1, t("loginErrPassword")),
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

  const form = useForm<LoginValues>({
    resolver: zodResolver(loginSchema),
    defaultValues: { email: "", password: "" },
  });

  async function onSubmit(values: LoginValues) {
    setServerError(null);
    const { data, error, response } = await apiClient.POST("/api/v1/auth/login", {
      body: values,
    });
    if (error) {
      const parsed = extractApiError(error, response.status);
      setServerError(tErr(mapApiErrorToKey(parsed.code, response.status)));
      return;
    }
    const cookieMatch =
      typeof document !== "undefined"
        ? /(?:^|;\s*)NEXT_LOCALE=([^;]+)/.exec(document.cookie)
        : null;
    const preLoginCookie = cookieMatch?.[1] ? decodeURIComponent(cookieMatch[1]) : null;
    if (preLoginCookie === "te" || preLoginCookie === "hi") {
      try {
        await apiClient.PATCH("/api/v1/me", { body: { ui_language: preLoginCookie } });
      } catch {
        // Non-blocking sync; keep active browser cookie.
      }
    } else if (
      data?.user?.ui_language === "en" ||
      data?.user?.ui_language === "te" ||
      data?.user?.ui_language === "hi"
    ) {
      await setLocaleCookieAction(data.user.ui_language);
    }
    const target =
      !nextTarget.explicit && data?.user?.role === "admin" ? "/admin" : nextTarget.path;
    router.push(target);
    router.refresh();
  }

  const { errors, isSubmitting } = form.formState;

  return (
    <main
      id="main-content"
      tabIndex={-1}
      style={FORM_LIGHT_TOKENS}
      className="relative isolate flex min-h-[100dvh] w-full items-center justify-center overflow-hidden bg-[#ffffff] px-4 py-6 text-[#111111] sm:px-8 sm:py-10"
    >
      {/* Full-viewport Heatwave background rising from the bottom edge across the entire screen on all devices */}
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

      {/* Centered floating rounded white split card matching the shared reference */}
      <div className="relative z-10 grid w-full max-w-[420px] grid-cols-1 overflow-hidden rounded-[24px] bg-[#ffffff] p-3 shadow-[0_32px_90px_rgba(16,46,71,0.28)] sm:p-4 md:max-w-[960px] md:grid-cols-[1.02fr_1fr]">
        {/* Left pane inside card (desktop/tablet): crisp Heatwave instead of static photo */}
        <div className="relative hidden min-h-[520px] overflow-hidden rounded-[18px] bg-[#ffffff] md:block lg:min-h-[560px]">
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

        {/* Right pane: ← Back, Language switcher, Login to / headline, muted inputs */}
        <section
          aria-label={t("loginSubmit")}
          className="flex flex-col justify-between px-4 py-5 sm:px-7 sm:py-6 md:px-9 md:py-7 lg:px-11 lg:py-8"
        >
          <Suspense fallback={null}>
            <NextPathSync onChange={setNextTarget} />
          </Suspense>

          {/* Top ← Back + Language Switcher */}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Link
              href="/"
              className="inline-flex min-h-[44px] items-center gap-1.5 text-[13px] font-medium text-[#111111]/80 transition-colors hover:text-[#111111] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#183F60]"
            >
              <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("back")}</span>
            </Link>
            <LanguageSwitcher compact />
          </div>

          {/* Center Headline + Form */}
          <div className="my-auto py-6 md:py-8">
            <p className="text-[14px] font-medium text-[#111111]/75">{t("loginEyebrow")}</p>
            <h1 className="mt-2 font-sans text-[clamp(1.85rem,3.2vw,2.5rem)] font-bold leading-[1.12] tracking-[-0.03em] text-[#000000]">
              {t("loginTitle")}
            </h1>

            <form
              onSubmit={form.handleSubmit(onSubmit)}
              className="mt-6 flex flex-col gap-3"
              noValidate
            >
              {serverError ? (
                <div
                  role="alert"
                  className="rounded-[10px] border border-danger/30 bg-danger-soft px-3.5 py-2.5 text-[13px] text-danger-text"
                >
                  {serverError}
                </div>
              ) : null}

              <div>
                <label htmlFor="login-email" className="sr-only">
                  {t("emailPlaceholder")}
                </label>
                <Input
                  id="login-email"
                  type="email"
                  autoComplete="email"
                  placeholder={t("emailPlaceholder")}
                  hasError={Boolean(errors.email)}
                  className="h-11 rounded-[10px] border-transparent bg-[#f1f3f5] px-4 text-[14px] text-[#111111] placeholder:text-[#111111]/45 focus-visible:border-[#183F60]/40 focus-visible:bg-[#ffffff]"
                  {...form.register("email")}
                />
                {errors.email ? (
                  <p className="mt-1 text-[12px] text-danger-text">{errors.email.message}</p>
                ) : null}
              </div>

              <div>
                <label htmlFor="login-password" className="sr-only">
                  {t("passwordPlaceholder")}
                </label>
                <PasswordInput
                  id="login-password"
                  autoComplete="current-password"
                  placeholder={t("passwordPlaceholder")}
                  hasError={Boolean(errors.password)}
                  className="h-11 rounded-[10px] border-transparent bg-[#f1f3f5] px-4 text-[14px] text-[#111111] placeholder:text-[#111111]/45 focus-visible:border-[#183F60]/40 focus-visible:bg-[#ffffff]"
                  {...form.register("password")}
                />
                {errors.password ? (
                  <p className="mt-1 text-[12px] text-danger-text">{errors.password.message}</p>
                ) : null}
              </div>

              <Button
                type="submit"
                disabled={isSubmitting}
                className="mt-1 h-11 w-full rounded-[10px] bg-[#111111] text-[14px] font-medium text-[#ffffff] hover:bg-[#183F60]"
              >
                {isSubmitting ? t("loggingIn") : t("loginSubmit")}
              </Button>

              <div className="mt-1 flex flex-wrap items-center justify-between gap-2 text-[12px] text-[#111111]/65">
                <p>
                  {t("noAccountPrompt")}{" "}
                  <Link href="/signup" className="font-medium text-[#183F60] underline hover:text-[#277ea3]">
                    {t("signUpLink")}
                  </Link>
                </p>
                <Link
                  href="/forgot-password"
                  className="font-medium text-[#111111]/75 hover:text-[#111111] hover:underline"
                >
                  {t("forgotPasswordLink")}
                </Link>
              </div>
            </form>
          </div>

          {/* Bottom black Monogram Logo + black GetSwydd wordmark lockup */}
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
            <span
              className="hidden border-l border-[#000000]/15 pl-3 text-[11px] leading-[1.3] text-[#000000]/65 sm:inline-block"
            >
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
