"use client";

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
  return (
    <Dialog open={open} onOpenChange={(next) => (!next ? onStay() : undefined)}>
      <DialogContent>
        <DialogTitle>Discard unsaved changes?</DialogTitle>
        <DialogDescription>
          You have edits on this page that haven&apos;t been saved yet. Leaving now will discard
          those unsaved changes.
        </DialogDescription>
        <div className="mt-5 flex flex-wrap justify-end gap-2">
          <Button type="button" variant="outline" onClick={onStay}>
            Keep editing
          </Button>
          <Button type="button" variant="danger" onClick={onDiscardAndLeave}>
            Leave without saving
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
