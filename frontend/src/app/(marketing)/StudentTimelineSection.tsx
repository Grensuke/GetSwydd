"use client";

import { useEffect, useRef, useState } from "react";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";

interface PipelineStep {
  code: string;
  title: string;
  description: string;
}

const PIPELINE_STEPS: PipelineStep[] = [
  {
    code: "STEP_01 //",
    title: "DETAILS & PREFERENCES",
    description:
      "Set your graduation batch, target cities across India or remote roles, and minimum INR stipend floor with explicit consent.",
  },
  {
    code: "STEP_02 //",
    title: "RESUME UPLOAD",
    description:
      "Upload your PDF or DOCX resume once. Skills, projects, and coursework are extracted while sensitive PII is discarded at parse time.",
  },
  {
    code: "STEP_03 //",
    title: "CHECK & VERIFY SKILLS",
    description:
      "Review every extracted claim linked to its exact resume line, adjust inferred stack tags, and confirm your active profile.",
  },
  {
    code: "STEP_04 //",
    title: "MEASURE & CAPTURE",
    description:
      "Inspect ranked openings from official Greenhouse, Lever, and Adzuna feeds, or privately save openings you browse (including Unstop tabs via our extension) with clear matched and missing-skill notes.",
  },
  {
    code: "STEP_05 //",
    title: "APPLY WITH YOUR REVIEW",
    description:
      "Use your encrypted Apply Kit, student-approved extension autofill on supported forms, or an Open in Gmail draft — GetSwydd never submits forms or sends email without you.",
  },
];

/**
 * Minimalist editorial scroll-progress timeline on `#ffffff` matching the
 * sticky two-column pipeline reference, driven by GSAP ScrollTrigger + Lenis.
 */
export function StudentTimelineSection() {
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
    <section
      id="student-journey"
      ref={sectionRef}
      aria-labelledby="student-journey-heading"
      className="relative bg-[#ffffff] py-24 text-[#183F60] sm:py-36"
    >
      <div className="mx-auto max-w-6xl px-6 sm:px-10 lg:px-12">
        <div className="grid grid-cols-1 gap-16 lg:grid-cols-12 lg:gap-12">
          {/* Sticky Minimal Left Column */}
          <div className="lg:col-span-5 lg:sticky lg:top-28 lg:self-start">
            <p className="font-mono text-[11px] font-medium uppercase tracking-[0.22em] text-[#183F60]/80">
              ( THE PIPELINE )
            </p>

            <h2
              id="student-journey-heading"
              className="mt-4 text-[clamp(2.75rem,5.4vw,4.5rem)] font-extrabold uppercase leading-[0.94] tracking-[-0.04em] text-[#183F60]"
            >
              HOW IT
              <br />
              WORKS.
            </h2>

            <div
              className="mt-7 h-px w-8 bg-[#183F60]/25"
              aria-hidden="true"
            />

            <p className="mt-5 max-w-[260px] text-sm leading-relaxed text-[#183F60]/80">
              Our student-first workflow for verified resume matching and direct
              applications.
            </p>
          </div>

          {/* Right Column With Single Clean GSAP Vertical Progress Line */}
          <div
            ref={stepsListRef}
            className="relative pl-8 sm:pl-12 lg:col-span-7 lg:pl-16"
          >
            {/* Subtle Track + GSAP Scrubbed Progress Line */}
            <div
              className="pointer-events-none absolute bottom-4 left-0 top-1 w-[1.5px] bg-[#183F60]/12"
              aria-hidden="true"
            >
              <div
                ref={railFillRef}
                className="h-full w-full bg-[#183F60]"
              />
            </div>

            <div className="space-y-20 sm:space-y-28">
              {PIPELINE_STEPS.map((step, index) => {
                const isActive = index === activeIndex;
                return (
                  <div
                    key={step.code}
                    ref={(el) => {
                      stepRefs.current[index] = el;
                    }}
                    data-timeline-step={step.code}
                    className="max-w-xl"
                  >
                    <p
                      className={`font-mono text-[11px] font-medium uppercase tracking-[0.18em] transition-colors duration-300 ${
                        isActive ? "text-[#1a5c7a]" : "text-[#183F60]/85"
                      }`}
                    >
                      {step.code}
                    </p>
                    <h3 className="mt-2.5 text-[clamp(1.75rem,3.4vw,2.75rem)] font-extrabold uppercase leading-[1.02] tracking-[-0.03em] text-[#183F60]">
                      {step.title}
                    </h3>
                    <p className="mt-3.5 max-w-md text-sm leading-relaxed text-[#183F60]/85 sm:text-base">
                      {step.description}
                    </p>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
