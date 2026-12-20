"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import Image from "next/image";
import Link from "next/link";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { ArrowLeft } from "lucide-react";
import { useTranslations } from "next-intl";

import { LanguageSwitcher } from "@/components/language-switcher";

export interface LegalTimelineItem {
  code: string;
  title: string;
  body: ReactNode;
}

interface LegalTimelineShellProps {
  eyebrow: string;
  headingLines: [string, string];
  subtitle: string;
  metaLabel: string;
  draftNotice: string;
  summaryBody?: string;
  backHref: string;
  backLabel: string;
  items: LegalTimelineItem[];
}

/**
 * Editorial GSAP-scrubbed two-column legal page shell matching `StudentTimelineSection`
 * on `#ffffff` with `#183F60` typography and a scrubbed vertical progress line.
 */
export function LegalTimelineShell({
  eyebrow,
  headingLines,
  subtitle,
  metaLabel,
  draftNotice,
  summaryBody,
  backHref,
  backLabel,
  items,
}: LegalTimelineShellProps) {
  const tLegal = useTranslations("legal");
  const tCommon = useTranslations("common");
  const sectionRef = useRef<HTMLElement>(null);
  const stepsListRef = useRef<HTMLDivElement>(null);
  const railFillRef = useRef<HTMLDivElement>(null);
  const stepRefs = useRef<(HTMLDivElement | null)[]>([]);
  const [activeIndex, setActiveIndex] = useState(0);

  useEffect(() => {
    gsap.registerPlugin(ScrollTrigger);
    const root = sectionRef.current;
    const stepsList = stepsListRef.current;
    const railFill = railFillRef.current;
    if (!root || !stepsList) return;

    const mm = gsap.matchMedia();

    mm.add("(prefers-reduced-motion: no-preference)", () => {
      const ctx = gsap.context(() => {
        if (railFill) {
          gsap.fromTo(
            railFill,
            { scaleY: 0, transformOrigin: "top center" },
            {
              scaleY: 1,
              ease: "none",
              scrollTrigger: {
                trigger: stepsList,
                start: "top 65%",
                end: "bottom 65%",
                scrub: true,
              },
            },
          );
        }

        stepRefs.current.forEach((stepEl, index) => {
          if (!stepEl) return;

          gsap.fromTo(
            stepEl,
            { y: 14 },
            {
              y: 0,
              duration: 0.6,
              ease: "power2.out",
              scrollTrigger: {
                trigger: stepEl,
                start: "top 82%",
                once: true,
              },
            },
          );

          ScrollTrigger.create({
            trigger: stepEl,
            start: "top 65%",
            end: "bottom 40%",
            onEnter: () => setActiveIndex(index),
            onEnterBack: () => setActiveIndex(index),
          });
        });
      }, root);

      return () => ctx.revert();
    });

    mm.add("(prefers-reduced-motion: reduce)", () => {
      const ctx = gsap.context(() => {
        stepRefs.current.forEach((stepEl, index) => {
          if (!stepEl) return;
          ScrollTrigger.create({
            trigger: stepEl,
            start: "top 65%",
            end: "bottom 40%",
            onEnter: () => setActiveIndex(index),
            onEnterBack: () => setActiveIndex(index),
          });
        });
      }, root);

      return () => ctx.revert();
    });

    return () => mm.revert();
  }, []);

  return (
    <div className="min-h-screen overflow-x-clip bg-[#ffffff] text-[#183F60]">
      <header className="border-b border-[#183F60]/12 bg-[#ffffff]">
        <div className="mx-auto flex min-h-[68px] max-w-6xl flex-wrap items-center justify-between gap-2 px-4 py-2 sm:px-10 lg:px-12">
          <Link
            href="/"
            className="inline-flex min-h-[44px] items-center gap-2 text-[#183F60] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#277ea3]"
          >
            <Image
              src="/Interlocking getSwydd Monogram Logo.png"
              alt={tCommon("brandName")}
              width={1670}
              height={942}
              className="h-auto w-7 shrink-0 brightness-0 select-none sm:w-8"
            />
            <span lang="en" className="font-sans text-[17px] font-bold tracking-[-0.04em] text-[#183F60] sm:text-[19px]">
              {tCommon("brandName")}
            </span>
          </Link>

          <div className="flex flex-wrap items-center gap-2 sm:gap-3">
            <LanguageSwitcher compact />
            <Link
              href={backHref}
              className="inline-flex min-h-[44px] items-center gap-1.5 text-[13px] font-medium text-[#183F60] transition-opacity hover:opacity-75 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#277ea3] sm:text-[14px]"
            >
              <ArrowLeft className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{backLabel}</span>
            </Link>
          </div>
        </div>
      </header>

      <main id="main-content" tabIndex={-1}>
        {summaryBody ? (
          <div className="mx-auto max-w-6xl px-6 pt-6 sm:px-10 lg:px-12">
            <div
              role="region"
              aria-label={tLegal("summaryBannerTitle")}
              className="rounded-[12px] border border-[#183F60]/20 bg-[#eaf4e6]/80 p-4 text-[#183F60]"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-[14px] font-semibold">{tLegal("summaryBannerTitle")}</p>
                <span className="rounded-full bg-[#183F60] px-2.5 py-0.5 text-[11px] font-medium text-[#ffffff]">
                  {tLegal("englishBindingBadge")}
                </span>
              </div>
              <p className="mt-1.5 text-[13px] leading-relaxed text-[#183F60]/90">
                {summaryBody}
              </p>
            </div>
          </div>
        ) : null}
        <section
          ref={sectionRef}
          aria-labelledby="legal-timeline-heading"
          className="relative bg-[#ffffff] py-16 text-[#183F60] sm:py-28"
        >
          <div className="mx-auto max-w-6xl px-6 sm:px-10 lg:px-12">
            <div className="grid grid-cols-1 gap-16 lg:grid-cols-12 lg:gap-12">
              {/* Sticky Left Column */}
              <div className="lg:col-span-5 lg:sticky lg:top-24 lg:self-start">
                <p className="font-mono text-[11px] font-medium uppercase tracking-[0.22em] text-[#183F60]/80">
                  {eyebrow}
                </p>

                <h1
                  id="legal-timeline-heading"
                  className="mt-4 text-[clamp(2.75rem,5.4vw,4.5rem)] font-extrabold uppercase leading-[0.94] tracking-[-0.04em] text-[#183F60]"
                >
                  {headingLines[0]}
                  <br />
                  {headingLines[1]}
                </h1>

                <div className="mt-7 h-px w-8 bg-[#183F60]/25" aria-hidden="true" />

                <p className="mt-5 max-w-[300px] text-sm leading-relaxed text-[#183F60]/80">
                  {subtitle}
                </p>

                <p className="mt-3 font-mono text-[11px] uppercase tracking-[0.14em] text-[#183F60]/80">
                  {metaLabel}
                </p>

                <div
                  role="note"
                  className="mt-6 max-w-xs rounded-[10px] border border-[#183F60]/15 bg-[#eaf4e6]/70 px-4 py-3 text-[13px] leading-relaxed text-[#183F60]"
                >
                  <strong>{tLegal("draftBadge")}</strong> {draftNotice}
                </div>
              </div>

              {/* Right Column With Single Clean GSAP Vertical Progress Line */}
              <div
                  ref={stepsListRef}
                  lang="en"
                  className="relative pl-8 sm:pl-12 lg:col-span-7 lg:pl-16"
                >
                <div
                  className="pointer-events-none absolute bottom-4 left-0 top-1 w-[1.5px] bg-[#183F60]/12"
                  aria-hidden="true"
                >
                  <div ref={railFillRef} className="h-full w-full bg-[#183F60]" />
                </div>

                <div className="space-y-20 sm:space-y-28">
                  {items.map((item, index) => {
                    const isActive = index === activeIndex;
                    return (
                      <div
                        key={item.code}
                        ref={(el) => {
                          stepRefs.current[index] = el;
                        }}
                        data-timeline-step={item.code}
                        className="max-w-xl"
                      >
                        <p
                          className={`font-mono text-[11px] font-medium uppercase tracking-[0.18em] transition-colors duration-300 ${
                            isActive ? "text-[#1a5c7a]" : "text-[#183F60]/85"
                          }`}
                        >
                          {item.code}
                        </p>
                        <h2 className="mt-2.5 text-[clamp(1.6rem,3.1vw,2.45rem)] font-extrabold uppercase leading-[1.04] tracking-[-0.03em] text-[#183F60]">
                          {item.title}
                        </h2>
                        <div className="mt-3.5 max-w-lg break-words text-sm leading-relaxed text-[#183F60]/85 sm:text-base [&_code]:break-all">
                          {item.body}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}
