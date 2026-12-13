"use client";

import { useEffect, useRef } from "react";
import Image, { type StaticImageData } from "next/image";
import Link from "next/link";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";

import actFastImg from "../../../assets/ActFast.png";
import adaptImg from "../../../assets/Adapt.png";
import evolveImg from "../../../assets/Evolve.png";
import measureImg from "../../../assets/Measure.png";

interface ShowcaseProject {
  id: string;
  number: string;
  title: string;
  href: string;
  solidColor: string;
  photo: StaticImageData;
}

const PROJECTS: ShowcaseProject[] = [
  {
    id: "adapt",
    number: "01",
    title: "Adapt",
    href: "/signup",
    solidColor: "#eaf4e6",
    photo: adaptImg,
  },
  {
    id: "measure",
    number: "02",
    title: "Measure",
    href: "/signup",
    solidColor: "#b9e3df",
    photo: measureImg,
  },
  {
    id: "evolve",
    number: "03",
    title: "Evolve",
    href: "/signup",
    solidColor: "#65bed0",
    photo: evolveImg,
  },
  {
    id: "act-fast",
    number: "04",
    title: "Act fast",
    href: "/signup",
    solidColor: "#277ea3",
    photo: actFastImg,
  },
];

/**
 * Sticky GSAP ScrollTrigger project showcase section:
 * sits between LandingHero and StatementCapabilitiesSection, pairing each
 * pinned project photo card with a large blurred copy of the same photo so
 * scrolling lifts card and backdrop together while rolling the counter underneath.
 */
export function StickyProjectShowcaseSection() {
  const sectionRef = useRef<HTMLElement>(null);
  const backdropRefs = useRef<(HTMLDivElement | null)[]>([]);
  const cardRefs = useRef<(HTMLAnchorElement | null)[]>([]);
  const counterTrackRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    gsap.registerPlugin(ScrollTrigger);
    const section = sectionRef.current;
    if (!section) return;

    const total = PROJECTS.length;
    const transitions = total - 1;
    const mm = gsap.matchMedia();

    mm.add("(prefers-reduced-motion: no-preference)", () => {
      const ctx = gsap.context(() => {
        const tl = gsap.timeline({
          scrollTrigger: {
            trigger: section,
            start: "top top",
            end: "bottom bottom",
            scrub: 0.6,
            invalidateOnRefresh: true,
          },
        });

        // Brief hold on initial project before first lift
        tl.to({}, { duration: 0.25 });

        for (let i = 0; i < transitions; i += 1) {
          const backdrop = backdropRefs.current[i];
          const card = cardRefs.current[i];
          const stepStart = tl.duration();

          if (backdrop && card) {
            tl.to(
              backdrop,
              {
                clipPath: "inset(0% 0% 100% 0%)",
                ease: "power2.inOut",
                duration: 1,
              },
              stepStart,
            )
              .to(
                card,
                {
                  yPercent: -105,
                  ease: "power2.inOut",
                  duration: 1,
                },
                stepStart,
              )
              .to(
                [backdrop, card],
                {
                  autoAlpha: 0,
                  duration: 0.02,
                  ease: "none",
                },
                stepStart + 0.98,
              );
          }

          const rollPercent = -((i + 1) * (100 / total));
          if (counterTrackRef.current) {
            tl.to(
              counterTrackRef.current,
              {
                yPercent: rollPercent,
                ease: "power2.inOut",
                duration: 1,
              },
              stepStart,
            );
          }
        }

        // Brief hold on final project before scrolling into next section
        tl.to({}, { duration: 0.25 });
      }, section);

      return () => ctx.revert();
    });

    // Reduced motion: calm crossfade between stacked cards & backdrops instead of vertical lift/roll
    mm.add("(prefers-reduced-motion: reduce)", () => {
      const ctx = gsap.context(() => {
        const tl = gsap.timeline({
          scrollTrigger: {
            trigger: section,
            start: "top top",
            end: "bottom bottom",
            scrub: true,
          },
        });

        tl.to({}, { duration: 0.25 });

        for (let i = 0; i < transitions; i += 1) {
          const backdrop = backdropRefs.current[i];
          const card = cardRefs.current[i];
          const stepStart = tl.duration();

          if (backdrop && card) {
            tl.to(
              [backdrop, card],
              {
                autoAlpha: 0,
                ease: "none",
                duration: 1,
              },
              stepStart,
            );
          }

          const rollPercent = -((i + 1) * (100 / total));
          if (counterTrackRef.current) {
            tl.to(
              counterTrackRef.current,
              {
                yPercent: rollPercent,
                ease: "none",
                duration: 0.01,
              },
              stepStart + 0.5,
            );
          }
        }

        tl.to({}, { duration: 0.25 });
      }, section);

      return () => ctx.revert();
    });

    return () => mm.revert();
  }, []);

  return (
    <section
      id="project-showcase"
      ref={sectionRef}
      aria-label="Sticky project showcase"
      className="relative h-[380svh] bg-[#183F60] text-[#eaf4e6]"
    >
      <div className="sticky top-0 h-[100svh] w-full overflow-hidden">
        {/* Stacked blurred photo backdrop layers (lift away with matching card) */}
        {PROJECTS.map((project, index) => (
          <div
            key={`backdrop-${project.id}`}
            ref={(el) => {
              backdropRefs.current[index] = el;
            }}
            style={{
              zIndex: PROJECTS.length - index,
              clipPath: "inset(0% 0% 0% 0%)",
              backgroundColor: project.solidColor,
            }}
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 overflow-hidden will-change-[clip-path,opacity]"
          >
            <div className="absolute -inset-12">
              <Image
                src={project.photo}
                alt=""
                fill
                sizes="100vw"
                priority={index === 0}
                className="scale-110 object-cover blur-[56px] brightness-75 saturate-125"
              />
            </div>
            <div className="absolute inset-0 bg-[#102e47]/35" />
          </div>
        ))}

        {/* Foreground pinned layout */}
        <div className="relative z-20 mx-auto flex h-full w-full max-w-6xl flex-col items-center justify-center gap-8 px-6 py-8 sm:px-10 sm:py-12">
          {/* Center Pinned Card Stack (clipped so lifted cards never stack or clutter header) */}
          <div className="relative flex w-full max-w-[780px] items-center justify-center">
            <div className="relative h-[min(48svh,440px)] w-full overflow-hidden rounded-3xl shadow-[0_24px_60px_rgba(10,28,44,0.38)]">
              {PROJECTS.map((project, index) => (
                <Link
                  key={project.id}
                  href={project.href}
                  ref={(el) => {
                    cardRefs.current[index] = el;
                  }}
                  style={{
                    zIndex: PROJECTS.length - index,
                    backgroundColor: project.solidColor,
                  }}
                  aria-label={`${project.title} — Open workflow`}
                  className="group absolute inset-0 flex items-center justify-center overflow-hidden rounded-3xl border border-white/20 p-6 text-center will-change-transform focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#eaf4e6] sm:p-8"
                >
                  <Image
                    src={project.photo}
                    alt=""
                    fill
                    sizes="(max-width: 768px) 92vw, 780px"
                    priority={index === 0}
                    className="scale-[1.03] object-cover"
                  />
                  <div
                    className="absolute inset-0 bg-[#102e47]/30"
                    aria-hidden="true"
                  />
                  <span className="relative z-10 text-[clamp(2rem,5vw,3.5rem)] font-bold tracking-[-0.03em] text-[#eaf4e6] drop-shadow-[0_4px_20px_rgba(10,28,44,0.65)]">
                    {project.title}
                  </span>
                </Link>
              ))}
            </div>
          </div>

          {/* Rolling Counter Under the Card */}
          <div className="flex w-full max-w-[780px] flex-col items-center text-center">
            <div className="flex items-center gap-2 font-mono text-xs font-semibold tracking-[0.18em] text-[#b9e3df]">
              <div className="h-5 overflow-hidden">
                <div ref={counterTrackRef} className="flex flex-col">
                  {PROJECTS.map((project) => (
                    <span
                      key={`cnt-${project.id}`}
                      className="flex h-5 items-center justify-center text-[#eaf4e6]"
                    >
                      {project.number}
                    </span>
                  ))}
                </div>
              </div>
              <span aria-hidden="true">/</span>
              <span>0{PROJECTS.length}</span>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
