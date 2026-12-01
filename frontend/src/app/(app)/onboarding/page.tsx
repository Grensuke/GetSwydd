import Link from "next/link";

import { EmptyState } from "@/components/empty-state";
import { Button } from "@/components/ui/button";

export default function OnboardingPage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-[24px] font-semibold tracking-[-0.02em] text-text">Resume onboarding</h1>
        <p className="mt-1 text-[16px] text-text-muted">
          Upload your resume to generate a transparent, editable candidate profile.
        </p>
      </div>
      <EmptyState
        title="Resume parser arrives in M2"
        description="M2 introduces PDF and DOCX upload, Groq structured extraction, and side-by-side profile confirmation."
        action={
          <Button asChild variant="outline" className="min-h-[44px]">
            <Link href="/dashboard">Return to dashboard</Link>
          </Button>
        }
      />
    </div>
  );
}
