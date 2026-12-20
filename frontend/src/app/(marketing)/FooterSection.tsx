"use client";

import { useEffect, useRef } from "react";
import Image from "next/image";
import { useRouter } from "next/navigation";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { LogIn } from "lucide-react";
import { useReducedMotion } from "motion/react";
import { useTranslations } from "next-intl";

import { LanguageSwitcher } from "@/components/language-switcher";
import Heatwave from "./Heatwave";
import SpecularButton from "./SpecularButton";

/**
 * Full-bleed dark inverted-Heatwave closing footer (`#site-footer`) matching the
 * centered `GetSwydd helps you / Adapt, Evolve` lockup, chameleon typography,
 * plain bottom-left corner, and logo + Copyright 2026 on the bottom right.
 */
export function FooterSection() {
  const t = useTranslations("landing");
  const router = useRouter();
  const footerRef = useRef<HTMLElement>(null);
  const headlineRef = useRef<HTMLHeadingElement>(null);
  const ctaRef = useRef<HTMLDivElement>(null);
  const shouldReduceMotion = useReducedMotion();

  useEffect(() => {
    gsap.registerPlugin(ScrollTrigger);
    const root = footerRef.current;
    const headline = headlineRef.current;
    const cta = ctaRef.current;
    if (!root || !headline || !cta) return;

    const mm = gsap.matchMedia();

    mm.add("(prefers-reduced-motion: no-preference)", () => {
      const ctx = gsap.context(() => {
        gsap.fromTo(
          [headline, cta],
          { y: 24, opacity: 0 },
          {
            y: 0,
            opacity: 1,
            stagger: 0.1,
            duration: 0.75,
            ease: "power2.out",
            scrollTrigger: {
              trigger: root,
              start: "top 75%",
              once: true,
            },
          },
        );
      }, root);

      return () => ctx.revert();
    });

    return () => mm.revert();
  }, []);

  return (
    <footer
      id="site-footer"
      ref={footerRef}
      aria-label={t("footerAriaLabel")}
      className="relative isolate flex h-[100dvh] min-h-[560px] w-full flex-col items-center justify-center overflow-hidden bg-[#183F60] px-6 text-center"
    >
      {/* Inverted Heatwave canvas background (no z-index so mix-blend-mode blends directly with canvas) */}
      <div className="pointer-events-auto absolute inset-0">
        <Heatwave
          colors={["#ffffffff", "#b9e3df", "#65bed0", "#277ea3", "#183F60"]}
          backgroundColor="#183F60ff"
          source="bottom"
          originX={0.5}
          originY={0.18}
          spacing={1}
          spread={1.08}
          heat={1}
          speed={1}
          intro={false}
          dpr={1}
          paused={Boolean(shouldReduceMotion)}
          mouseInteraction={true}
          clickWave={true}
        />
      </div>

      {/* Centered big chameleon headline + Get Started CTA (no transform/z wrapper blocking mix-blend-mode) */}
      <div className="pointer-events-none flex max-w-5xl flex-col items-center gap-7 sm:gap-9">
        <h2
          ref={headlineRef}
          style={{ mixBlendMode: "difference" }}
          className="relative text-[clamp(2.5rem,6.8vw,6.25rem)] font-bold leading-[0.98] tracking-[-0.04em] text-[#ffffff]"
        >
          {t("footerHeadlineLine1")}
          <br />
          {t("footerHeadlineLine2")}
        </h2>

        <div ref={ctaRef} className="pointer-events-auto relative z-10 flex flex-col items-center gap-4">
          <SpecularButton
            size="md"
            radius={18}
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
            onClick={() => router.push("/login")}
          >
            <LogIn className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
            {t("heroCta")}
          </SpecularButton>
          <LanguageSwitcher compact className="bg-[#ffffff]/90 text-[#183F60]" />
        </div>
      </div>

      {/* Bottom-left kept completely plain; logo + Copyright 2026 on bottom-right in chameleon */}
      <div
        style={{ mixBlendMode: "difference" }}
        className="pointer-events-none absolute bottom-5 right-6 flex items-center gap-3 text-[#ffffff] sm:bottom-8 sm:right-10"
      >
        <Image
          src="/Interlocking getSwydd Monogram Logo.png"
          alt={t("logoAlt")}
          width={1670}
          height={942}
          className="h-auto w-9 invert select-none sm:w-11"
        />
        <span className="text-xs font-medium tracking-[-0.01em] sm:text-sm">
          {t("footerCopyright")}
        </span>
      </div>
    </footer>
  );
}
