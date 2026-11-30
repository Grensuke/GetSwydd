import Link from "next/link";

import { cn } from "@/lib/utils";

interface BrandWordmarkProps {
  href?: string;
  size?: "sm" | "md";
  className?: string;
}

export function BrandWordmark({ href = "/", size = "md", className }: BrandWordmarkProps) {
  const iconDim = size === "sm" ? 24 : 28;
  const textClass = size === "sm" ? "text-[16px]" : "text-[18px]";

  const content = (
    <span className={cn("inline-flex items-center gap-2.5 font-semibold tracking-[-0.03em] text-text", textClass, className)}>
      <svg
        width={iconDim}
        height={iconDim}
        viewBox="0 0 28 28"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        aria-hidden="true"
        className="shrink-0"
      >
        <rect width="28" height="28" rx="7" className="fill-accent" />
        <path
          d="M19.5 11.2A6.5 6.5 0 1 0 20.2 15.5H14.5"
          className="stroke-accent-fg"
          strokeWidth="2.2"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <circle cx="19.5" cy="8.5" r="1.75" className="fill-accent-fg" />
      </svg>
      <span>GetSwydd</span>
    </span>
  );

  if (!href) return content;

  return (
    <Link href={href} className="inline-flex items-center rounded-lg focus-visible:outline-2">
      {content}
    </Link>
  );
}
