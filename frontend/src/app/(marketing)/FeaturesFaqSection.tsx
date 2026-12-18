"use client";

import { useEffect, useRef, useState } from "react";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import {
  BarChart2,
  Bell,
  Clock,
  FileText,
  Plus,
  Search,
  Zap,
  type LucideIcon,
} from "lucide-react";

interface FeatureFaqItem {
  id: string;
  title: string;
  summary: string;
  detail: string;
  Icon: LucideIcon;
}

const FEATURES_FAQ_ITEMS: FeatureFaqItem[] = [
  {
    id: "adaptable-profile",
    title: "Adaptable Profile",
    summary:
      "Build a profile that evolves with your skills, experiences, and aspirations.",
    detail:
      "Upload updated PDF or DOCX resumes anytime — GetSwydd links every parsed skill and project back to its exact source line while keeping previous profile versions accessible.",
    Icon: FileText,
  },
  {
    id: "smart-matching",
    title: "Smart Matching",
    summary:
      "GetSwydd's AI analyzes job requirements, matching opportunities to your unique profile.",
    detail:
      "Opportunities are scored deterministically across required skill overlap, pgvector semantic relevance, graduation batch eligibility, and minimum INR stipend preferences.",
    Icon: BarChart2,
  },
  {
    id: "personalized-recommendations",
    title: "Personalized Recommendations",
    summary:
      "Receive a curated feed of roles matched to your interests, skills, and graduation batch.",
    detail:
      "Explore Apply Soon, Good Fit, and Ok bands ordered by fit score with honest matched and missing-skill notes for every opening.",
    Icon: Search,
  },
  {
    id: "efficient-application-process",
    title: "Grounded Tailoring, Apply Kit & Drafts",
    summary:
      "Prepare evidence-grounded resumes and cover letters alongside encrypted Apply Kit details, review-gated autofill, and Gmail drafts.",
    detail:
      "Every tailored resume line and cover-letter sentence cites your confirmed profile facts and is checked deterministically to block ungrounded skills or claims — missing keywords appear only as manual prompts. You approve every extension fill or open a Gmail draft yourself, and GetSwydd never auto-submits forms.",
    Icon: Zap,
  },
  {
    id: "proactive-notifications",
    title: "Proactive Notifications",
    summary:
      "Stay ahead with timely alerts for new job postings, application updates, and important deadlines.",
    detail:
      "Receive high-fit alerts and daily digests delivered across your verified email and in-app notification center, respecting your local timezone quiet hours.",
    Icon: Bell,
  },
  {
    id: "deadline-tracking",
    title: "Official Feeds & Private Student Capture",
    summary:
      "Discover openings from official APIs and ATS boards, or save openings privately from your browser tab.",
    detail:
      "GetSwydd syncs public Greenhouse and Lever boards plus Jobs by Adzuna. For Unstop and other listings you browse, paste text or click Save to GetSwydd in the Chrome extension to capture a private copy strictly into your own account.",
    Icon: Clock,
  },
];

/**
 * Clean `#ffffff` feature & FAQ accordion section (`#features-faq`) positioned directly
 * after `JobOrbitSection`, matching the three-column list and `+`/`×` toggle strip.
 */
export function FeaturesFaqSection() {
  const sectionRef = useRef<HTMLElement>(null);
  const [openId, setOpenId] = useState<string | null>(
    FEATURES_FAQ_ITEMS[0]?.id ?? "adaptable-profile",
  );

  useEffect(() => {
    gsap.registerPlugin(ScrollTrigger);
    const root = sectionRef.current;
    if (!root) return;

    const mm = gsap.matchMedia();

    mm.add("(prefers-reduced-motion: no-preference)", () => {
      const ctx = gsap.context(() => {
        const rows = root.querySelectorAll<HTMLElement>("[data-feature-faq-row]");
        if (rows.length > 0) {
          gsap.fromTo(
            rows,
            { y: 12 },
            {
              y: 0,
              stagger: 0.06,
              duration: 0.55,
              ease: "power2.out",
              scrollTrigger: {
                trigger: root,
                start: "top 82%",
                once: true,
              },
            },
          );
        }
      }, root);

      return () => ctx.revert();
    });

    return () => mm.revert();
  }, []);

  const handleToggle = (id: string) => {
    setOpenId((prev) => (prev === id ? null : id));
  };

  return (
    <section
      id="features-faq"
      ref={sectionRef}
      aria-label="Platform features and frequently asked details"
      className="relative bg-[#ffffff] py-14 text-[#183F60] sm:py-20"
    >
      <div className="mx-auto max-w-7xl px-5 sm:px-8 lg:px-12">
        <div className="divide-y divide-[#183F60]/12 border-y border-[#183F60]/12">
          {FEATURES_FAQ_ITEMS.map((item) => {
            const Icon = item.Icon;
            const isOpen = openId === item.id;
            const panelId = `feature-faq-panel-${item.id}`;

            return (
              <div key={item.id} data-feature-faq-row>
                <button
                  type="button"
                  aria-expanded={isOpen}
                  aria-controls={panelId}
                  onClick={() => handleToggle(item.id)}
                  className="group grid w-full grid-cols-[1fr_auto] items-start gap-x-4 gap-y-2.5 py-6 text-left transition-colors hover:bg-[#eaf4e6]/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#277ea3] sm:py-7 md:grid-cols-[260px_1fr_auto] md:gap-8 lg:grid-cols-[310px_1fr_auto]"
                >
                  {/* Column 1: Muted Icon + Feature Title */}
                  <span className="order-1 flex items-center gap-3 md:pt-0.5">
                    <Icon
                      className="h-4 w-4 shrink-0 text-[#183F60]/50 transition-colors group-hover:text-[#277ea3]"
                      strokeWidth={1.6}
                      aria-hidden="true"
                    />
                    <span className="text-sm font-medium text-[#183F60] sm:text-base">
                      {item.title}
                    </span>
                  </span>

                  {/* Column 2: Summary + Expandable Detail */}
                  <span className="col-span-2 order-3 min-w-0 pl-7 md:col-span-1 md:order-2 md:pl-0">
                    <span className="block text-xs leading-relaxed text-[#183F60]/90 sm:text-sm">
                      {item.summary}
                    </span>
                    <span
                      id={panelId}
                      className={`grid transition-[grid-template-rows,opacity,margin] duration-250 ease-out motion-reduce:transition-none ${
                        isOpen
                          ? "mt-2 grid-rows-[1fr] opacity-100"
                          : "grid-rows-[0fr] opacity-0"
                      }`}
                    >
                      <span className="block overflow-hidden text-xs leading-relaxed text-[#183F60]/85 sm:text-sm">
                        {item.detail}
                      </span>
                    </span>
                  </span>

                  {/* Column 3: Plus / Close Icon */}
                  <span
                    className="order-2 flex h-6 w-6 shrink-0 items-center justify-center text-[#183F60]/65 transition-colors group-hover:text-[#183F60] md:order-3"
                    aria-hidden="true"
                  >
                    <Plus
                      className={`h-4 w-4 transition-transform duration-200 motion-reduce:transition-none ${
                        isOpen ? "rotate-45 text-[#183F60]" : "rotate-0"
                      }`}
                      strokeWidth={1.6}
                    />
                  </span>
                </button>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
