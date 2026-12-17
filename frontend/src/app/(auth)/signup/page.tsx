"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { ArrowLeft, ArrowRight } from "lucide-react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import Image from "next/image";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, type CSSProperties, type KeyboardEvent } from "react";
import { Controller, useForm } from "react-hook-form";
import * as z from "zod";

import Heatwave from "@/app/(marketing)/Heatwave";
import SpecularButton from "@/app/(marketing)/SpecularButton";
import { PasswordInput } from "@/components/password-input";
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
type ViewportTier = "mobile" | "desktop";

const SIGNUP_PROMPT_TOKENS = {
  "--surface": "#ffffff",
  "--surface-muted": "#f1f3f5",
  "--border": "rgba(24, 63, 96, 0.16)",
  "--text": "#111111",
  "--text-muted": "rgba(17, 17, 17, 0.65)",
  "--accent": "#ffffff",
  "--accent-fg": "#183F60",
} as CSSProperties;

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
  const shouldReduceMotion = useReducedMotion();
  const [nextPath, setNextPath] = useState("/dashboard");
  const [step, setStep] = useState<0 | 1>(0);
  const [serverError, setServerError] = useState<string | null>(null);
  const [tier, setTier] = useState<ViewportTier>("desktop");

  useEffect(() => {
    const update = () => {
      setTier(window.innerWidth < 768 ? "mobile" : "desktop");
    };
    update();
    const ro = new ResizeObserver(update);
    ro.observe(document.documentElement);
    return () => ro.disconnect();
  }, []);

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

  async function handleNextStep() {
    const isValidName = await form.trigger("full_name");
    if (isValidName) {
      setServerError(null);
      setStep(1);
    }
  }

  function handleNameKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Enter") {
      event.preventDefault();
      void handleNextStep();
    }
  }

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
    <main
      style={SIGNUP_PROMPT_TOKENS}
      className="relative isolate flex min-h-[100dvh] w-full flex-col justify-between overflow-hidden bg-[#ffffff] px-5 py-4 text-[#ffffff] sm:px-10 sm:py-7"
    >
      <Suspense fallback={null}>
        <NextPathSync onChange={setNextPath} />
      </Suspense>

      {/* Bottom-to-top full-viewport Heatwave matching Login page (no dull blue veil) */}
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

      {/* Top Navigation */}
      <header className="relative z-10 mx-auto flex w-full max-w-6xl items-center justify-between gap-4 [text-shadow:0_2px_12px_rgba(10,30,48,0.85),0_1px_3px_rgba(10,30,48,0.9)]">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-[#ffffff] transition-opacity hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#ffffff]"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          <span>Back</span>
        </Link>

        <div className="flex items-center gap-5">
          <Link
            href="/login"
            className="text-sm font-medium text-[#ffffff] transition-opacity hover:opacity-80 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#ffffff]"
          >
            Log in
          </Link>
          <Link
            href="/"
            className="font-sans text-lg font-bold tracking-[-0.04em] text-[#ffffff] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#ffffff]"
          >
            GetSwydd
          </Link>
        </div>
      </header>

      {/* Center Stepper Prompt Area (no card, floating prompt inputs directly on Heatwave) */}
      <div className="relative z-10 mx-auto my-auto flex w-full max-w-2xl flex-col items-center py-2 sm:py-5">
        <form onSubmit={form.handleSubmit(onSubmit)} className="w-full" noValidate>
          {serverError ? (
            <div
              role="alert"
              className="mb-5 rounded-xl border border-danger/40 bg-[#3a121b]/85 px-4 py-3 text-sm text-[#ffd6dc] backdrop-blur-md"
            >
              {serverError}
            </div>
          ) : null}

          <AnimatePresence mode="wait">
            {step === 0 ? (
              <motion.div
                key="signup-step-name"
                initial={shouldReduceMotion ? false : { opacity: 0, y: 12 }}
                animate={{ opacity: 1, y: 0 }}
                exit={shouldReduceMotion ? undefined : { opacity: 0, x: -24 }}
                transition={{ duration: 0.28, ease: [0.22, 1, 0.36, 1] }}
                className="w-full"
              >
                <label
                  htmlFor="signup-name"
                  className="block text-[clamp(1.5rem,3.6vw,2.5rem)] font-bold leading-[1.1] tracking-[-0.03em] text-[#ffffff] [text-shadow:0_2px_14px_rgba(16,46,71,0.58),0_1px_3px_rgba(16,46,71,0.72)]"
                >
                  Enter Username / Full name
                </label>

                <div className="mt-5 flex flex-col gap-3 sm:flex-row sm:items-center">
                  <Input
                    id="signup-name"
                    autoComplete="name"
                    placeholder="Aarav Sharma"
                    hasError={Boolean(errors.full_name)}
                    onKeyDown={handleNameKeyDown}
                    className="h-12 flex-1 rounded-xl border-transparent bg-[#ffffff] px-4 text-base text-[#111111] placeholder:text-[#111111]/45 shadow-[0_18px_45px_rgba(16,46,71,0.28)] focus-visible:ring-2 focus-visible:ring-[#b9e3df] sm:h-14"
                    {...form.register("full_name")}
                  />

                  <SpecularButton
                    type="button"
                    size={tier === "mobile" ? "sm" : "md"}
                    radius={14}
                    tint="#102e47"
                    tintOpacity={0.78}
                    blur={12}
                    textColor="#eaf4e6"
                    lineColor="#ffffff"
                    baseColor="#277ea3"
                    intensity={1}
                    idleIntensity={0.35}
                    shineSize={10}
                    shineFade={34}
                    thickness={1.2}
                    glow={1}
                    followMouse
                    proximity={250}
                    onClick={handleNextStep}
                    className="h-12 shrink-0 sm:h-14"
                  >
                    <span>Next</span>
                    <ArrowRight className="h-4 w-4" aria-hidden="true" />
                  </SpecularButton>
                </div>

                <div
                  role="progressbar"
                  aria-label="Signup progress"
                  aria-valuemin={1}
                  aria-valuemax={2}
                  aria-valuenow={1}
                  className="mt-3.5 h-1.5 w-full overflow-hidden rounded-full bg-[#102e47]/45 ring-1 ring-white/25 backdrop-blur-sm"
                >
                  <div
                    className="h-full rounded-full bg-[#ffffff] transition-all duration-300 ease-out"
                    style={{ width: "50%" }}
                  />
                </div>

                {errors.full_name ? (
                  <p className="mt-2.5 text-sm font-medium text-[#ffd6dc]">
                    {errors.full_name.message}
                  </p>
                ) : null}
              </motion.div>
            ) : (
              <motion.div
                key="signup-step-credentials"
                initial={shouldReduceMotion ? false : { opacity: 0, x: 24 }}
                animate={{ opacity: 1, x: 0 }}
                exit={shouldReduceMotion ? undefined : { opacity: 0, x: 24 }}
                transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}
                className="w-full space-y-3 sm:space-y-4"
              >
                <div>
                  <h1 className="text-[clamp(1.35rem,3.4vw,2.35rem)] font-bold leading-[1.1] tracking-[-0.03em] text-[#ffffff] [text-shadow:0_2px_14px_rgba(16,46,71,0.58),0_1px_3px_rgba(16,46,71,0.72)]">
                    Enter mail &amp; password
                  </h1>
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 sm:gap-4">
                  <div className="flex flex-col gap-1.5 sm:gap-2">
                    <label
                      htmlFor="signup-email"
                      className="text-sm font-semibold tracking-[-0.01em] text-[#ffffff] [text-shadow:0_2px_12px_rgba(10,30,48,0.85),0_1px_3px_rgba(10,30,48,0.9)]"
                    >
                      Enter mail
                    </label>
                    <Input
                      id="signup-email"
                      type="email"
                      autoComplete="email"
                      placeholder="aarav@college.edu.in"
                      hasError={Boolean(errors.email)}
                      className="h-11 rounded-xl border-transparent bg-[#ffffff] px-4 text-sm text-[#111111] placeholder:text-[#111111]/45 shadow-[0_14px_34px_rgba(16,46,71,0.24)] focus-visible:ring-2 focus-visible:ring-[#b9e3df] sm:h-12"
                      {...form.register("email")}
                    />
                    {errors.email ? (
                      <p className="text-xs font-medium text-[#ffd6dc]">{errors.email.message}</p>
                    ) : null}
                  </div>

                  <div className="flex flex-col gap-1.5 sm:gap-2">
                    <label
                      htmlFor="signup-password"
                      className="text-sm font-semibold tracking-[-0.01em] text-[#ffffff] [text-shadow:0_2px_12px_rgba(10,30,48,0.85),0_1px_3px_rgba(10,30,48,0.9)]"
                    >
                      Password
                    </label>
                    <PasswordInput
                      id="signup-password"
                      autoComplete="new-password"
                      placeholder="At least 8 characters"
                      hasError={Boolean(errors.password)}
                      className="h-11 rounded-xl border-transparent bg-[#ffffff] px-4 text-sm text-[#111111] placeholder:text-[#111111]/45 shadow-[0_14px_34px_rgba(16,46,71,0.24)] focus-visible:ring-2 focus-visible:ring-[#b9e3df] sm:h-12"
                      {...form.register("password")}
                    />
                    {errors.password ? (
                      <p className="text-xs font-medium text-[#ffd6dc]">
                        {errors.password.message}
                      </p>
                    ) : null}
                  </div>
                </div>

                <div
                  role="progressbar"
                  aria-label="Signup progress"
                  aria-valuemin={1}
                  aria-valuemax={2}
                  aria-valuenow={2}
                  className="h-1.5 w-full overflow-hidden rounded-full bg-[#102e47]/45 ring-1 ring-white/25 backdrop-blur-sm"
                >
                  <div
                    className="h-full rounded-full bg-[#ffffff] transition-all duration-300 ease-out"
                    style={{ width: "100%" }}
                  />
                </div>

                {/* Required Data Processing Notice & Consent */}
                <div className="rounded-xl border border-white/20 bg-[#102e47]/70 p-3 backdrop-blur-md sm:p-4">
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
                          className="mt-0.5 border-white/60 data-[state=checked]:bg-[#65bed0] data-[state=checked]:text-[#183F60]"
                        />
                        <label
                          id="signup-consent-text"
                          htmlFor="signup-consent"
                          className="cursor-pointer text-[11px] leading-[1.4] text-[#ffffff]/85 sm:text-[12px] sm:leading-[1.5]"
                        >
                          I agree to GetSwydd extracting my skills, education, projects, and work
                          experience from my uploaded resume to match me with internships and
                          jobs. I understand that resume parsing, job re-ranking, and pasted-posting
                          extraction run via <strong className="text-[#ffffff]">Groq</strong> (with
                          Zero Data Retention enabled), semantic matching runs locally on
                          GetSwydd&apos;s servers, and{" "}
                          <strong className="text-[#ffffff]">Google Gemini</strong> is blocked for
                          real user data on the free tier. My contact details are excluded from
                          matching prompts, and optional Apply Kit details are encrypted at rest.
                          GetSwydd never stores government IDs, date of birth, gender, religion, or
                          photos. Unconfirmed resumes expire after 30 days, inactive matches expire
                          after 90 days, and confirmed profiles stay until deleted.{" "}
                          <Link
                            href="/privacy"
                            className="font-medium text-[#b9e3df] underline-offset-2 hover:underline"
                          >
                            Read privacy notice
                          </Link>
                          .
                        </label>
                      </div>
                    )}
                  />
                  {errors.consent_accepted ? (
                    <p className="mt-2 text-xs font-medium text-[#ffd6dc]">
                      {errors.consent_accepted.message}
                    </p>
                  ) : null}
                </div>

                <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                  <button
                    type="button"
                    onClick={() => setStep(0)}
                    className="inline-flex items-center gap-1.5 text-sm font-medium text-[#ffffff] [text-shadow:0_2px_12px_rgba(10,30,48,0.85),0_1px_3px_rgba(10,30,48,0.9)] transition-opacity hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#ffffff]"
                  >
                    <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                    <span>Edit name</span>
                  </button>

                  <SpecularButton
                    type="submit"
                    disabled={isSubmitting}
                    size={tier === "mobile" ? "sm" : "md"}
                    radius={14}
                    tint="#102e47"
                    tintOpacity={0.78}
                    blur={12}
                    textColor="#eaf4e6"
                    lineColor="#ffffff"
                    baseColor="#277ea3"
                    intensity={1}
                    idleIntensity={0.35}
                    shineSize={10}
                    shineFade={34}
                    thickness={1.2}
                    glow={1}
                    followMouse
                    proximity={250}
                  >
                    {isSubmitting ? "Creating account..." : "Create account"}
                  </SpecularButton>
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </form>
      </div>

      {/* Large Centered Bottom Monogram */}
      <footer className="relative z-10 mx-auto flex w-full max-w-6xl items-center justify-center pt-2 sm:pt-4">
        <Image
          src="/Interlocking getSwydd Monogram Logo.png"
          alt="GetSwydd logo"
          width={1670}
          height={942}
          className="h-auto w-40 shrink-0 invert drop-shadow-[0_4px_18px_rgba(10,30,48,0.88)] select-none sm:w-56 md:w-72 lg:w-80"
        />
      </footer>
    </main>
  );
}
