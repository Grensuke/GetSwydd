import Link from "next/link";

import { EmptyState } from "@/components/empty-state";
import { Button } from "@/components/ui/button";

export default function NotificationsPage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-[24px] font-semibold tracking-[-0.02em] text-text">Notifications</h1>
        <p className="mt-1 text-[16px] text-text-muted">
          Configure daily digest cadence, match score threshold, and deadline reminders.
        </p>
      </div>
      <EmptyState
        title="No notifications yet"
        description="Once verified and matched, you will receive high-fit email digests and in-app notifications here."
        action={
          <Button asChild variant="outline" className="min-h-[44px]">
            <Link href="/settings">Review timezone</Link>
          </Button>
        }
      />
    </div>
  );
}
