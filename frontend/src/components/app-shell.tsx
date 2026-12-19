"use client";

import {
  Bell,
  Bookmark,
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
import { Button } from "@/components/ui/button";
import { apiClient, extractApiError, type UserPublic } from "@/lib/api-client";
import { cn } from "@/lib/utils";

const TOP_NAV_ITEMS = [
  { href: "/dashboard", label: "Home", icon: Home },
  { href: "/search", label: "Search", icon: Search },
  { href: "/saved", label: "Saved", icon: Bookmark },
  { href: "/tracker", label: "Tracker", icon: Kanban },
  { href: "/notifications", label: "Alerts", icon: Bell },
  { href: "/profile", label: "Profile", icon: FileUser },
  { href: "/settings", label: "Settings", icon: Settings },
] as const;

const MOBILE_NAV_ITEMS = [
  { href: "/dashboard", label: "Home", icon: Home },
  { href: "/search", label: "Search", icon: Search },
  { href: "/saved", label: "Saved", icon: Bookmark },
  { href: "/tracker", label: "Tracker", icon: Kanban },
  { href: "/notifications", label: "Alerts", icon: Bell },
  { href: "/profile", label: "Profile", icon: FileUser },
] as const;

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

function AppShellBrand({ compact = false }: { compact?: boolean }) {
  return (
    <Link
      href="/dashboard"
      className={cn(
        "inline-flex items-center rounded-xl font-sans font-semibold tracking-[-0.03em] text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
        compact ? "gap-2 text-[16px]" : "gap-2.5 py-1 pr-2 text-[17px]",
      )}
    >
      <span
        className={cn(
          "inline-flex items-center justify-center bg-[#183F60] dark:bg-[#eaf4e6]",
          compact ? "h-7 w-7 rounded-[8px]" : "h-8 w-8 rounded-[10px]",
        )}
      >
        <Image
          src="/Interlocking getSwydd Monogram Logo.png"
          alt=""
          width={1670}
          height={942}
          className={cn(
            "h-auto invert dark:invert-0 select-none",
            compact ? "w-4" : "w-5",
          )}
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
  const isDashboard = pathname === "/dashboard";

  return (
    <div
      className={cn(
        "min-h-screen bg-bg text-text",
        isDashboard ? "lg:flex lg:h-[100dvh] lg:min-h-0 lg:flex-col lg:overflow-hidden" : "",
      )}
    >
      {/* Desktop Top Floating Navigation Header */}
      <header className="sticky top-0 z-30 hidden shrink-0 border-b border-border/70 bg-bg/90 backdrop-blur-md lg:block">
        <div className="mx-auto flex h-[64px] w-full items-center justify-between gap-2 px-4 lg:gap-4 lg:px-7">
          <div className="flex shrink-0 items-center">
            <AppShellBrand />
          </div>

          <nav
            aria-label="Main navigation"
            className="flex min-w-0 items-center gap-0.5 rounded-full border border-border/80 bg-surface p-1 shadow-[0_2px_10px_rgba(24,63,96,0.05)] lg:gap-1"
          >
            {TOP_NAV_ITEMS.map(({ href, label }) => {
              const active = isRouteActive(pathname, href);
              return (
                <Link
                  key={href}
                  href={href}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "inline-flex min-h-[34px] items-center gap-1.5 rounded-full px-2.5 py-1 text-[13px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent lg:px-3.5",
                    active
                      ? "bg-[#183F60] text-[#eaf4e6] dark:bg-[#65bed0] dark:text-[#0b1c2c]"
                      : "text-text-muted hover:text-text",
                  )}
                >
                  <span>{label}</span>
                  {href === "/notifications" && unreadCount > 0 ? (
                    <span
                      data-testid="sidebar-unread-badge"
                      className={cn(
                        "inline-flex min-w-[18px] items-center justify-center rounded-full px-1.5 py-0.5 font-mono text-[11px] font-semibold leading-none tabular-nums",
                        active
                          ? "bg-[#65bed0] text-[#0b1c2c] dark:bg-[#183F60] dark:text-[#eaf4e6]"
                          : "bg-accent text-accent-fg",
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
                aria-current={isRouteActive(pathname, "/admin") ? "page" : undefined}
                className={cn(
                  "inline-flex min-h-[34px] items-center gap-1.5 rounded-full px-2.5 py-1 text-[13px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent lg:px-3.5",
                  isRouteActive(pathname, "/admin")
                    ? "bg-[#183F60] text-[#eaf4e6] dark:bg-[#65bed0] dark:text-[#0b1c2c]"
                    : "text-text-muted hover:text-text",
                )}
              >
                <ShieldCheck className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                <span>Admin</span>
              </Link>
            ) : null}
          </nav>

          <div className="flex shrink-0 items-center gap-2">
            <Link
              href="/dashboard#quick-match-search"
              className="hidden h-9 items-center gap-2 rounded-full border border-border/80 bg-surface px-3.5 text-[12px] text-text-muted shadow-[0_1px_4px_rgba(24,63,96,0.03)] transition-colors hover:text-text lg:inline-flex"
            >
              <Search className="h-3.5 w-3.5 shrink-0 text-[#277ea3]" strokeWidth={1.75} aria-hidden="true" />
              <span>Search openings...</span>
            </Link>

            <Link
              href="/notifications"
              aria-label="Notifications"
              className="relative inline-flex h-9 w-9 items-center justify-center rounded-full border border-border/80 bg-surface text-text-muted transition-colors hover:text-text"
            >
              <Bell className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
              {unreadCount > 0 ? (
                <span
                  aria-hidden="true"
                  className="absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-[#277ea3] dark:bg-[#65bed0]"
                />
              ) : null}
            </Link>

            <ThemeToggle />

            <div className="flex items-center gap-1.5 rounded-full border border-border/80 bg-surface py-1 pl-1.5 pr-1">
              <span
                title={`${initialUser.full_name} (${initialUser.email})`}
                className="inline-flex h-7 w-7 items-center justify-center rounded-full bg-[#b9e3df] text-[12px] font-bold text-[#183F60] dark:bg-[#65bed0] dark:text-[#0b1c2c]"
              >
                {userInitial}
              </span>
              <span className="hidden max-w-[100px] truncate text-[12px] font-medium text-text xl:inline">
                {initialUser.full_name.split(/\s+/)[0]}
              </span>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label="Sign out"
                title="Sign out"
                onClick={handleLogout}
                disabled={signingOut}
                className="h-7 w-7 rounded-full text-text-muted hover:text-text"
              >
                <LogOut className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
              </Button>
            </div>
          </div>
        </div>
      </header>

      {/* Mobile / Tablet Top Bar */}
      <header className="sticky top-0 z-30 flex h-[60px] items-center justify-between border-b border-border bg-surface/95 px-4 backdrop-blur lg:hidden">
        <AppShellBrand compact />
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
      <div className={cn("flex min-w-0 flex-1 flex-col", isDashboard ? "lg:min-h-0" : "")}>
        {!initialUser.email_verified ? (
          <div
            role="status"
            className="shrink-0 border-b border-border bg-warning-soft px-4 py-2 text-warning-text sm:px-6 lg:px-7"
          >
            <div className="mx-auto flex w-full flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex min-w-0 items-start gap-2.5 sm:items-center">
                <MailWarning className="mt-0.5 h-4 w-4 shrink-0 sm:mt-0" strokeWidth={1.75} aria-hidden="true" />
                <div className="min-w-0 text-[13px] leading-snug">
                  <span className="font-medium">Verify your email address: </span>
                  <span className="text-[12px]">
                    Job alert emails are paused until you verify <span className="break-all font-mono">{initialUser.email}</span>.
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

        <main
          className={cn(
            "w-full flex-1 px-4 py-4 pb-24 sm:px-6 lg:px-7 lg:pb-8",
            isDashboard
              ? "lg:flex lg:min-h-0 lg:flex-col lg:overflow-hidden lg:py-4 lg:pb-4"
              : "mx-auto max-w-[1280px] md:py-6",
          )}
        >
          {children}
        </main>
      </div>

      {/* Mobile / Tablet Bottom Tab Bar */}
      <nav
        aria-label="Mobile navigation"
        className="fixed inset-x-0 bottom-0 z-30 border-t border-border bg-surface/95 backdrop-blur lg:hidden"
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
