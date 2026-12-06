"use client";

import {
  Bell,
  Bookmark,
  FileUser,
  Home,
  LogOut,
  MailWarning,
  Settings,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

import { BrandWordmark } from "@/components/brand-wordmark";
import { ThemeToggle } from "@/components/theme-toggle";
import { Button } from "@/components/ui/button";
import { apiClient, extractApiError, type UserPublic } from "@/lib/api-client";
import { cn } from "@/lib/utils";

const SIDEBAR_ITEMS = [
  { href: "/dashboard", label: "Dashboard", icon: Home },
  { href: "/saved", label: "Saved", icon: Bookmark },
  { href: "/notifications", label: "Notifications", icon: Bell },
  { href: "/profile", label: "Profile", icon: FileUser },
  { href: "/settings", label: "Settings", icon: Settings },
] as const;

const MOBILE_NAV_ITEMS = [
  { href: "/dashboard", label: "Home", icon: Home },
  { href: "/saved", label: "Saved", icon: Bookmark },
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

  return (
    <div className="flex min-h-screen flex-col bg-bg text-text md:flex-row">
      {/* Desktop Sidebar (240px) */}
      <aside className="hidden md:flex md:w-[240px] md:shrink-0 md:flex-col md:border-r md:border-border md:bg-surface">
        <div className="flex h-[64px] items-center justify-between border-b border-border px-5">
          <BrandWordmark href="/dashboard" size="sm" />
          <ThemeToggle />
        </div>

        <nav aria-label="Main navigation" className="flex-1 space-y-1 p-3">
          {SIDEBAR_ITEMS.map(({ href, label, icon: Icon }) => {
            const active = isRouteActive(pathname, href);
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "flex min-h-[44px] items-center gap-3 rounded-[8px] px-3 py-2 text-[14px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2 focus-visible:ring-offset-surface",
                  active
                    ? "bg-accent-soft text-accent"
                    : "text-text-muted hover:bg-surface-muted hover:text-text",
                )}
              >
                <Icon className="h-[18px] w-[18px] shrink-0" strokeWidth={1.75} aria-hidden="true" />
                <span className="flex-1 truncate">{label}</span>
                {href === "/notifications" && unreadCount > 0 ? (
                  <span
                    data-testid="sidebar-unread-badge"
                    className="inline-flex min-w-[20px] items-center justify-center rounded-full bg-accent px-1.5 py-0.5 font-mono text-[12px] font-medium leading-none text-accent-fg tabular-nums"
                  >
                    {formatBadgeCount(unreadCount)}
                    <span className="sr-only"> unread</span>
                  </span>
                ) : null}
              </Link>
            );
          })}
        </nav>

        <div className="border-t border-border p-4">
          <div className="mb-3 min-w-0">
            <p className="truncate text-[14px] font-medium text-text">{initialUser.full_name}</p>
            <p className="truncate text-[12px] text-text-muted">{initialUser.email}</p>
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="min-h-[44px] w-full justify-start gap-2"
            onClick={handleLogout}
            disabled={signingOut}
          >
            <LogOut className="h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
            <span>{signingOut ? "Signing out..." : "Sign out"}</span>
          </Button>
        </div>
      </aside>

      {/* Mobile Top Bar */}
      <header className="sticky top-0 z-30 flex h-[60px] items-center justify-between border-b border-border bg-surface px-4 md:hidden">
        <BrandWordmark href="/dashboard" size="sm" />
        <div className="flex items-center gap-1">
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
      <div className="flex min-w-0 flex-1 flex-col">
        {!initialUser.email_verified ? (
          <div
            role="status"
            className="border-b border-border bg-warning-soft px-4 py-3 text-warning-text sm:px-6 lg:px-8"
          >
            <div className="mx-auto flex max-w-[1120px] flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-start gap-2.5 sm:items-center">
                <MailWarning className="mt-0.5 h-5 w-5 shrink-0 sm:mt-0" strokeWidth={1.75} aria-hidden="true" />
                <div className="text-[14px] leading-snug">
                  <p className="font-medium">Verify your email address</p>
                  <p className="text-[12px]">
                    Job alert emails are paused until you verify <span className="font-mono">{initialUser.email}</span>.
                  </p>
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
                  {resending ? "Sending..." : "Resend verification email"}
                </Button>
              </div>
            </div>
            {resendFeedback ? (
              <p
                aria-live="polite"
                className={cn(
                  "mx-auto mt-2 max-w-[1120px] text-[12px] font-medium",
                  resendFeedback.kind === "error" ? "text-danger-text" : "text-success-text",
                )}
              >
                {resendFeedback.text}
              </p>
            ) : null}
          </div>
        ) : null}

        <main className="mx-auto w-full max-w-[1120px] flex-1 px-4 py-6 pb-24 sm:px-6 md:px-8 md:py-8 md:pb-8">
          {children}
        </main>
      </div>

      {/* Mobile Bottom Tab Bar */}
      <nav
        aria-label="Mobile navigation"
        className="fixed inset-x-0 bottom-0 z-30 border-t border-border bg-surface/95 backdrop-blur md:hidden"
      >
        <div className="grid grid-cols-4 gap-1 px-2 py-1.5">
          {MOBILE_NAV_ITEMS.map(({ href, label, icon: Icon }) => {
            const active = isRouteActive(pathname, href);
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "flex min-h-[44px] flex-col items-center justify-center gap-0.5 rounded-[8px] px-2 py-1.5 text-[12px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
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
