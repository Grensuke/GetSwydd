"use client";

import gsap from "gsap";
import { useEffect, useLayoutEffect, useRef } from "react";

import { cn } from "@/lib/utils";

const useIsomorphicLayoutEffect = typeof window !== "undefined" ? useLayoutEffect : useEffect;

const DIGITS = ["0", "1", "2", "3", "4", "5", "6", "7", "8", "9"] as const;

interface DigitColumnProps {
  digit: number;
  columnIndex: number;
  spins: number;
  duration: number;
  staggerPerDigit: number;
}

function DigitColumn({
  digit,
  columnIndex,
  spins,
  duration,
  staggerPerDigit,
}: DigitColumnProps) {
  const stripRef = useRef<HTMLSpanElement | null>(null);
  const mountedRef = useRef(false);
  const prevDigitRef = useRef<number>(digit);

  // Total cycles: extra spins + 1 base cycle + 1 buffer cycle for downward odometer wrap-around
  const cycles = Math.max(2, spins + 2);
  const totalItems = cycles * 10;
  const steadyCycle = Math.max(1, spins);
  const initialIndex = steadyCycle * 10 + digit;

  useIsomorphicLayoutEffect(() => {
    const strip = stripRef.current;
    if (!strip) return;

    const mm = gsap.matchMedia();
    const isInitialMount = !mountedRef.current;
    const prevDigit = prevDigitRef.current;

    mm.add("(prefers-reduced-motion: reduce)", () => {
      const targetIdx = steadyCycle * 10 + digit;
      gsap.set(strip, {
        yPercent: -(targetIdx / totalItems) * 100,
        clearProps: "willChange",
      });
    });

    mm.add("(prefers-reduced-motion: no-preference)", () => {
      if (isInitialMount) {
        const endIdx = steadyCycle * 10 + digit;
        gsap.set(strip, { yPercent: 0, willChange: "transform" });
        const tween = gsap.to(strip, {
          yPercent: -(endIdx / totalItems) * 100,
          duration,
          delay: columnIndex * staggerPerDigit,
          ease: "power4.out",
          onComplete: () => {
            gsap.set(strip, { clearProps: "willChange" });
          },
        });
        return () => {
          tween.kill();
        };
      }

      if (prevDigit === digit) {
        return;
      }

      // Roll smoothly forward from previous digit to new digit (wrapping cleanly if newDigit < prevDigit)
      const startIdx = steadyCycle * 10 + prevDigit;
      const delta = digit > prevDigit ? digit - prevDigit : 10 - prevDigit + digit;
      const endIdx = startIdx + delta;
      const settleIdx = steadyCycle * 10 + digit;

      gsap.set(strip, {
        yPercent: -(startIdx / totalItems) * 100,
        willChange: "transform",
      });
      const tween = gsap.to(strip, {
        yPercent: -(endIdx / totalItems) * 100,
        duration: Math.min(duration, 1.1),
        delay: columnIndex * Math.min(staggerPerDigit, 0.08),
        ease: "power4.out",
        onComplete: () => {
          gsap.set(strip, {
            yPercent: -(settleIdx / totalItems) * 100,
            clearProps: "willChange",
          });
        },
      });
      return () => {
        tween.kill();
      };
    });

    mountedRef.current = true;
    prevDigitRef.current = digit;

    return () => {
      mm.revert();
    };
  }, [digit, columnIndex, spins, duration, staggerPerDigit, steadyCycle, totalItems]);

  const stripDigits: string[] = [];
  for (let c = 0; c < cycles; c++) {
    for (const d of DIGITS) {
      stripDigits.push(d);
    }
  }

  const initialYPercent = -(initialIndex / totalItems) * 100;

  return (
    <span
      aria-hidden="true"
      className="relative inline-block overflow-hidden align-top leading-[0.92]"
    >
      {/* Normal-flow invisible digit sets exact cell width & height without layout shift */}
      <span className="invisible block select-none">8</span>
      <span
        ref={stripRef}
        className="absolute left-0 top-0 flex w-full flex-col"
        style={{ transform: `translateY(${initialYPercent}%)` }}
      >
        {stripDigits.map((d, idx) => (
          <span key={idx} className="block text-center">
            {d}
          </span>
        ))}
      </span>
    </span>
  );
}

export interface RollingNumberProps {
  value: number;
  spins?: number;
  duration?: number;
  staggerPerDigit?: number;
  className?: string;
  ariaLabel?: string;
}

/**
 * GSAP odometer-style numeric roller.
 * Preserves final value in SSR/first paint, resets to 0 in `useLayoutEffect` before paint,
 * rolls smoothly to `value`, and animates only changed/added columns on subsequent updates.
 */
export function RollingNumber({
  value,
  spins = 1,
  duration = 1.4,
  staggerPerDigit = 0.15,
  className,
  ariaLabel,
}: RollingNumberProps) {
  const normalized = Math.max(0, Math.round(Number.isFinite(value) ? value : 0));
  const chars = String(normalized).split("");

  return (
    <span
      role="img"
      aria-label={ariaLabel ?? String(normalized)}
      className={cn("inline-flex items-baseline tabular-nums", className)}
    >
      {chars.map((char, idx) => {
        const place = chars.length - 1 - idx;
        return (
          <DigitColumn
            key={`place-${place}`}
            digit={Number.parseInt(char, 10)}
            columnIndex={idx}
            spins={spins}
            duration={duration}
            staggerPerDigit={staggerPerDigit}
          />
        );
      })}
    </span>
  );
}
