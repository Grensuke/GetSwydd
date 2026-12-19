"use client";

import {
  Bell,
  Bookmark,
  Briefcase,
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
import { useEffect, useState, type ReactNode } from "react";

import { ThemeToggle } from "@/components/theme-toggle";
import Grainient from "@/components/grainient";
import { Button } from "@/components/ui/button";
import { apiClient, extractApiError, type UserPublic } from "@/lib/api-client";
import { cn } from "@/lib/utils";

const SIDE_NAV_ITEMS = [
  { href: "/dashboard", label: "Home", icon: Home },
  { href: "/matches", label: "Pool listings", icon: Briefcase },
  { href: "/search", label: "Search", icon: Search },
  { href: "/saved", label: "Saved", icon: Bookmark },
  { href: "/tracker", label: "Tracker", icon: Kanban },
  { href: "/notifications", label: "Alerts", icon: Bell },
  { href: "/profile", label: "Profile", icon: FileUser },
  { href: "/settings", label: "Settings", icon: Settings },
] as const;

const MOBILE_NAV_ITEMS = [
  { href: "/dashboard", label: "Home", icon: Home },
  { href: "/matches", label: "Matches", icon: Briefcase },
  { href: "/search", label: "Search", icon: Search },
  { href: "/saved", label: "Saved", icon: Bookmark },
  { href: "/tracker", label: "Tracker", icon: Kanban },
  { href: "/notifications", label: "Alerts", icon: Bell },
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

function MobileBrand() {
  return (
    <Link
      href="/dashboard"
      className="inline-flex items-center gap-2 rounded-xl font-sans text-[16px] font-semibold tracking-[-0.03em] text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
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
      <span>GetSwydd</span>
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
  const pathname = usePathname();
  const router = useRouter();
  const [unreadOverride, setUnreadOverride] = useState<{ base: number; value: number } | null>(
    null,
  );
  const unreadCount =
    unreadOverride !== null && unreadOverride.base === initialUnreadCount
      ? unreadOverride.value
      : initialUnreadCount;
  const [resending, setResending] = useState(false);
  const [resendFeedback, setResendFeedback] = useState<{
    kind: "success" | "error";
    text: string;
  } | null>(null);
  const [signingOut, setSigningOut] = useState(false);

  useEffect(() => {
    function handleUnreadEvent(ev: Event) {
      const custom = ev as CustomEvent<number>;
      if (typeof custom.detail === "number" && custom.detail >= 0) {
        setUnreadOverride({ base: initialUnreadCount, value: custom.detail });
      }
    }
    window.addEventListener(NOTIFICATIONS_UNREAD_EVENT, handleUnreadEvent);
    return () => window.removeEventListener(NOTIFICATIONS_UNREAD_EVENT, handleUnreadEvent);
  }, [initialUnreadCount]);

  useEffect(() => {
    let active = true;
    async function syncUnreadCount() {
      try {
        const res = await apiClient.GET("/api/v1/notifications", {
          params: { query: { limit: 1, offset: 0 } },
        });
        if (
          active &&
          res?.response?.ok &&
          res.data &&
          typeof res.data.unread_count === "number"
        ) {
          setUnreadOverride({ base: initialUnreadCount, value: res.data.unread_count });
        }
      } catch {
        // Ignore silent background badge refresh errors cleanly.
      }
    }
    void syncUnreadCount();
    return () => {
      active = false;
    };
  }, [pathname, initialUnreadCount]);

  async function handleResendVerification() {
    setResending(true);
    setResendFeedback(null);
    const { data, error, response } = await apiClient.POST("/api/v1/auth/resend-verification", {
      body: { email: initialUser.email },
    });
    setResending(false);
    if (error || !response.ok) {
      const parsed = extractApiError(error, response.status);
      setResendFeedback({ kind: "error", text: parsed.message });
      return;
    }
    setResendFeedback({
      kind: "success",
      text: data?.message ?? "Verification email sent. Check your inbox.",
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
        aria-label="Primary navigation"
        className="hidden shrink-0 flex-col items-center justify-between bg-[#ffffff] py-4 dark:bg-[#0b1521] md:flex md:w-[70px] lg:w-[76px]"
      >
        <div className="flex flex-col items-center gap-6">
          {/* Top Brand Mark */}
          <Link
            href="/dashboard"
            aria-label="GetSwydd Home"
            title="GetSwydd"
            className="inline-flex h-10 w-10 items-center justify-center rounded-full bg-[#183F60] text-[#ffffff] shadow-[0_6px_18px_rgba(24,63,96,0.18)] transition-transform hover:scale-105 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#183F60] dark:bg-[#65bed0]"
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
          <nav aria-label="Main navigation" className="flex flex-col items-center gap-2">
            {SIDE_NAV_ITEMS.map(({ href, label, icon: Icon }) => {
              const active = isRouteActive(pathname, href);
              return (
                <Link
                  key={href}
                  href={href}
                  aria-label={label}
                  title={label}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "relative inline-flex h-10 w-10 items-center justify-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#183F60] dark:focus-visible:ring-[#65bed0]",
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
                      <span className="sr-only"> unread</span>
                    </span>
                  ) : null}
                </Link>
              );
            })}
            {initialUser.role === "admin" ? (
              <Link
                href="/admin"
                aria-label="Admin"
                title="Admin"
                aria-current={isRouteActive(pathname, "/admin") ? "page" : undefined}
                className={cn(
                  "relative inline-flex h-10 w-10 items-center justify-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#183F60] dark:focus-visible:ring-[#65bed0]",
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

        {/* Bottom Utility Cluster: Theme Toggle, Sign Out, Initial Pill */}
        <div className="flex flex-col items-center gap-2.5">
          <ThemeToggle />

          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label="Sign out"
            title="Sign out"
            onClick={handleLogout}
            disabled={signingOut}
            className="h-9 w-9 rounded-full text-[#183F60]/70 hover:bg-[#183F60]/10 hover:text-[#183F60] dark:text-text-muted dark:hover:text-text"
          >
            <LogOut className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
          </Button>

          <Link
            href="/profile"
            aria-label={`Profile (${initialUser.full_name})`}
            title={`${initialUser.full_name} (${initialUser.email})`}
            className="inline-flex h-9 w-9 items-center justify-center rounded-full border border-[#183F60]/15 bg-[#eaf4e6] text-[13px] font-bold text-[#183F60] transition-colors hover:bg-[#b9e3df] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#183F60] dark:border-[#65bed0]/30 dark:bg-[#183F60] dark:text-[#eaf4e6]"
          >
            {userInitial}
          </Link>
        </div>
      </aside>

      {/* Mobile Top Bar */}
      <header className="sticky top-0 z-30 flex h-[60px] items-center justify-between border-b border-border bg-surface/95 px-4 backdrop-blur md:hidden">
        <MobileBrand />
        <div className="flex items-center gap-1">
          {initialUser.role === "admin" ? (
            <Link
              href="/admin"
              aria-label="Admin console"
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
            aria-label="Profile"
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
            aria-label="Settings"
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
            aria-label="Sign out"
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
                  <span className="font-medium">Verify your email address: </span>
                  <span className="text-[12px]">
                    Job alert emails are paused until you verify{" "}
                    <span className="break-all font-mono">{initialUser.email}</span>.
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
                  className="min-h-[36px] border-current bg-surface/80 text-warning-text hover:bg-surface"
                >
                  {resending ? "Sending..." : "Resend verification email"}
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

        <main className="w-full flex-1 p-2 pb-20 md:flex md:min-h-0 md:flex-col md:overflow-hidden md:p-0">
          {hasCustomGlassCanvas ? (
            children
          ) : (
            <section
              aria-label="Workspace canvas"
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

      {/* Mobile Bottom Tab Bar */}
      <nav
        aria-label="Mobile navigation"
        className="fixed inset-x-0 bottom-0 z-30 border-t border-border bg-surface/95 backdrop-blur md:hidden"
      >
        <div className="grid grid-cols-6 gap-0.5 px-1 py-1.5">
          {MOBILE_NAV_ITEMS.map(({ href, label, icon: Icon }) => {
            const active = isRouteActive(pathname, href);
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "flex min-h-[44px] flex-col items-center justify-center gap-0.5 rounded-[8px] px-0.5 py-1.5 text-[12px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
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
                      <span className="sr-only"> unread</span>
                    </span>
                  ) : null}
                </span>
                <span>{label}</span>
              </Link>
            );
          })}
        </div>
      </nav>
    </div>
  );
}
