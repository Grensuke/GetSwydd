export default function NotificationsLoading() {
  return (
    <div role="status" className="space-y-6" aria-busy="true" aria-label="Loading notifications">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="space-y-2">
          <div className="h-8 w-44 animate-pulse rounded-[8px] bg-surface-muted" />
          <div className="h-5 w-80 max-w-full animate-pulse rounded-[8px] bg-surface-muted" />
        </div>
        <div className="flex gap-2">
          <div className="h-11 w-32 animate-pulse rounded-[8px] bg-surface-muted" />
          <div className="h-11 w-28 animate-pulse rounded-[8px] bg-surface-muted" />
        </div>
      </div>

      <div className="h-11 w-52 animate-pulse rounded-[8px] bg-surface-muted" />

      <div className="space-y-3">
        {[0, 1, 2].map((idx) => (
          <div
            key={idx}
            className="h-36 w-full animate-pulse rounded-[12px] border border-border bg-surface-muted/60"
          />
        ))}
      </div>
    </div>
  );
}
