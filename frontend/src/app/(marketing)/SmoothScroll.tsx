"use client";

import { useEffect, useRef, type ReactNode } from "react";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { ReactLenis, useLenis, type LenisRef } from "lenis/react";
import { useReducedMotion } from "motion/react";
import "lenis/dist/lenis.css";

interface SmoothScrollProps {
  children: ReactNode;
}

function LenisScrollTriggerSync({
  lenisRef,
}: {
  lenisRef: React.RefObject<LenisRef | null>;
}) {
  useLenis(() => {
    ScrollTrigger.update();
  });

  useEffect(() => {
    gsap.registerPlugin(ScrollTrigger);
    ScrollTrigger.config({ ignoreMobileResize: true });
    gsap.ticker.lagSmoothing(0);

    const update = (time: number) => {
      lenisRef.current?.lenis?.raf(time * 1000);
    };
    gsap.ticker.add(update);

    const refreshId = window.requestAnimationFrame(() => {
      ScrollTrigger.refresh();
    });

    const handleResize = () => {
      ScrollTrigger.refresh();
    };
    window.addEventListener("resize", handleResize);

    return () => {
      gsap.ticker.remove(update);
      window.cancelAnimationFrame(refreshId);
      window.removeEventListener("resize", handleResize);
    };
  }, [lenisRef]);

  return null;
}

export function SmoothScroll({ children }: SmoothScrollProps) {
  const shouldReduceMotion = useReducedMotion();
  const lenisRef = useRef<LenisRef>(null);

  return (
    <ReactLenis
      ref={lenisRef}
      root
      options={{
        autoRaf: false,
        lerp: shouldReduceMotion ? 1 : 0.085,
        smoothWheel: !shouldReduceMotion,
      }}
    >
      <LenisScrollTriggerSync lenisRef={lenisRef} />
      {children}
    </ReactLenis>
  );
}
