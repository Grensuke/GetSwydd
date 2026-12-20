"use client";

import {
  Bell,
  Bookmark,
  Briefcase,
  Compass,
  FileUser,
  Home,
  Kanban,
  LogOut,
  MailWarning,
  Search,
  Settings,
  ShieldCheck,
} from "lucide-react";
import Image from "next/image";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useLocale, useTranslations } from "next-intl";

import { CueToggleButton } from "@/components/cue-toggle-button";
import {
  FirstRunOnboarding,
  dispatchReplayOnboarding,
} from "@/components/first-run-onboarding";
import { LanguageSwitcher } from "@/components/language-switcher";
import { ThemeToggle } from "@/components/theme-toggle";
import Grainient from "@/components/grainient";
import { Button } from "@/components/ui/button";
import { triggerAlertCue } from "@/lib/alert-cues";
import { apiClient, extractApiError, type UserPublic } from "@/lib/api-client";
import { mapApiErrorToKey } from "@/lib/i18n/errors";
import { cn } from "@/lib/utils";

const SIDE_NAV_ITEMS = [
  { href: "/dashboard", key: "home", icon: Home },
  { href: "/matches", key: "poolListings", icon: Briefcase },
  { href: "/search", key: "search", icon: Search },
  { href: "/saved", key: "saved", icon: Bookmark },
  { href: "/tracker", key: "tracker", icon: Kanban },
  { href: "/notifications", key: "alerts", icon: Bell },
  { href: "/profile", key: "profile", icon: FileUser },
  { href: "/settings", key: "settings", icon: Settings },
] as const;

const MOBILE_NAV_ITEMS = [
  { href: "/dashboard", key: "home", icon: Home },
  { href: "/matches", key: "matchesShort", icon: Briefcase },
  { href: "/search", key: "search", icon: Search },
  { href: "/saved", key: "saved", icon: Bookmark },
  { href: "/tracker", key: "tracker", icon: Kanban },
  { href: "/notifications", key: "alerts", icon: Bell },
] as const;

const APP_GRAINIENT_COLORS = ["#ffffff", "#b9e3df", "#65bed0", "#277ea3", "#183f60"];

function isRouteActive(pathname: string, href: string): boolean {
  return pathname === href || pathname.startsWith(`${href}/`);
}

export const NOTIFICATIONS_UNREAD_EVENT = "getswydd:notifications-unread";

export function dispatchUnreadCountUpdate(count: number) {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent<number>(NOTIFICATIONS_UNREAD_EVENT, { detail: count }));
  }
}

function formatBadgeCount(count: number): string {
  return count > 99 ? "99+" : String(count);
}

function MobileBrand({ label }: { label: string }) {
  return (
    <Link
      href="/dashboard"
      className="inline-flex min-h-[44px] items-center gap-2 rounded-xl font-sans text-[16px] font-semibold tracking-[-0.03em] text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
    >
      <span className="inline-flex h-7 w-7 items-center justify-center rounded-[8px] bg-[#183F60] dark:bg-[#eaf4e6]">
        <Image
          src="/Interlocking getSwydd Monogram Logo.png"
          alt=""
          width={1670}
          height={942}
          className="h-auto w-4 invert dark:invert-0 select-none"
        />
      </span>
      <span lang="en">{label}</span>
    </Link>
  );
}

export function AppShell({
  initialUser,
  initialUnreadCount = 0,
  children,
}: {
  initialUser: UserPublic;
  initialUnreadCount?: number;
  children: ReactNode;
}) {
  const t = useTranslations("nav");
  const tCommon = useTranslations("common");
  const tCues = useTranslations("cues");
  const tErr = useTranslations("errors");
  const locale = useLocale();
  const pathname = usePathname();
  const router = useRouter();
  const [unreadOverride, setUnreadOverride] = useState<{ base: number; value: number } | null>(
    null,
  );
  const unreadCount =
    unreadOverride !== null && unreadOverride.base === initialUnreadCount
      ? unreadOverride.value
      : initialUnreadCount;
  const prevUnreadRef = useRef<number>(initialUnreadCount);
  const mountedPathRef = useRef<string | null>(null);
  const [resending, setResending] = useState(false);
  const [resendFeedback, setResendFeedback] = useState<{
    kind: "success" | "error";
    text: string;
  } | null>(null);
  const [signingOut, setSigningOut] = useState(false);

  // Move focus to the primary page heading after client navigation for keyboard/screen-reader parity.
  useEffect(() => {
    if (mountedPathRef.current === null) {
      mountedPathRef.current = pathname;
      return;
    }
    if (mountedPathRef.current === pathname) return;
    mountedPathRef.current = pathname;
    const raf = requestAnimationFrame(() => {
      const container = document.getElementById("main-content");
      const heading = container?.querySelector<HTMLElement>("h1") ?? container;
      if (heading) {
        if (!heading.hasAttribute("tabindex")) {
          heading.setAttribute("tabindex", "-1");
        }
        heading.focus({ preventScroll: true });
      }
    });
    return () => cancelAnimationFrame(raf);
  }, [pathname]);

  useEffect(() => {
    function handleUnreadEvent(ev: Event) {
      const custom = ev as CustomEvent<number>;
      if (typeof custom.detail === "number" && custom.detail >= 0) {
        prevUnreadRef.current = custom.detail;
        setUnreadOverride({ base: initialUnreadCount, value: custom.detail });
      }
    }
    window.addEventListener(NOTIFICATIONS_UNREAD_EVENT, handleUnreadEvent);
    return () => window.removeEventListener(NOTIFICATIONS_UNREAD_EVENT, handleUnreadEvent);
  }, [initialUnreadCount]);

  useEffect(() => {
    let active = true;
    async function syncUnreadCount(allowCue: boolean) {
      try {
        const res = await apiClient.GET("/api/v1/notifications", {
          params: { query: { limit: 3, offset: 0 } },
        });
        if (
          active &&
          res?.response?.ok &&
          res.data &&
          typeof res.data.unread_count === "number"
        ) {
          const nextCount = res.data.unread_count;
          const prevCount = prevUnreadRef.current;
          prevUnreadRef.current = nextCount;
          setUnreadOverride({ base: initialUnreadCount, value: nextCount });

          if (allowCue && nextCount > prevCount) {
            const newestUnread = (res.data.items ?? []).find((item) => !item.read_at);
            if (newestUnread) {
              const payload = (newestUnread.payload_json ?? {}) as Record<string, unknown>;
              const role = typeof payload.title === "string" ? payload.title : "Opening";
              const company = typeof payload.company === "string" ? payload.company : "GetSwydd";
              const isDeadline = newestUnread.kind === "deadline_reminder";
              const isStrongMatch =
                newestUnread.kind === "new_strong_match" ||
                newestUnread.kind === "saved_search_match";
              if (isDeadline || isStrongMatch) {
                const spoken = isDeadline
                  ? tCues("deadlineCueTemplate", {
                      role,
                      company,
                      when: String(payload.deadline_label ?? payload.closing_label ?? "").slice(0, 60),
                    })
                  : tCues("newMatchCueTemplate", {
                      role,
                      company,
                      score: String(payload.total_score ?? 80),
                    });
                triggerAlertCue({
                  type: isDeadline ? "deadline" : "new_match",
                  text: spoken,
                  locale,
                });
              }
            }
          }
        }
      } catch {
        // Ignore silent background badge refresh errors cleanly.
      }
    }
    void syncUnreadCount(false);
    const intervalId = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        void syncUnreadCount(true);
      }
    }, 45000);
    return () => {
      active = false;
      window.clearInterval(intervalId);
    };
  }, [pathname, initialUnreadCount, locale, tCues]);

  async function handleResendVerification() {
    setResending(true);
    setResendFeedback(null);
    const { error, response } = await apiClient.POST("/api/v1/auth/resend-verification", {
      body: { email: initialUser.email },
    });
    setResending(false);
    if (error || !response.ok) {
      const parsed = extractApiError(error, response.status);
      setResendFeedback({ kind: "error", text: tErr(mapApiErrorToKey(parsed.code, response.status)) });
      return;
    }
    setResendFeedback({
      kind: "success",
      text: t("verificationSent"),
    });
  }

  async function handleLogout() {
    setSigningOut(true);
    try {
      await apiClient.POST("/api/v1/auth/logout");
    } finally {
      router.replace("/login");
      router.refresh();
    }
  }

  const userInitial = initialUser.full_name.trim().charAt(0).toUpperCase() || "G";
  const hasCustomGlassCanvas = pathname === "/dashboard" || pathname === "/matches";

  return (
    <div className="min-h-screen bg-[#ffffff] text-text dark:bg-[#0b1521] md:flex md:h-[100dvh] md:min-h-0 md:overflow-hidden">
      {/* Desktop Left Thumb-Margin Side NavBar (wider left border rail) */}
      <aside
        aria-label={t("primaryNavLabel")}
        className="hidden shrink-0 flex-col items-center justify-between bg-[#ffffff] py-4 dark:bg-[#0b1521] md:flex md:w-[70px] lg:w-[76px]"
      >
        <div className="flex flex-col items-center gap-6">
          {/* Top Brand Mark */}
          <Link
            href="/dashboard"
            aria-label={tCommon("brandName")}
            title={tCommon("brandName")}
            className="inline-flex h-11 w-11 items-center justify-center rounded-full bg-[#183F60] text-[#ffffff] shadow-[0_6px_18px_rgba(24,63,96,0.18)] transition-transform hover:scale-105 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#183F60] dark:bg-[#65bed0]"
          >
            <Image
              src="/Interlocking getSwydd Monogram Logo.png"
              alt=""
              width={1670}
              height={942}
              className="h-auto w-5 invert dark:invert-0 select-none"
            />
          </Link>

          {/* Vertical Icon Stack */}
          <nav aria-label={t("mainNavLabel")} className="flex flex-col items-center gap-1.5">
            {SIDE_NAV_ITEMS.map(({ href, key, icon: Icon }) => {
              const active = isRouteActive(pathname, href);
              const label = t(key);
              return (
                <Link
                  key={href}
                  href={href}
                  aria-label={label}
                  title={label}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "relative inline-flex h-11 w-11 items-center justify-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#183F60] dark:focus-visible:ring-[#65bed0]",
                    active
                      ? "bg-[#183F60] text-[#ffffff] shadow-[0_6px_16px_rgba(24,63,96,0.2)] dark:bg-[#65bed0] dark:text-[#0b1c2c]"
                      : "text-[#183F60]/65 hover:bg-[#183F60]/10 hover:text-[#183F60] dark:text-text-muted dark:hover:bg-surface-muted dark:hover:text-text",
                  )}
                >
                  <Icon className="h-[18px] w-[18px]" strokeWidth={1.75} aria-hidden="true" />
                  {href === "/notifications" && unreadCount > 0 ? (
                    <span
                      data-testid="sidebar-unread-badge"
                      className={cn(
                        "absolute -right-1 -top-1 inline-flex min-w-[18px] items-center justify-center rounded-full px-1 py-0.5 font-mono text-[10px] font-semibold leading-none tabular-nums",
                        active
                          ? "bg-[#65bed0] text-[#0b1c2c] dark:bg-[#183F60] dark:text-[#eaf4e6]"
                          : "bg-[#183F60] text-[#ffffff] dark:bg-[#65bed0] dark:text-[#0b1c2c]",
                      )}
                    >
                      {formatBadgeCount(unreadCount)}
                      <span className="sr-only">
                        {" "}
                        {t("unreadCount", { count: unreadCount })}
                      </span>
                    </span>
                  ) : null}
                </Link>
              );
            })}
            {initialUser.role === "admin" ? (
              <Link
                href="/admin"
                aria-label={t("admin")}
                title={t("admin")}
                aria-current={isRouteActive(pathname, "/admin") ? "page" : undefined}
                className={cn(
                  "relative inline-flex h-11 w-11 items-center justify-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#183F60] dark:focus-visible:ring-[#65bed0]",
                  isRouteActive(pathname, "/admin")
                    ? "bg-[#183F60] text-[#ffffff] shadow-[0_6px_16px_rgba(24,63,96,0.2)] dark:bg-[#65bed0] dark:text-[#0b1c2c]"
                    : "text-[#183F60]/65 hover:bg-[#183F60]/10 hover:text-[#183F60] dark:text-text-muted dark:hover:bg-surface-muted dark:hover:text-text",
                )}
              >
                <ShieldCheck className="h-[18px] w-[18px]" strokeWidth={1.75} aria-hidden="true" />
              </Link>
            ) : null}
          </nav>
        </div>

        {/* Bottom Utility Cluster: Language, Voice/Sound Cue Toggle, Replay Guide, Theme, Sign Out, Initial Pill */}
        <div className="flex flex-col items-center gap-2">
          <LanguageSwitcher compact persistToAccount />
          <CueToggleButton />
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={t("replayOnboarding")}
            title={t("replayOnboarding")}
            onClick={dispatchReplayOnboarding}
            className="h-10 w-10 rounded-full text-[#183F60]/70 hover:bg-[#183F60]/10 hover:text-[#183F60] dark:text-text-muted dark:hover:text-text"
          >
            <Compass className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
          </Button>
          <ThemeToggle />

          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={t("signOut")}
            title={t("signOut")}
            onClick={handleLogout}
            disabled={signingOut}
            className="h-10 w-10 rounded-full text-[#183F60]/70 hover:bg-[#183F60]/10 hover:text-[#183F60] dark:text-text-muted dark:hover:text-text"
          >
            <LogOut className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
          </Button>

          <Link
            href="/profile"
            aria-label={t("profileTitle", { name: initialUser.full_name })}
            title={`${initialUser.full_name} (${initialUser.email})`}
            className="inline-flex h-10 w-10 items-center justify-center rounded-full border border-[#183F60]/15 bg-[#eaf4e6] text-[13px] font-bold text-[#183F60] transition-colors hover:bg-[#b9e3df] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#183F60] dark:border-[#65bed0]/30 dark:bg-[#183F60] dark:text-[#eaf4e6]"
          >
            {userInitial}
          </Link>
        </div>
      </aside>

      {/* Mobile Top Bar */}
      <header className="sticky top-0 z-30 flex min-h-[60px] flex-wrap items-center justify-between gap-2 border-b border-border bg-surface/95 px-3 py-1.5 backdrop-blur md:hidden">
        <MobileBrand label={tCommon("brandName")} />
        <div className="flex flex-wrap items-center justify-end gap-1">
          <LanguageSwitcher compact persistToAccount />
          <CueToggleButton />
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={t("replayOnboarding")}
            title={t("replayOnboarding")}
            onClick={dispatchReplayOnboarding}
            className="h-11 w-11 text-text-muted hover:text-text"
          >
            <Compass className="h-5 w-5" strokeWidth={1.75} aria-hidden="true" />
          </Button>
          {initialUser.role === "admin" ? (
            <Link
              href="/admin"
              aria-label={t("adminConsoleLabel")}
              className={cn(
                "inline-flex h-11 w-11 items-center justify-center rounded-[8px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
                isRouteActive(pathname, "/admin")
                  ? "bg-accent-soft text-accent"
                  : "text-text-muted hover:bg-surface-muted hover:text-text",
              )}
            >
              <ShieldCheck className="h-5 w-5" strokeWidth={1.75} aria-hidden="true" />
            </Link>
          ) : null}
          <Link
            href="/profile"
            aria-label={t("profile")}
            className={cn(
              "inline-flex h-11 w-11 items-center justify-center rounded-[8px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
              isRouteActive(pathname, "/profile")
                ? "bg-accent-soft text-accent"
                : "text-text-muted hover:bg-surface-muted hover:text-text",
            )}
          >
            <FileUser className="h-5 w-5" strokeWidth={1.75} aria-hidden="true" />
          </Link>
          <Link
            href="/settings"
            aria-label={t("settings")}
            className={cn(
              "inline-flex h-11 w-11 items-center justify-center rounded-[8px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
              isRouteActive(pathname, "/settings")
                ? "bg-accent-soft text-accent"
                : "text-text-muted hover:bg-surface-muted hover:text-text",
            )}
          >
            <Settings className="h-5 w-5" strokeWidth={1.75} aria-hidden="true" />
          </Link>
          <ThemeToggle />
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={t("signOut")}
            onClick={handleLogout}
            disabled={signingOut}
            className="h-11 w-11 text-text-muted hover:text-text"
          >
            <LogOut className="h-5 w-5" strokeWidth={1.75} aria-hidden="true" />
          </Button>
        </div>
      </header>

      {/* Main Content Area */}
      <div className="flex min-w-0 flex-1 flex-col md:min-h-0 md:py-3 md:pr-3">
        {!initialUser.email_verified ? (
          <div
            role="status"
            className="shrink-0 border border-border bg-warning-soft px-4 py-2 text-warning-text sm:px-6 md:mb-2 md:rounded-[14px]"
          >
            <div className="mx-auto flex w-full flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex min-w-0 items-start gap-2.5 sm:items-center">
                <MailWarning
                  className="mt-0.5 h-4 w-4 shrink-0 sm:mt-0"
                  strokeWidth={1.75}
                  aria-hidden="true"
                />
                <div className="min-w-0 text-[13px] leading-snug">
                  <span className="font-medium">{t("verifyBannerTitle")} </span>
                  <span className="text-[12px]">
                    {t("verifyBannerBody", { email: initialUser.email })}
                  </span>
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-3">
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={handleResendVerification}
                  disabled={resending}
                  className="min-h-[44px] border-current bg-surface/80 text-warning-text hover:bg-surface"
                >
                  {resending ? t("sending") : t("resendVerification")}
                </Button>
              </div>
            </div>
            {resendFeedback ? (
              <p
                aria-live="polite"
                className={cn(
                  "mx-auto mt-1.5 w-full text-[12px] font-medium",
                  resendFeedback.kind === "error" ? "text-danger-text" : "text-success-text",
                )}
              >
                {resendFeedback.text}
              </p>
            ) : null}
          </div>
        ) : null}

        <main
          id="main-content"
          tabIndex={-1}
          className="w-full flex-1 p-2 pb-20 md:flex md:min-h-0 md:flex-col md:overflow-hidden md:p-0 focus:outline-none"
        >
          {hasCustomGlassCanvas ? (
            children
          ) : (
            <section
              aria-label={t("workspaceCanvas")}
              className="app-glass-canvas relative isolate flex flex-1 flex-col overflow-hidden rounded-[var(--dash-radius)] border border-border/80 bg-surface shadow-[var(--shadow-float)] md:h-full md:min-h-0"
            >
              <div
                aria-hidden="true"
                className="pointer-events-none absolute inset-0 z-0 overflow-hidden rounded-[inherit]"
              >
                <Grainient
                  colors={APP_GRAINIENT_COLORS}
                  angle={214}
                  flow={2}
                  silk={0.63}
                  grainAmount={0.08}
                  speed={3}
                  contrast={1.06}
                  stir={1.45}
                  dpr={1}
                  clickSwirl={false}
                />
              </div>
              <div className="app-glass-scroll relative z-10 min-h-0 flex-1 overflow-y-auto overscroll-contain p-[var(--dash-pad)] [contain:layout_paint]">
                {children}
              </div>
            </section>
          )}
        </main>
      </div>

      {/* First-run / Replayable 5-step onboarding tour */}
      <FirstRunOnboarding initialCompletedAt={initialUser.onboarding_completed_at ?? null} />

      {/* Mobile Bottom Tab Bar */}
      <nav
        aria-label={t("mobileNavLabel")}
        className="fixed inset-x-0 bottom-0 z-30 border-t border-border bg-surface/95 backdrop-blur md:hidden"
      >
        <div className="grid grid-cols-6 gap-0.5 px-1 py-1.5">
          {MOBILE_NAV_ITEMS.map(({ href, key, icon: Icon }) => {
            const active = isRouteActive(pathname, href);
            const label = t(key);
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "flex min-h-[44px] flex-col items-center justify-center gap-0.5 rounded-[8px] px-0.5 py-1.5 text-[11px] font-medium leading-tight transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
                  active ? "bg-accent-soft text-accent" : "text-text-muted hover:text-text",
                )}
              >
                <span className="relative inline-flex">
                  <Icon className="h-[18px] w-[18px]" strokeWidth={1.75} aria-hidden="true" />
                  {href === "/notifications" && unreadCount > 0 ? (
                    <span
                      data-testid="mobile-unread-badge"
                      className="absolute -right-2.5 -top-1.5 inline-flex min-w-[18px] items-center justify-center rounded-full bg-accent px-1 font-mono text-[12px] font-medium leading-[16px] text-accent-fg tabular-nums"
                    >
                      {formatBadgeCount(unreadCount)}
                      <span className="sr-only">
                        {" "}
                        {t("unreadCount", { count: unreadCount })}
                      </span>
                    </span>
                  ) : null}
                </span>
                <span className="max-w-full truncate">{label}</span>
              </Link>
            );
          })}
        </div>
      </nav>
    </div>
  );
}
