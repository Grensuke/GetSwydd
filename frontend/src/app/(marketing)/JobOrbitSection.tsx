"use client";

import { useEffect, useRef, useState } from "react";
import Image from "next/image";
import Link from "next/link";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { BellRing } from "lucide-react";

interface OrbitJob {
  id: string;
  company: string;
  match: string;
  role: string;
  ring: "inner" | "middle" | "outer";
  /** Initial angle in degrees around the ellipse (`-90` = top apex, `-180` = left edge, `0` = right edge). */
  angleDeg: number;
  featuredAction?: boolean;
  hideOnMobile?: boolean;
}

const ORBIT_HEADLINE_WORDS =
  "GetSwydd discovers roles from official career boards and job APIs, lets you privately capture openings you browse on Unstop via click, and never scrapes LinkedIn, Naukri, or Internshala.".split(
    " ",
  );

// Evenly spaced along full 360deg parametric ellipses so cards glide horizontally left-to-right
// across the visible upper half-dome without ever leaving empty gaps.
const ORBIT_JOBS: OrbitJob[] = [
  {
    id: "kaveripay",
    company: "KaveriPay",
    match: "94% match",
    role: "Backend Intern",
    ring: "outer",
    angleDeg: -142,
  },
  {
    id: "sahyadri",
    company: "Sahyadri Cloud",
    match: "91% match",
    role: "Full-Stack Intern",
    ring: "outer",
    angleDeg: -52,
  },
  {
    id: "indusfin",
    company: "IndusFin",
    match: "88% match",
    role: "SDE Intern",
    ring: "outer",
    angleDeg: 38,
    hideOnMobile: true,
  },
  {
    id: "vayurobotics",
    company: "VayuRobotics",
    match: "89% match",
    role: "Systems Intern",
    ring: "outer",
    angleDeg: 128,
    featuredAction: true,
  },
  {
    id: "prakriti",
    company: "Prakriti AI",
    match: "96% match",
    role: "ML Eng Intern",
    ring: "middle",
    angleDeg: -120,
    hideOnMobile: true,
  },
  {
    id: "deccanstack",
    company: "DeccanStack",
    match: "92% match",
    role: "Platform Intern",
    ring: "middle",
    angleDeg: -35,
  },
  {
    id: "narmadalabs",
    company: "Narmada Labs",
    match: "90% match",
    role: "Cloud Intern",
    ring: "middle",
    angleDeg: 120,
    hideOnMobile: true,
  },
  {
    id: "taptidata",
    company: "Tapti Data",
    match: "95% match",
    role: "Data Eng Intern",
    ring: "inner",
    angleDeg: -75,
    hideOnMobile: true,
  },
  {
    id: "godavaridev",
    company: "Godavari Dev",
    match: "87% match",
    role: "Frontend Intern",
    ring: "inner",
    angleDeg: 105,
    hideOnMobile: true,
  },
];

interface RingConfig {
  key: "inner" | "middle" | "outer";
  sizeClass: string;
  /** Seconds per full 360-degree revolution along the ellipse. */
  periodSeconds: number;
}

// Viewport-proportional ellipses centered on the bottom edge (`translate-y-1/2`) so
// the outer ring spans left-to-right on every viewport and only the upper dome shows.
const RINGS: RingConfig[] = [
  {
    key: "outer",
    sizeClass: "w-[94vw] h-[clamp(360px,58vw,740px)]",
    periodSeconds: 38,
  },
  {
    key: "middle",
    sizeClass: "w-[64vw] h-[clamp(245px,39vw,500px)]",
    periodSeconds: 30,
  },
  {
    key: "inner",
    sizeClass: "w-[36vw] h-[clamp(140px,22vw,270px)]",
    periodSeconds: 24,
  },
];

/**
 * Full-width upper half-orbital dome (`#api-orbit`) with GSAP + Lenis word reveal,
 * horizontal job cards looping smoothly across concentric left-to-right ellipses,
 * and the centered GetSwydd monogram logo.
 */
export function JobOrbitSection() {
  const sectionRef = useRef<HTMLElement>(null);
  const headlineRef = useRef<HTMLHeadingElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const centerLogoRef = useRef<HTMLDivElement>(null);
  const radarPulseRef = useRef<HTMLDivElement>(null);
  const ringRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const cardSlotRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const hoveredRingRef = useRef<string | null>(null);
  const quickLogoXRef = useRef<gsap.QuickToFunc | null>(null);
  const quickLogoYRef = useRef<gsap.QuickToFunc | null>(null);

  const [activeJobId, setActiveJobId] = useState<string>("vayurobotics");
  const [hoveredRing, setHoveredRing] = useState<string | null>(null);

  useEffect(() => {
    gsap.registerPlugin(ScrollTrigger);
    const root = sectionRef.current;
    const headline = headlineRef.current;
    const stage = stageRef.current;
    if (!root) return;

    const mm = gsap.matchMedia();

    const positionCardsAtOffsets = (ringAnglesDeg: Record<string, number>) => {
      RINGS.forEach((ring) => {
        const ringEl = ringRefs.current[ring.key];
        if (!ringEl) return;
        const rx = ringEl.offsetWidth / 2;
        const ry = ringEl.offsetHeight / 2;
        const offsetDeg = ringAnglesDeg[ring.key] ?? 0;

        ORBIT_JOBS.filter((job) => job.ring === ring.key).forEach((job) => {
          const slotEl = cardSlotRefs.current[job.id];
          if (!slotEl) return;
          const rad = ((job.angleDeg + offsetDeg) * Math.PI) / 180;
          const x = rx * Math.cos(rad);
          const y = ry * Math.sin(rad);
          gsap.set(slotEl, { x, y });
        });
      });
    };

    mm.add("(prefers-reduced-motion: no-preference)", () => {
      const ringAnglesDeg: Record<string, number> = {
        outer: 0,
        middle: 0,
        inner: 0,
      };
      let scrollMultiplier = 1;
      let targetScrollMultiplier = 1;

      const tickOrbit = () => {
        const dt = Math.min(gsap.ticker.deltaRatio(60) / 60, 0.05);
        targetScrollMultiplier += (1 - targetScrollMultiplier) * Math.min(1, dt * 4);
        scrollMultiplier += (targetScrollMultiplier - scrollMultiplier) * Math.min(1, dt * 9);

        RINGS.forEach((ring) => {
          if (hoveredRingRef.current === ring.key) return;
          const degPerSec = 360 / ring.periodSeconds;
          ringAnglesDeg[ring.key] =
            ((ringAnglesDeg[ring.key] ?? 0) + degPerSec * dt * scrollMultiplier) % 360;
        });

        positionCardsAtOffsets(ringAnglesDeg);
      };

      const ctx = gsap.context(() => {
        positionCardsAtOffsets(ringAnglesDeg);

        // Scroll-scrubbed headline words synced with Lenis
        const words = root.querySelectorAll<HTMLElement>("[data-orbit-word]");
        if (words.length > 0 && headline) {
          gsap.fromTo(
            words,
            { y: 8 },
            {
              y: 0,
              stagger: 0.04,
              ease: "none",
              scrollTrigger: {
                trigger: headline,
                start: "top 92%",
                end: "bottom 68%",
                scrub: true,
              },
            },
          );
        }

        if (radarPulseRef.current) {
          gsap.fromTo(
            radarPulseRef.current,
            { scale: 0.85, opacity: 0.45 },
            {
              scale: 1.65,
              opacity: 0,
              duration: 2.6,
              ease: "power2.out",
              repeat: -1,
            },
          );
        }

        if (stage) {
          ScrollTrigger.create({
            trigger: stage,
            start: "top bottom",
            end: "bottom top",
            onUpdate: (self) => {
              const nextBoost = 1 + Math.min(Math.abs(self.getVelocity()) / 240, 5.5);
              if (nextBoost > targetScrollMultiplier) {
                targetScrollMultiplier = nextBoost;
              }
            },
          });
        }

        if (centerLogoRef.current) {
          quickLogoXRef.current = gsap.quickTo(centerLogoRef.current, "x", {
            duration: 0.45,
            ease: "power3.out",
          });
          quickLogoYRef.current = gsap.quickTo(centerLogoRef.current, "y", {
            duration: 0.45,
            ease: "power3.out",
          });
        }

        gsap.ticker.add(tickOrbit);
      }, root);

      const handleResize = () => positionCardsAtOffsets(ringAnglesDeg);
      window.addEventListener("resize", handleResize);

      return () => {
        gsap.ticker.remove(tickOrbit);
        window.removeEventListener("resize", handleResize);
        ctx.revert();
      };
    });

    mm.add("(prefers-reduced-motion: reduce)", () => {
      const staticAngles = { outer: 0, middle: 0, inner: 0 };
      const ctx = gsap.context(() => {
        positionCardsAtOffsets(staticAngles);
      }, root);

      const handleResize = () => positionCardsAtOffsets(staticAngles);
      window.addEventListener("resize", handleResize);

      return () => {
        window.removeEventListener("resize", handleResize);
        ctx.revert();
      };
    });

    return () => mm.revert();
  }, []);

  const handleStagePointerMove = (event: React.PointerEvent<HTMLDivElement>) => {
    if (event.pointerType !== "mouse" || !stageRef.current) return;
    const rect = stageRef.current.getBoundingClientRect();
    const nx = (event.clientX - rect.left) / rect.width - 0.5;
    const ny = (event.clientY - rect.top) / rect.height - 0.5;
    quickLogoXRef.current?.(nx * 18);
    quickLogoYRef.current?.(ny * 12);
  };

  const handleStagePointerLeave = () => {
    hoveredRingRef.current = null;
    setHoveredRing(null);
    quickLogoXRef.current?.(0);
    quickLogoYRef.current?.(0);
  };

  const triggerLogoPulse = () => {
    if (!centerLogoRef.current) return;
    gsap.fromTo(
      centerLogoRef.current,
      { scale: 1.09 },
      { scale: 1, duration: 0.45, ease: "power2.out", overwrite: "auto" },
    );
  };

  return (
    <section
      id="api-orbit"
      ref={sectionRef}
      aria-labelledby="orbit-heading"
      className="relative overflow-hidden border-t border-[#183F60]/10 bg-[#ffffff] pt-12 text-[#183F60] sm:pt-16"
    >
      <div className="mx-auto max-w-6xl px-5 sm:px-10 lg:px-12">
        <h2
          id="orbit-heading"
          ref={headlineRef}
          className="mx-auto max-w-5xl text-center text-[clamp(2.1rem,4.6vw,3.75rem)] font-semibold leading-[1.12] tracking-[-0.03em] text-[#183F60]"
        >
          {ORBIT_HEADLINE_WORDS.map((word, idx) => (
            <span
              key={`${word}-${idx}`}
              data-orbit-word
              className="mr-[0.25em] inline-block"
            >
              {word}
            </span>
          ))}
        </h2>
      </div>

      {/* Edge-to-edge upper half-orbital dome cropped along bottom horizon */}
      <div
        ref={stageRef}
        onPointerMove={handleStagePointerMove}
        onPointerLeave={handleStagePointerLeave}
        className="relative mt-6 h-[clamp(250px,36vw,460px)] w-full overflow-hidden sm:mt-8"
      >
        {/* Centered GetSwydd Monogram inside the inner dome near the bottom center */}
        <div
          ref={centerLogoRef}
          className="pointer-events-none absolute bottom-3 left-1/2 z-20 -translate-x-1/2 sm:bottom-6"
        >
          <div
            ref={radarPulseRef}
            aria-hidden="true"
            className="pointer-events-none absolute left-1/2 top-1/2 h-16 w-16 -translate-x-1/2 -translate-y-1/2 rounded-full border border-[#277ea3]/40 sm:h-24 sm:w-24"
          />
          <Image
            src="/Interlocking getSwydd Monogram Logo.png"
            alt="GetSwydd central discovery emblem"
            width={1670}
            height={942}
            className="h-auto w-12 select-none object-contain sm:w-20 md:w-24"
          />
        </div>

        {/* 3 Concentric Dashed Half-Orbital Ellipses */}
        {RINGS.map((ring) => {
          const jobsOnRing = ORBIT_JOBS.filter((job) => job.ring === ring.key);
          const isRingHovered = hoveredRing === ring.key;
          return (
            <div
              key={ring.key}
              ref={(el) => {
                ringRefs.current[ring.key] = el;
              }}
              className={`pointer-events-none absolute bottom-0 left-1/2 -translate-x-1/2 translate-y-1/2 rounded-[50%] border border-dashed border-[#183F60]/22 ${
                isRingHovered ? "z-30" : "z-10"
              } ${ring.sizeClass}`}
            >
              {jobsOnRing.map((job) => {
                const isActive = job.id === activeJobId;
                return (
                  <div
                    key={job.id}
                    ref={(el) => {
                      cardSlotRefs.current[job.id] = el;
                    }}
                    className={`pointer-events-auto absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 ${
                      job.hideOnMobile ? "hidden sm:block" : ""
                    }`}
                  >
                    <div
                      onMouseEnter={() => {
                        hoveredRingRef.current = ring.key;
                        setHoveredRing(ring.key);
                        setActiveJobId(job.id);
                        triggerLogoPulse();
                      }}
                      onMouseLeave={() => {
                        if (hoveredRingRef.current === ring.key) {
                          hoveredRingRef.current = null;
                          setHoveredRing(null);
                        }
                      }}
                      onFocus={() => {
                        hoveredRingRef.current = ring.key;
                        setHoveredRing(ring.key);
                        setActiveJobId(job.id);
                        triggerLogoPulse();
                      }}
                      onBlur={() => {
                        if (hoveredRingRef.current === ring.key) {
                          hoveredRingRef.current = null;
                          setHoveredRing(null);
                        }
                      }}
                      onClick={() => {
                        setActiveJobId(job.id);
                        triggerLogoPulse();
                      }}
                      aria-label={`${job.company}, ${job.match}, ${job.role}`}
                      className={`w-[104px] rounded-xl border p-2 text-left shadow-[0_12px_28px_rgba(24,63,96,0.16)] transition-all duration-200 sm:w-[148px] sm:p-2.5 md:w-[172px] md:p-3 ${
                        isActive
                          ? "scale-[1.04] border-[#65bed0] bg-[#102e47] text-[#eaf4e6]"
                          : "border-[#183F60]/20 bg-[#183F60] text-[#eaf4e6] hover:border-[#65bed0]"
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => {
                          setActiveJobId(job.id);
                          triggerLogoPulse();
                        }}
                        aria-pressed={isActive}
                        className="block w-full cursor-pointer text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#65bed0] rounded"
                      >
                        <span className="block truncate text-[11px] font-semibold leading-tight text-[#eaf4e6] sm:text-xs">
                          {job.company}
                        </span>
                        <span className="mt-0.5 block font-mono text-[10px] font-medium text-[#65bed0] sm:text-[11px]">
                          {job.match}
                        </span>
                        <span className="mt-0.5 block truncate text-[10px] text-[#b9e3df] sm:text-[11px]">
                          {job.role}
                        </span>
                      </button>

                      {(job.featuredAction || isActive) && (
                        <Link
                          href="/signup"
                          className="mt-1.5 inline-flex items-center gap-1 rounded-md bg-[#1a5c7a] px-2 py-0.5 text-[10px] font-semibold text-[#ffffff] transition-colors hover:bg-[#65bed0] hover:text-[#183F60] sm:mt-2 sm:px-2.5 sm:py-1 sm:text-[11px]"
                        >
                          <BellRing className="h-2.5 w-2.5 sm:h-3 sm:w-3" />
                          <span>Notify Me</span>
                        </Link>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          );
        })}
      </div>
    </section>
  );
}
