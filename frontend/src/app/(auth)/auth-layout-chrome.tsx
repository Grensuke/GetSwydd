"use client";

import type { ReactNode } from "react";
import { usePathname } from "next/navigation";

import { BrandWordmark } from "@/components/brand-wordmark";
import { ThemeToggle } from "@/components/theme-toggle";

export function AuthLayoutChrome({ children }: { children: ReactNode }) {
  const pathname = usePathname();

  if (pathname === "/login" || pathname === "/signup") {
    return <>{children}</>;
  }

  return (
    <div className="flex min-h-screen flex-col bg-bg text-text">
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex h-[64px] max-w-[1120px] items-center justify-between px-4 sm:px-6">
          <BrandWordmark />
          <ThemeToggle />
        </div>
      </header>
      <main className="flex flex-1 items-center justify-center px-4 py-10 sm:px-6">
        <div className="w-full max-w-[440px]">{children}</div>
      </main>
    </div>
  );
}
