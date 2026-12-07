"use client";

import { useCallback, useState } from "react";
import Image from "next/image";
import { useRouter } from "next/navigation";
import { LogIn } from "lucide-react";
import { motion, useReducedMotion } from "motion/react";

import Heatwave from "./Heatwave";
import HoldButton from "./HoldButton";

export function LandingHero() {
  const router = useRouter();
  const [introDone, setIntroDone] = useState(false);
  const shouldReduceMotion = useReducedMotion();

  const handleIntroComplete = useCallback(() => {
    setIntroDone(true);
  }, []);

  const handleLoginHold = useCallback(() => {
    router.push("/login");
  }, [router]);

  const fadeTransition = shouldReduceMotion
    ? { duration: 0 }
    : { duration: 0.85, ease: [0.22, 1, 0.36, 1] as const };

  return (
    <main
      style={{
        width: "100%",
        height: "100dvh",
        minHeight: "600px",
        position: "relative",
        backgroundColor: "#183F60",
      }}
    >
      <Heatwave
        colors={["#277ea3", "#65bed0", "#b9e3df", "#eaf4e6", "#ffffffff"]}
        backgroundColor="#183F60"
        source="bottom"
        spacing={1}
        spread={1}
        heat={1}
        speed={1}
        mouseInteraction={true}
        clickWave={true}
        onIntroComplete={handleIntroComplete}
      />

      <motion.div
        initial={{ opacity: 0, y: 8 }}
        animate={introDone ? { opacity: 1, y: 0 } : { opacity: 0, y: 8 }}
        transition={fadeTransition}
        className="pointer-events-none absolute bottom-6 left-6 z-10 select-none sm:bottom-10 sm:left-10"
      >
        <Image
          src="/Interlocking GSd Monogram Logo.png"
          alt="GetSwydd logo"
          width={1670}
          height={942}
          priority
          className="h-auto w-24 sm:w-32 md:w-36"
        />
      </motion.div>

      <motion.div
        initial={{ opacity: 0, y: 8 }}
        animate={introDone ? { opacity: 1, y: 0 } : { opacity: 0, y: 8 }}
        transition={fadeTransition}
        className={`absolute bottom-6 right-6 z-10 sm:bottom-10 sm:right-10 ${introDone ? "pointer-events-auto" : "pointer-events-none"
          }`}
      >
        <HoldButton
          doneLabel="Redirecting..."
          icon={<LogIn className="h-4 w-4" strokeWidth={1.75} />}
          backgroundColor="#102e47"
          fillColor="#277ea3"
          textColor="#eaf4e6"
          fillTextColor="#ffffff"
          size="md"
          radius={14}
          fillDirection="right"
          holdTime={2000}
          releaseTime={200}
          pressScale={0.97}
          wave
          waveAmplitude={6}
          glow
          resetAfter={1200}
          disabled={!introDone}
          onHold={handleLoginHold}
          className="ring-1 ring-[#65bed0]/30"
        >
          Hold to login
        </HoldButton>
      </motion.div>
    </main>
  );
}
