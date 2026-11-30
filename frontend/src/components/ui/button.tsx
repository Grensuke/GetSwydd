import { Slot } from "@radix-ui/react-slot";
import type { ButtonHTMLAttributes } from "react";

import { cn } from "@/lib/utils";

export type ButtonVariant = "primary" | "outline" | "ghost" | "danger";
export type ButtonSize = "sm" | "md" | "lg" | "icon";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  asChild?: boolean;
}

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary:
    "bg-accent text-accent-fg border-transparent hover:opacity-92 active:opacity-85",
  outline:
    "bg-surface text-text border-border hover:bg-surface-muted active:bg-surface-muted",
  ghost:
    "bg-transparent text-text-muted border-transparent hover:bg-surface-muted hover:text-text",
  danger:
    "bg-danger-soft text-danger-text border-danger/30 hover:bg-danger/15",
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: "h-9 px-3 text-[14px]",
  md: "h-11 px-4 text-[14px]",
  lg: "h-12 px-5 text-[14px]",
  icon: "h-11 w-11 p-0",
};

export function Button({
  className,
  variant = "primary",
  size = "md",
  asChild = false,
  type = "button",
  ...props
}: ButtonProps) {
  const Comp = asChild ? Slot : "button";
  return (
    <Comp
      type={asChild ? undefined : type}
      className={cn(
        "inline-flex items-center justify-center gap-2 rounded-[8px] border font-medium transition-colors duration-150 select-none cursor-pointer disabled:pointer-events-none disabled:opacity-50 active:translate-y-[0.5px]",
        VARIANT_CLASSES[variant],
        SIZE_CLASSES[size],
        className,
      )}
      {...props}
    />
  );
}
