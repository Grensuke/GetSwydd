"use client";

import { CheckCircle2, Clock, FileText, Trash2 } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import type { ProfileVersionItem } from "@/lib/api-client";
import { resolveIntlLocale } from "@/lib/i18n/format";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";

function formatVersionDate(iso: string, locale: string): string {
  try {
    return new Intl.DateTimeFormat(resolveIntlLocale(locale), {
      day: "numeric",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    }).format(new Date(iso));
  } catch {
    return iso;
  }
}

export function VersionHistoryDialog({
  open,
  onOpenChange,
  versions,
  selectedProfileId,
  busyProfileId,
  onActivateVersion,
  onDeleteVersion,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  versions: ProfileVersionItem[];
  selectedProfileId: string | null;
  busyProfileId: string | null;
  onActivateVersion: (version: ProfileVersionItem) => void;
  onDeleteVersion: (version: ProfileVersionItem) => void;
}) {
  const t = useTranslations("profile");
  const tOnboarding = useTranslations("onboardingPage");
  const tCommon = useTranslations("common");
  const locale = useLocale();
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogTitle>{t("historyTitle")}</DialogTitle>
        <DialogDescription>{t("historyDesc")}</DialogDescription>

        <div className="mt-4 max-h-[380px] space-y-2.5 overflow-y-auto pr-1">
          {versions.length === 0 ? (
            <p className="rounded-[8px] border border-border bg-surface-muted p-4 text-[14px] text-text-muted">
              {t("historyEmpty")}
            </p>
          ) : (
            versions.map((ver) => {
              const isCurrentViewing = ver.id === selectedProfileId;
              const isBusy = busyProfileId === ver.id;
              return (
                <div
                  key={ver.id}
                  className="flex flex-col gap-3 rounded-[10px] border border-border bg-surface-muted p-3.5 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-[13px] font-semibold text-text">
                        v{ver.version_number}
                      </span>
                      {ver.is_active ? (
                        <Badge variant="success">
                          <CheckCircle2 className="h-3 w-3" strokeWidth={1.75} />
                          {t("confirmedBadge")}
                        </Badge>
                      ) : ver.confirmed_by_user ? (
                        <Badge variant="neutral">{t("historyConfirmedArchived")}</Badge>
                      ) : (
                        <Badge variant="warning">
                          <Clock className="h-3 w-3" strokeWidth={1.75} />
                          {t("draftBadge")}
                        </Badge>
                      )}
                      {isCurrentViewing ? <Badge variant="accent">{tOnboarding("viewingBtn")}</Badge> : null}
                    </div>
                    <p className="flex items-center gap-1.5 truncate text-[13px] text-text">
                      <FileText className="h-3.5 w-3.5 shrink-0 text-text-muted" strokeWidth={1.75} />
                      <span className="truncate">{ver.resume_filename}</span>
                      <span className="font-mono text-[12px] text-text-muted">
                        (r{ver.resume_version_number})
                      </span>
                    </p>
                    <p className="text-[12px] text-text-muted">
                      {t("historySkillUpdated", {
                        count: ver.skill_count,
                        date: formatVersionDate(ver.updated_at, locale),
                      })}
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 shrink-0">
                    {!ver.is_active ? (
                      <Button
                        type="button"
                        size="sm"
                        variant={ver.confirmed_by_user ? "outline" : "primary"}
                        disabled={busyProfileId !== null}
                        onClick={() => onActivateVersion(ver)}
                      >
                        {isBusy
                          ? t("activatingBtn")
                          : ver.confirmed_by_user
                            ? t("activateVersionBtn")
                            : t("confirmActivateBtn")}
                      </Button>
                    ) : null}

                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      disabled={ver.is_active || busyProfileId !== null}
                      title={
                        ver.is_active
                          ? t("activeCannotDelete", { version: ver.version_number })
                          : t("deleteVersionConfirm", { version: ver.version_number })
                      }
                      aria-label={
                        ver.is_active
                          ? t("activeCannotDelete", { version: ver.version_number })
                          : t("deleteVersionAria", { version: ver.version_number })
                      }
                      onClick={() => onDeleteVersion(ver)}
                      className="text-danger-text hover:bg-danger-soft disabled:text-text-muted disabled:hover:bg-transparent"
                    >
                      <Trash2 className="h-4 w-4" strokeWidth={1.75} />
                      {tCommon("delete")}
                    </Button>
                  </div>
                </div>
              );
            })
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
