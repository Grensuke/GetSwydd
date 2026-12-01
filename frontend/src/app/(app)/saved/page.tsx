import Link from "next/link";

import { EmptyState } from "@/components/empty-state";
import { Button } from "@/components/ui/button";

export default function SavedPage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-[24px] font-semibold tracking-[-0.02em] text-text">Saved openings</h1>
        <p className="mt-1 text-[16px] text-text-muted">
          Track internships and roles you bookmark or mark as applied.
        </p>
      </div>
      <EmptyState
        title="No saved jobs yet"
        description="Bookmark matches from your dashboard (coming in M7) to keep deadlines and status notes organized here."
        action={
          <Button asChild variant="outline" className="min-h-[44px]">
            <Link href="/dashboard">Back to dashboard</Link>
          </Button>
        }
      />
    </div>
  );
}
