"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

export function useUnsavedChangesGuard(isDirty: boolean) {
  const router = useRouter();
  const [pendingHref, setPendingHref] = useState<string | null>(null);

  useEffect(() => {
    if (!isDirty) return;

    function handleBeforeUnload(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = "";
    }

    function handleDocumentClick(event: MouseEvent) {
      if (
        event.defaultPrevented ||
        event.button !== 0 ||
        event.metaKey ||
        event.ctrlKey ||
        event.shiftKey ||
        event.altKey
      ) {
        return;
      }
      const target = event.target;
      if (!(target instanceof Element)) return;
      const anchor = target.closest("a[href]");
      if (!(anchor instanceof HTMLAnchorElement)) return;
      if (anchor.target === "_blank" || anchor.hasAttribute("download")) return;

      const rawHref = anchor.getAttribute("href");
      if (!rawHref || rawHref.startsWith("#")) return;

      const nextUrl = new URL(anchor.href, window.location.href);
      if (nextUrl.origin !== window.location.origin) return;
      const currentRelative = `${window.location.pathname}${window.location.search}`;
      const nextRelative = `${nextUrl.pathname}${nextUrl.search}`;
      if (nextRelative === currentRelative) return;

      event.preventDefault();
      event.stopPropagation();
      setPendingHref(nextRelative);
    }

    window.addEventListener("beforeunload", handleBeforeUnload);
    document.addEventListener("click", handleDocumentClick, true);
    return () => {
      window.removeEventListener("beforeunload", handleBeforeUnload);
      document.removeEventListener("click", handleDocumentClick, true);
    };
  }, [isDirty]);

  const cancelLeave = useCallback(() => {
    setPendingHref(null);
  }, []);

  const confirmLeave = useCallback(() => {
    const dest = pendingHref;
    setPendingHref(null);
    if (dest) {
      router.push(dest);
    }
  }, [pendingHref, router]);

  return {
    dialogOpen: pendingHref !== null,
    cancelLeave,
    confirmLeave,
  };
}
