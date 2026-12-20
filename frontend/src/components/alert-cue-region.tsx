"use client";

import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { ARIA_ANNOUNCE_EVENT, stopVoicePlayback } from "@/lib/alert-cues";

export function AlertCueRegion() {
  const pathname = usePathname();
  const isInitialMount = useRef(true);
  const [politeText, setPoliteText] = useState("");
  const [assertiveText, setAssertiveText] = useState("");

  useEffect(() => {
    function handleAnnounce(ev: Event) {
      const custom = ev as CustomEvent<{ message: string; politeness: "polite" | "assertive" }>;
      if (!custom.detail?.message) return;
      if (custom.detail.politeness === "assertive") {
        setAssertiveText("");
        requestAnimationFrame(() => setAssertiveText(custom.detail.message));
      } else {
        setPoliteText("");
        requestAnimationFrame(() => setPoliteText(custom.detail.message));
      }
    }
    window.addEventListener(ARIA_ANNOUNCE_EVENT, handleAnnounce);
    return () => window.removeEventListener(ARIA_ANNOUNCE_EVENT, handleAnnounce);
  }, []);

  // Cancel any active speech synthesis and move keyboard focus to the page h1 on route change
  useEffect(() => {
    stopVoicePlayback();
    if (isInitialMount.current) {
      isInitialMount.current = false;
      return;
    }
    const raf = requestAnimationFrame(() => {
      const heading = document.querySelector<HTMLElement>("main h1, h1");
      if (!heading) return;
      if (!heading.hasAttribute("tabindex")) {
        heading.setAttribute("tabindex", "-1");
      }
      heading.focus({ preventScroll: true });
    });
    return () => cancelAnimationFrame(raf);
  }, [pathname]);

  return (
    <>
      <div role="status" aria-live="polite" aria-atomic="true" className="sr-only">
        {politeText}
      </div>
      <div role="alert" aria-live="assertive" aria-atomic="true" className="sr-only">
        {assertiveText}
      </div>
    </>
  );
}
