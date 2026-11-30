import { cn } from "@/lib/utils";

const AVATAR_TONES = [
  "bg-accent-soft text-accent border-accent/20",
  "bg-success-soft text-success-text border-success/20",
  "bg-warning-soft text-warning-text border-warning/20",
  "bg-danger-soft text-danger-text border-danger/20",
  "bg-surface-muted text-text border-border",
] as const;

function getInitials(company: string): string {
  const words = company.trim().split(/\s+/).filter(Boolean);
  if (words.length >= 2) {
    return `${words[0]![0] ?? ""}${words[1]![0] ?? ""}`.toUpperCase();
  }
  return company.slice(0, 2).toUpperCase() || "GS";
}

function getToneIndex(company: string): number {
  let hash = 0;
  for (let i = 0; i < company.length; i += 1) {
    hash = (hash * 31 + company.charCodeAt(i)) >>> 0;
  }
  return hash % AVATAR_TONES.length;
}

export function CompanyAvatar({
  company,
  size = "md",
  className,
}: {
  company: string;
  size?: "sm" | "md";
  className?: string;
}) {
  const tone = AVATAR_TONES[getToneIndex(company)] ?? AVATAR_TONES[0];
  return (
    <div
      aria-hidden="true"
      className={cn(
        "flex shrink-0 items-center justify-center rounded-[8px] border font-semibold tracking-tight",
        size === "sm" ? "h-9 w-9 text-[12px]" : "h-10 w-10 text-[14px]",
        tone,
        className,
      )}
    >
      {getInitials(company)}
    </div>
  );
}
