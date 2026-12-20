"use client";

import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";

export function UnsavedChangesDialog({
  open,
  onStay,
  onDiscardAndLeave,
}: {
  open: boolean;
  onStay: () => void;
  onDiscardAndLeave: () => void;
}) {
  const t = useTranslations("profile");
  return (
    <Dialog open={open} onOpenChange={(next) => (!next ? onStay() : undefined)}>
      <DialogContent>
        <DialogTitle>{t("unsavedTitle")}</DialogTitle>
        <DialogDescription>{t("unsavedDesc")}</DialogDescription>
        <div className="mt-5 flex flex-wrap justify-end gap-2">
          <Button type="button" variant="outline" onClick={onStay}>
            {t("keepEditingBtn")}
          </Button>
          <Button type="button" variant="danger" onClick={onDiscardAndLeave}>
            {t("leaveWithoutSavingBtn")}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
