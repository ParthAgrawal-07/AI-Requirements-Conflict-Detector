import type { ChangeStatus } from "../features/changes/api";

const NEXT: Partial<Record<ChangeStatus, string>> = {
  open: "Awaiting review",
  needs_update: "Changes requested",
  approved: "Ready to merge",
};

/** What a change request waits for, beside its status badge. ``mine`` adds the one that matters
 *  most to the person looking: their own review is what it is waiting for. */
export function ReviewTag({ status, mine = false }: { status: ChangeStatus; mine?: boolean }) {
  return (
    <>
      {mine && <span className="badge badge-you">Your review is required</span>}
      {NEXT[status] && <span className="muted small">{NEXT[status]}</span>}
    </>
  );
}
