"use client";

import { useCallback, useEffect, useState } from "react";
import Image from "next/image";
import { useRouter } from "next/navigation";
import { LogIn } from "lucide-react";
import { motion, useReducedMotion } from "motion/react";

import "./hero.css";
import Heatwave from "./Heatwave";
import SpecularButton from "./SpecularButton";
import WarpText from "./WarpText";

type ViewportTier = "mobile" | "tablet" | "desktop";

function readViewportTier(width: number): ViewportTier {
  if (width < 768) return "mobile";
  if (width < 1024) return "tablet";
  return "desktop";
}

export function LandingHero() {
  const router = useRouter();
  const [introDone, setIntroDone] = useState(false);
  const [tier, setTier] = useState<ViewportTier>("desktop");
  const shouldReduceMotion = useReducedMotion();

  useEffect(() => {
    const update = () => {
      setTier(readViewportTier(window.innerWidth));
    };
    const ro = new ResizeObserver(update);
    ro.observe(document.documentElement);
    return () => ro.disconnect();
  }, []);

  const handleIntroComplete = useCallback(() => {
    setIntroDone(true);
  }, []);

  const handleLoginClick = useCallback(() => {
    router.push("/login");
  }, [router]);

  const brandFadeTransition = shouldReduceMotion
    ? { duration: 0 }
    : { duration: 0.75, ease: [0.22, 1, 0.36, 1] as const };

  const cornerFadeTransition = shouldReduceMotion
    ? { duration: 0 }
    : { duration: 0.85, delay: 0.45, ease: [0.22, 1, 0.36, 1] as const };

  const heatwaveSource = tier === "mobile" ? "bottom" : "left";
  const heatwaveOriginX = tier === "mobile" ? 0.5 : tier === "tablet" ? 0.38 : 0.33;
  const heatwaveOriginY = tier === "mobile" ? 0.16 : 0.5;
  const ctaSize = tier === "mobile" ? "sm" : "lg";

  return (
    <main className="hero-stage text-[#eaf4e6]">
      <div className="hero-heatwave-layer">
        <Heatwave
          colors={["#277ea3", "#65bed0", "#b9e3df", "#eaf4e6", "#ffffffff"]}
          backgroundColor="#183F60"
          source={heatwaveSource}
          originX={heatwaveOriginX}
          originY={heatwaveOriginY}
          spacing={1}
          spread={tier === "mobile" ? 1.1 : 1}
          heat={1}
          speed={1}
          mouseInteraction={true}
          clickWave={true}
          onIntroComplete={handleIntroComplete}
        />
      </div>

      <motion.div
        initial={{ opacity: 0, y: -6 }}
        animate={introDone ? { opacity: 1, y: 0 } : { opacity: 0, y: -6 }}
        transition={brandFadeTransition}
        className={`hero-brand ${introDone ? "pointer-events-auto" : "pointer-events-none"}`}
      >
        <WarpText
          text="GetSwydd"
          textAlign="left"
          warpStrength={0.05}
          warpScale={1.7}
          speed={0.55}
          lens="bulge"
          pointerInfluence={0.42}
          pointerStrength={0.38}
          refraction={0.015}
          chromatic={0.25}
          idleDrift={0.2}
          ripple
          clickRipple
          intro={false}
          fontSize="clamp(1.35rem, 3.2vw, 2.5rem)"
          fontWeight={700}
          color={null}
          letterSpacing="-0.04em"
          className="hero-brand-warp min-h-0"
        />
      </motion.div>

      <div className="hero-quote pointer-events-none">
        <WarpText
          text={"Adapt,\nEvolve"}
          textAlign="left"
          warpStrength={0.08}
          warpScale={1.7}
          speed={0.55}
          lens="bulge"
          pointerInfluence={0.42}
          pointerStrength={0.38}
          refraction={0.018}
          chromatic={0.35}
          idleDrift={0.2}
          ripple
          clickRipple
          intro
          fontSize="clamp(2.75rem, 10vw, 9rem)"
          fontWeight={800}
          color={null}
          letterSpacing="-0.06em"
          className="hero-quote-warp pointer-events-auto min-h-0"
        />
      </div>

      <motion.div
        initial={{ opacity: 0, y: 8 }}
        animate={introDone ? { opacity: 1, y: 0 } : { opacity: 0, y: 8 }}
        transition={cornerFadeTransition}
        className="hero-logo pointer-events-none select-none"
      >
        <Image
          src="/Interlocking GSd Monogram Logo.png"
          alt="GetSwydd logo"
          width={1670}
          height={942}
          priority
          className="hero-logo-img"
        />
      </motion.div>

      <motion.div
        initial={{ opacity: 0, y: 8 }}
        animate={introDone ? { opacity: 1, y: 0 } : { opacity: 0, y: 8 }}
        transition={cornerFadeTransition}
        className={`hero-cta ${introDone ? "pointer-events-auto" : "pointer-events-none"}`}
      >
        <SpecularButton
          size={ctaSize}
          radius={tier === "mobile" ? 14 : 18}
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
          disabled={!introDone}
          onClick={handleLoginClick}
        >
          <LogIn className="h-4 w-4" strokeWidth={1.75} />
          Get Started
        </SpecularButton>
      </motion.div>
    </main>
  );
}
