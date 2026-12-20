"use client";

import { FileUp, Loader2 } from "lucide-react";
import { useRef, useState, type ChangeEvent, type DragEvent } from "react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const MAX_CLIENT_BYTES = 5 * 1024 * 1024;

export function validateResumeSelection(
  file: File,
  messages?: { errType: string; errEmpty: string; errSize: string },
): string | null {
  const lower = file.name.toLowerCase();
  if (!lower.endsWith(".pdf") && !lower.endsWith(".docx")) {
    return messages?.errType ?? "Only .pdf and .docx resume files are supported.";
  }
  if (file.size === 0) {
    return messages?.errEmpty ?? "The selected file is empty. Please choose a valid PDF or DOCX resume.";
  }
  if (file.size > MAX_CLIENT_BYTES) {
    return messages?.errSize ?? "Resume files must be 5 MB or smaller.";
  }
  return null;
}

export function ResumeUploadDropzone({
  uploading,
  onSelectFile,
}: {
  uploading: boolean;
  onSelectFile: (file: File) => void | Promise<void>;
}) {
  const t = useTranslations("onboardingPage");
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragActive, setDragActive] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);

  function handleFile(file: File | undefined) {
    if (!file || uploading) return;
    const err = validateResumeSelection(file, {
      errType: t("dropErrType"),
      errEmpty: t("dropErrEmpty"),
      errSize: t("dropErrSize"),
    });
    if (err) {
      setValidationError(err);
      return;
    }
    setValidationError(null);
    void onSelectFile(file);
  }

  function handleChange(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    handleFile(file);
  }

  function handleDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setDragActive(false);
    handleFile(e.dataTransfer.files?.[0]);
  }

  return (
    <div className="space-y-3">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          if (!uploading) setDragActive(true);
        }}
        onDragLeave={() => setDragActive(false)}
        onDrop={handleDrop}
        className={cn(
          "flex flex-col items-center justify-center rounded-[12px] border border-dashed px-6 py-8 text-center transition-colors",
          dragActive
            ? "border-accent bg-accent-soft/50"
            : "border-border bg-surface hover:border-text-muted/50",
        )}
      >
        <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-[10px] bg-accent-soft text-accent">
          {uploading ? (
            <Loader2 className="h-6 w-6 animate-spin" strokeWidth={1.75} aria-hidden="true" />
          ) : (
            <FileUp className="h-6 w-6" strokeWidth={1.75} aria-hidden="true" />
          )}
        </div>

        <h2 className="text-[18px] font-semibold tracking-[-0.01em] text-text">
          {uploading ? t("dropUploading") : t("dropTitle")}
        </h2>
        <p className="mt-1 max-w-md text-[14px] text-text-muted">{t("dropDesc")}</p>

        <input
          ref={inputRef}
          id="resume-file-input"
          type="file"
          accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          onChange={handleChange}
          disabled={uploading}
          className="sr-only"
          aria-label={t("dropAria")}
        />

        <Button
          type="button"
          className="mt-5 min-h-[44px]"
          disabled={uploading}
          onClick={() => inputRef.current?.click()}
        >
          {uploading ? t("dropUploading") : t("dropChooseBtn")}
        </Button>
      </div>

      {validationError ? (
        <div
          role="alert"
          className="rounded-[8px] border border-danger/30 bg-danger-soft px-3.5 py-2.5 text-[14px] text-danger-text"
        >
          {validationError}
        </div>
      ) : null}
    </div>
  );
}
