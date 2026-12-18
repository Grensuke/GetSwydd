"use client";

import { Fragment, useEffect, useRef } from "react";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import "./landing-sections.css";

interface StatementWord {
  text: string;
  accent?: boolean;
}

const STATEMENT_WORDS: StatementWord[] = [
  { text: "Built" },
  { text: "for" },
  { text: "students" },
  { text: "tired" },
  { text: "of" },
  { text: "blindly" },
  { text: "applying." },
  { text: "GetSwydd" },
  { text: "parses" },
  { text: "verified", accent: true },
  { text: "resume" },
  { text: "evidence,", accent: true },
  { text: "ranks" },
  { text: "every" },
  { text: "relevant", accent: true },
  { text: "internship" },
  { text: "by" },
  { text: "honest", accent: true },
  { text: "fit," },
  { text: "and" },
  { text: "puts" },
  { text: "the" },
  { text: "apply", accent: true },
  { text: "link" },
  { text: "first." },
];

interface CapabilityRow {
  number: string;
  title: string;
  description: string;
  tags: string[];
}

const CAPABILITIES: CapabilityRow[] = [
  {
    number: "01",
    title: "Adapt · Evidence-Verified Parsing",
    description:
      "Upload PDF or DOCX once. Every extracted skill, project, and graduation detail stays anchored to its exact source line while sensitive personal data is dropped at parse time.",
    tags: ["PDF & DOCX", "Line-Linked Proof", "PII Stripped"],
  },
  {
    number: "02",
    title: "Measure · Hybrid Fit Scoring",
    description:
      "Roles are scored deterministically across skill overlap, local CPU vector similarity, graduation batch eligibility, and INR stipend expectations — with transparent matched and missing-skill notes.",
    tags: ["Skill Graph", "Local ONNX RAG", "Honest Gaps"],
  },
  {
    number: "03",
    title: "Act Fast · Official Sources & Private Capture",
    description:
      "Discover roles from official Greenhouse/Lever career boards and Jobs by Adzuna, or capture Unstop/public pages privately with your Chrome extension click. We never scrape LinkedIn, Naukri, Internshala, or Unstop APIs.",
    tags: ["Official APIs", "Private Capture", "Original Apply"],
  },
];

const MARQUEE_TOP_ITEMS = [
  { label: "EVIDENCE PARSING", outlined: false },
  { label: "HYBRID MATCHING", outlined: true },
  { label: "PGVECTOR RANKING", outlined: false },
  { label: "SOURCE LABELLED", outlined: true },
  { label: "DIRECT APPLY", outlined: false },
  { label: "PRIVACY FIRST", outlined: true },
];

const MARQUEE_BOTTOM_ITEMS = [
  { label: "ATTRIBUTED SOURCES", outlined: true },
  { label: "HONEST FIT BANDS", outlined: false },
  { label: "DEADLINE NUDGES", outlined: true },
  { label: "LINE-LINKED SKILLS", outlined: false },
  { label: "INR STIPEND FILTER", outlined: true },
  { label: "BATCH ELIGIBILITY", outlined: false },
];

/**
 * Dark atmospheric intro section combining a scroll-scrubbed statement,
 * numbered capability rows with animated rules, and opposing kinetic marquees.
 */
export function StatementCapabilitiesSection() {
  const sectionRef = useRef<HTMLElement>(null);
  const statementRef = useRef<HTMLParagraphElement>(null);
  const marqueeWrapRef = useRef<HTMLDivElement>(null);
  const marqueeTopRef = useRef<HTMLDivElement>(null);
  const marqueeBottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    gsap.registerPlugin(ScrollTrigger);
    const root = sectionRef.current;
    if (!root) return;

    const mm = gsap.matchMedia();

    mm.add("(prefers-reduced-motion: no-preference)", () => {
      let topTween: gsap.core.Tween | null = null;
      let bottomTween: gsap.core.Tween | null = null;

      const baseSlowScale = 0.45;
      const maxFastScale = 14;
      let targetScale = baseSlowScale;
      let currentScale = baseSlowScale;

      const tickMarquee = () => {
        const dt = Math.min(gsap.ticker.deltaRatio(60) / 60, 0.05);
        targetScale += (baseSlowScale - targetScale) * Math.min(1, dt * 4.2);
        currentScale += (targetScale - currentScale) * Math.min(1, dt * 11);
        if (topTween) topTween.timeScale(currentScale);
        if (bottomTween) bottomTween.timeScale(currentScale);
      };

      const ctx = gsap.context(() => {
        const words = root.querySelectorAll<HTMLElement>("[data-stmt-word]");
        if (words.length > 0 && statementRef.current) {
          gsap.set(words, { color: "#7e9fb7", y: 6 });
          const statementTl = gsap.timeline({
            scrollTrigger: {
              trigger: statementRef.current,
              start: "top 82%",
              end: "bottom 42%",
              scrub: true,
              invalidateOnRefresh: true,
            },
          });
          words.forEach((word, index) => {
            statementTl.to(
              word,
              {
                color: word.dataset.accent === "true" ? "#65bed0" : "#eaf4e6",
                y: 0,
                duration: 0.45,
                ease: "none",
              },
              index * 0.08,
            );
          });
        }

        const lines = root.querySelectorAll<HTMLElement>("[data-cap-line]");
        lines.forEach((line) => {
          gsap.fromTo(
            line,
            { scaleX: 0, transformOrigin: "left center" },
            {
              scaleX: 1,
              duration: 0.75,
              ease: "power3.out",
              scrollTrigger: {
                trigger: line,
                start: "top 88%",
                once: true,
              },
            },
          );
        });

        const rows = root.querySelectorAll<HTMLElement>("[data-cap-row]");
        rows.forEach((row) => {
          gsap.fromTo(
            row,
            { y: 14 },
            {
              y: 0,
              duration: 0.65,
              ease: "power2.out",
              scrollTrigger: {
                trigger: row,
                start: "top 86%",
                once: true,
              },
            },
          );
        });

        if (marqueeTopRef.current) {
          topTween = gsap.to(marqueeTopRef.current, {
            xPercent: -50,
            duration: 30,
            ease: "none",
            repeat: -1,
          });
          topTween.timeScale(baseSlowScale);
        }

        if (marqueeBottomRef.current) {
          gsap.set(marqueeBottomRef.current, { xPercent: -50 });
          bottomTween = gsap.to(marqueeBottomRef.current, {
            xPercent: 0,
            duration: 32,
            ease: "none",
            repeat: -1,
          });
          bottomTween.timeScale(baseSlowScale);
        }

        // ScrollTrigger dedicated to the top & bottom marquee rows:
        // slow drift at rest / slow scroll, rapid acceleration on fast scroll
        if (marqueeWrapRef.current) {
          ScrollTrigger.create({
            trigger: marqueeWrapRef.current,
            start: "top bottom",
            end: "bottom top",
            onUpdate: (self) => {
              const absVelocity = Math.abs(self.getVelocity());
              const nextScale = Math.min(
                maxFastScale,
                baseSlowScale + absVelocity / 160,
              );
              if (nextScale > targetScale) {
                targetScale = nextScale;
              }
            },
          });
        }

        gsap.ticker.add(tickMarquee);
      }, root);

      return () => {
        gsap.ticker.remove(tickMarquee);
        ctx.revert();
      };
    });

    return () => mm.revert();
  }, []);

  return (
    <section
      id="capabilities"
      ref={sectionRef}
      aria-labelledby="capabilities-statement"
      className="relative overflow-hidden bg-[#183F60] text-[#eaf4e6] py-24 sm:py-32"
    >
      <div className="mx-auto max-w-6xl px-6 sm:px-10 lg:px-12">
        <div className="mb-10 flex items-center gap-3">
          <span
            className="inline-block h-2 w-2 rounded-full bg-[#65bed0]"
            aria-hidden="true"
          />
          <span className="text-xs font-semibold uppercase tracking-[0.2em] text-[#b9e3df]">
            01 · Why GetSwydd
          </span>
        </div>

        <p
          id="capabilities-statement"
          ref={statementRef}
          className="max-w-5xl text-[clamp(1.85rem,4.4vw,3.75rem)] font-semibold leading-[1.14] tracking-[-0.03em] text-[#eaf4e6]"
        >
          {STATEMENT_WORDS.map((word, idx) => (
            <Fragment key={`${word.text}-${idx}`}>
              <span
                data-stmt-word
                data-accent={word.accent ? "true" : undefined}
                className={`inline-block ${
                  word.accent ? "text-[#65bed0]" : "text-[#eaf4e6]"
                }`}
              >
                {word.text}
              </span>
              {idx < STATEMENT_WORDS.length - 1 ? " " : ""}
            </Fragment>
          ))}
        </p>

        <div className="mt-20 sm:mt-24">
          {CAPABILITIES.map((cap) => (
            <div key={cap.number} className="relative">
              <div
                data-cap-line
                className="h-px w-full bg-[#b9e3df]/25"
                aria-hidden="true"
              />
              <div
                data-cap-row
                className="grid grid-cols-1 gap-6 py-10 md:grid-cols-12 md:items-start md:gap-8"
              >
                <div className="md:col-span-2">
                  <span className="font-mono text-sm font-semibold tracking-[0.14em] text-[#65bed0]">
                    {cap.number}
                  </span>
                </div>
                <div className="md:col-span-6 space-y-3">
                  <h2 className="text-2xl font-semibold tracking-[-0.02em] text-[#eaf4e6] sm:text-3xl">
                    {cap.title}
                  </h2>
                  <p className="max-w-xl text-base leading-relaxed text-[#b9e3df]">
                    {cap.description}
                  </p>
                </div>
                <div className="md:col-span-4 md:text-right">
                  <p className="font-mono text-xs uppercase tracking-[0.12em] text-[#eaf4e6]/80 sm:text-sm">
                    {cap.tags.join("  /  ")}
                  </p>
                </div>
              </div>
            </div>
          ))}
          <div className="h-px w-full bg-[#b9e3df]/25" aria-hidden="true" />
        </div>
      </div>

      {/* Dual opposing kinetic marquees */}
      <div
        ref={marqueeWrapRef}
        className="mt-20 space-y-5 overflow-hidden select-none"
        aria-hidden="true"
      >
        <div className="flex w-max" ref={marqueeTopRef}>
          {[0, 1].map((dupIdx) => (
            <div key={dupIdx} className="flex shrink-0 items-center gap-8 pr-8">
              {MARQUEE_TOP_ITEMS.map((item) => (
                <div key={`${dupIdx}-${item.label}`} className="flex items-center gap-8">
                  <span
                    className={`whitespace-nowrap text-[clamp(2rem,5vw,4rem)] font-bold uppercase tracking-[-0.03em] leading-none ${
                      item.outlined ? "gs-marquee-outline" : "text-[#eaf4e6]"
                    }`}
                  >
                    {item.label}
                  </span>
                  <span className="h-2.5 w-2.5 shrink-0 rounded-full bg-[#65bed0]" />
                </div>
              ))}
            </div>
          ))}
        </div>

        <div className="flex w-max" ref={marqueeBottomRef}>
          {[0, 1].map((dupIdx) => (
            <div key={dupIdx} className="flex shrink-0 items-center gap-8 pr-8">
              {MARQUEE_BOTTOM_ITEMS.map((item) => (
                <div key={`${dupIdx}-${item.label}`} className="flex items-center gap-8">
                  <span
                    className={`whitespace-nowrap text-[clamp(2rem,5vw,4rem)] font-bold uppercase tracking-[-0.03em] leading-none ${
                      item.outlined ? "gs-marquee-outline" : "text-[#eaf4e6]"
                    }`}
                  >
                    {item.label}
                  </span>
                  <span className="h-2.5 w-2.5 shrink-0 rounded-full bg-[#b9e3df]" />
                </div>
              ))}
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
