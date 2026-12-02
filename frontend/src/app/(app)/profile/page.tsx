import Link from "next/link";

import { EmptyState } from "@/components/empty-state";
import { Button } from "@/components/ui/button";

export default function ProfilePage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-[24px] font-semibold tracking-[-0.02em] text-text">Candidate profile</h1>
        <p className="mt-1 text-[16px] text-text-muted">
          Review and edit the structured skills, education, and target roles extracted from your resume.
        </p>
      </div>
      <EmptyState
        title="No confirmed profile yet"
        description="Resume upload and structured profile review ship in M2. Upload your PDF or DOCX resume to review every extracted field before matching."
        action={
          <Button asChild className="min-h-[44px]">
            <Link href="/onboarding">Go to onboarding</Link>
          </Button>
        }
      />
    </div>
  );
}
