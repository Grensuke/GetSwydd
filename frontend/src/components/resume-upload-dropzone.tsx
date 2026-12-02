"use client";

import { FileUp, Loader2 } from "lucide-react";
import { useRef, useState, type ChangeEvent, type DragEvent } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const MAX_CLIENT_BYTES = 5 * 1024 * 1024;

export function validateResumeSelection(file: File): string | null {
  const lower = file.name.toLowerCase();
  if (!lower.endsWith(".pdf") && !lower.endsWith(".docx")) {
    return "Only .pdf and .docx resume files are supported.";
  }
  if (file.size === 0) {
    return "The selected file is empty. Please choose a valid PDF or DOCX resume.";
  }
  if (file.size > MAX_CLIENT_BYTES) {
    return "Resume files must be 5 MB or smaller.";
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
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragActive, setDragActive] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);

  function handleFile(file: File | undefined) {
    if (!file || uploading) return;
    const err = validateResumeSelection(file);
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
          {uploading ? "Uploading your resume..." : "Drop your PDF or DOCX resume here"}
        </h2>
        <p className="mt-1 max-w-md text-[14px] text-text-muted">
          Text-selectable PDF or Word (.docx), up to 5 MB and 10 pages. Stored privately and
          processed under your consent terms; national ID numbers are masked in extracted text.
        </p>

        <input
          ref={inputRef}
          id="resume-file-input"
          type="file"
          accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          onChange={handleChange}
          disabled={uploading}
          className="sr-only"
          aria-label="Choose resume file"
        />

        <Button
          type="button"
          className="mt-5 min-h-[44px]"
          disabled={uploading}
          onClick={() => inputRef.current?.click()}
        >
          {uploading ? "Uploading..." : "Choose PDF or DOCX"}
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
