"use client";

import { useCallback, useEffect, useRef, useState, type MouseEvent } from "react";
import Image from "next/image";
import { useRouter } from "next/navigation";
import { useLenis } from "lenis/react";
import { useReducedMotion } from "motion/react";
import { useTranslations } from "next-intl";
import { LogIn } from "lucide-react";

import { LanguageSwitcher } from "@/components/language-switcher";
import "./hero.css";
import Heatwave from "./Heatwave";
import SpecularButton from "./SpecularButton";

type ViewportTier = "mobile" | "tablet" | "desktop";

function readViewportTier(width: number): ViewportTier {
  if (width < 768) return "mobile";
  if (width < 1024) return "tablet";
  return "desktop";
}

interface TextLineBox {
  text: string;
  left: number;
  top: number;
  bottom: number;
}

const NAV_ITEMS = [
  { href: "#capabilities", key: "navCapabilities", hideMobile: true },
  { href: "#student-journey", key: "navHowItWorks", hideMobile: false },
  { href: "#api-orbit", key: "navSources", hideMobile: true },
  { href: "#features-faq", key: "navFaq", hideMobile: false },
] as const;

function getEffectiveOpacity(el: HTMLElement, stopAt: HTMLElement): number {
  let opacity = 1;
  let cur: HTMLElement | null = el;
  while (cur && cur !== stopAt) {
    const val = Number.parseFloat(getComputedStyle(cur).opacity || "1");
    if (Number.isFinite(val)) opacity *= val;
    cur = cur.parentElement;
  }
  return Math.max(0, Math.min(1, opacity));
}

function extractVisualLines(el: HTMLElement): TextLineBox[] {
  const lines: TextLineBox[] = [];
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  const range = document.createRange();

  let current: {
    chars: string[];
    left: number;
    top: number;
    bottom: number;
    hasVisible: boolean;
  } | null = null;

  const flush = () => {
    if (!current || !current.hasVisible) {
      current = null;
      return;
    }
    const text = current.chars.join("").trimEnd();
    if (text) {
      lines.push({
        text,
        left: current.left,
        top: current.top,
        bottom: current.bottom,
      });
    }
    current = null;
  };

  let node = walker.nextNode();
  while (node) {
    const textNode = node as Text;
    const raw = textNode.data;
    for (let i = 0; i < raw.length; i += 1) {
      const ch = raw[i]!;
      if (ch === "\n" || ch === "\r") {
        flush();
        continue;
      }
      range.setStart(textNode, i);
      range.setEnd(textNode, i + 1);
      const rect = range.getBoundingClientRect();
      if (rect.width === 0 && rect.height === 0) continue;

      const isSpace = ch.trim().length === 0;
      if (
        current &&
        Math.abs(rect.top - current.top) > Math.max(4, rect.height * 0.45)
      ) {
        flush();
      }
      if (!current) {
        if (isSpace) continue;
        current = {
          chars: [ch],
          left: rect.left,
          top: rect.top,
          bottom: rect.bottom,
          hasVisible: true,
        };
      } else {
        current.chars.push(ch);
        if (!isSpace) {
          current.top = Math.min(current.top, rect.top);
          current.bottom = Math.max(current.bottom, rect.bottom);
          current.hasVisible = true;
        }
      }
    }
    node = walker.nextNode();
  }
  flush();
  return lines;
}

/**
 * Map Heatwave luminance into the palette itself:
 * dark wave bands (#183F60 / #277ea3) -> #eaf4e6 text,
 * light wave/background bands (#65bed0..#ffffff) -> #183F60 text.
 */
function drawPaletteChameleonBackdrop(
  target: HTMLCanvasElement,
  source: HTMLCanvasElement,
): boolean {
  const w = source.width;
  const h = source.height;
  if (w === 0 || h === 0) return false;
  if (target.width !== w || target.height !== h) {
    target.width = w;
    target.height = h;
  }
  const fctx = target.getContext("2d");
  if (!fctx) return false;

  fctx.save();
  fctx.clearRect(0, 0, w, h);
  fctx.filter = "blur(3px) grayscale(1) contrast(18) invert(1)";
  fctx.drawImage(source, 0, 0, w, h);
  fctx.filter = "none";
  fctx.globalCompositeOperation = "multiply";
  fctx.fillStyle = "#eaf4e6";
  fctx.fillRect(0, 0, w, h);
  fctx.globalCompositeOperation = "lighten";
  fctx.fillStyle = "#183F60";
  fctx.fillRect(0, 0, w, h);
  fctx.restore();
  return true;
}

export function LandingHero() {
  const t = useTranslations("landing");
  const tCommon = useTranslations("common");
  const router = useRouter();
  const lenis = useLenis();
  const shouldReduceMotion = useReducedMotion();
  const [chameleonReady, setChameleonReady] = useState(false);
  const [tier, setTier] = useState<ViewportTier>("desktop");

  const stageRef = useRef<HTMLElement>(null);
  const overlayCanvasRef = useRef<HTMLCanvasElement>(null);
  const filteredCanvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const update = () => {
      setTier(readViewportTier(window.innerWidth));
    };
    const ro = new ResizeObserver(update);
    ro.observe(document.documentElement);
    return () => ro.disconnect();
  }, []);

  const handleLoginClick = useCallback(() => {
    router.push("/login");
  }, [router]);

  const handleNavClick = useCallback(
    (event: MouseEvent<HTMLAnchorElement>, href: string) => {
      if (!href.startsWith("#")) return;
      const target = document.querySelector<HTMLElement>(href);
      if (!target) return;
      event.preventDefault();
      window.history.replaceState(null, "", href);
      if (shouldReduceMotion) {
        target.scrollIntoView({ behavior: "auto" });
        return;
      }
      if (lenis) {
        lenis.scrollTo(target, { duration: 1.15 });
      } else {
        target.scrollIntoView({ behavior: "smooth" });
      }
    },
    [lenis, shouldReduceMotion],
  );

  const compositeChameleonOverlay = useCallback(() => {
    const stage = stageRef.current;
    const overlay = overlayCanvasRef.current;
    const filtered = filteredCanvasRef.current;
    if (!stage || !overlay || !filtered || filtered.width === 0 || filtered.height === 0) {
      return;
    }
    const stageRect = stage.getBoundingClientRect();
    const cssW = Math.max(1, Math.round(stageRect.width));
    const cssH = Math.max(1, Math.round(stageRect.height));
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const pxW = Math.max(1, Math.round(cssW * dpr));
    const pxH = Math.max(1, Math.round(cssH * dpr));

    if (overlay.width !== pxW || overlay.height !== pxH) {
      overlay.width = pxW;
      overlay.height = pxH;
    }

    const octx = overlay.getContext("2d");
    if (!octx) return;

    octx.save();
    octx.setTransform(1, 0, 0, 1, 0, 0);
    octx.clearRect(0, 0, pxW, pxH);
    octx.scale(dpr, dpr);
    octx.globalCompositeOperation = "source-over";
    octx.fillStyle = "#ffffff";

    const textEls = stage.querySelectorAll<HTMLElement>("[data-chameleon-text]");
    for (const el of textEls) {
      const alpha = getEffectiveOpacity(el, stage);
      if (alpha <= 0.01) continue;
      const cs = getComputedStyle(el);
      if (cs.display === "none" || cs.visibility === "hidden") continue;
      octx.globalAlpha = alpha;
      octx.font = `${cs.fontStyle} ${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
      if ("letterSpacing" in octx) {
        (octx as CanvasRenderingContext2D & { letterSpacing: string }).letterSpacing =
          cs.letterSpacing === "normal" ? "0px" : cs.letterSpacing;
      }
      octx.textAlign = "left";
      octx.textBaseline = "alphabetic";

      const lines = extractVisualLines(el);
      for (const line of lines) {
        const metrics = octx.measureText(line.text);
        const fontSizePx = Number.parseFloat(cs.fontSize) || 16;
        const ascent = metrics.fontBoundingBoxAscent || fontSizePx * 0.8;
        const descent = metrics.fontBoundingBoxDescent || fontSizePx * 0.2;
        const boxH = line.bottom - line.top;
        const baselineY = line.top - stageRect.top + (boxH - (ascent + descent)) / 2 + ascent;
        octx.fillText(line.text, line.left - stageRect.left, baselineY);
      }
    }

    const logoEl = stage.querySelector<HTMLImageElement>("[data-chameleon-logo]");
    if (logoEl && logoEl.complete && logoEl.naturalWidth > 0) {
      const alpha = getEffectiveOpacity(logoEl, stage);
      if (alpha > 0.01) {
        const lr = logoEl.getBoundingClientRect();
        if (lr.width > 0 && lr.height > 0) {
          octx.globalAlpha = alpha;
          octx.drawImage(
            logoEl,
            lr.left - stageRect.left,
            lr.top - stageRect.top,
            lr.width,
            lr.height,
          );
        }
      }
    }

    octx.setTransform(1, 0, 0, 1, 0, 0);
    octx.globalAlpha = 1;
    octx.globalCompositeOperation = "source-in";
    octx.drawImage(filtered, 0, 0, pxW, pxH);
    octx.restore();
  }, []);

  const handleHeatwaveRender = useCallback(
    (sourceCanvas: HTMLCanvasElement) => {
      const filtered = filteredCanvasRef.current;
      if (!filtered || !drawPaletteChameleonBackdrop(filtered, sourceCanvas)) return;

      compositeChameleonOverlay();
      setChameleonReady((prev) => (prev ? prev : true));
    },
    [compositeChameleonOverlay],
  );

  useEffect(() => {
    if (!chameleonReady) return;
    const rafId = requestAnimationFrame(() => {
      compositeChameleonOverlay();
    });
    return () => cancelAnimationFrame(rafId);
  }, [tier, chameleonReady, compositeChameleonOverlay]);

  const heatwaveSource = "bottom";
  const heatwaveOriginX = tier === "mobile" ? 0.78 : tier === "tablet" ? 0.87 : 0.89;
  const heatwaveOriginY = tier === "mobile" ? 0.08 : tier === "tablet" ? 0.09 : 0.1;
  const heatwaveTilt = tier === "mobile" ? -32 : -45;
  const ctaSize = tier === "mobile" ? "sm" : "lg";

  return (
    <main
      id="main-content"
      tabIndex={-1}
      ref={stageRef}
      className={`hero-stage ${chameleonReady ? "hero-stage--chameleon" : ""}`}
    >
      <div className="hero-heatwave-layer">
        <Heatwave
          colors={["#183F60", "#277ea3", "#65bed0", "#b9e3df", "#eaf4e6"]}
          backgroundColor="#ffffffff"
          source={heatwaveSource}
          originX={heatwaveOriginX}
          originY={heatwaveOriginY}
          tilt={heatwaveTilt}
          spacing={1}
          spread={tier === "mobile" ? 1.25 : 1.35}
          heat={1}
          speed={1}
          intro={tier !== "mobile" && !shouldReduceMotion}
          paused={tier === "mobile" || Boolean(shouldReduceMotion)}
          dpr={tier === "mobile" ? 1 : undefined}
          mouseInteraction={tier !== "mobile"}
          clickWave={tier !== "mobile"}
          onRender={handleHeatwaveRender}
        />
      </div>

      <canvas ref={filteredCanvasRef} hidden aria-hidden="true" />
      <canvas
        ref={overlayCanvasRef}
        className="hero-chameleon-canvas pointer-events-none"
        aria-hidden="true"
      />

      {/* Top row: Brand + logo on left, simple landing navbar + language switcher on right */}
      <header className="hero-topbar pointer-events-auto">
        <div className="hero-brand">
          <span data-chameleon-text className="hero-brand-text" lang="en">
            {tCommon("brandName")}
          </span>
          <Image
            data-chameleon-logo
            src="/Interlocking getSwydd Monogram Logo.png"
            alt={t("logoAlt")}
            width={1670}
            height={942}
            priority
            onLoad={compositeChameleonOverlay}
            className="hero-brand-logo-img select-none"
          />
        </div>

        <nav aria-label={t("navAriaLabel")} className="hero-nav flex-wrap justify-end">
          {NAV_ITEMS.map((item) => {
            const cls = `hero-nav-link ${item.hideMobile ? "hidden md:inline-flex" : "inline-flex"}`;
            return (
              <a
                key={item.href}
                href={item.href}
                onClick={(event) => handleNavClick(event, item.href)}
                data-chameleon-text
                className={cls}
              >
                {t(item.key)}
              </a>
            );
          })}
          <LanguageSwitcher
            compact
            className="ml-1 bg-[#ffffff]/90 text-[#183F60] shadow-xs"
          />
        </nav>
      </header>

      {/* Bottom-left hero copy stack */}
      <div className="hero-bottom-left">
        <h1 data-chameleon-text className="hero-headline-text">
          {t("heroHeadline")}
        </h1>

        <p data-chameleon-text className="hero-subtitle-text">
          {t("heroSubtitle")}
        </p>
      </div>

      {/* Bottom-right CTA */}
      <div className="hero-cta pointer-events-auto">
        <SpecularButton
          size={ctaSize}
          radius={tier === "mobile" ? 14 : 18}
          tint="#102e47"
          tintOpacity={0.78}
          blur={12}
          textColor="#ffffff"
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
          onClick={handleLoginClick}
        >
          <LogIn className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
          {t("heroCta")}
        </SpecularButton>
      </div>
    </main>
  );
}
