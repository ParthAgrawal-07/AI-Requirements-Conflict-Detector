import type { ChangeStatus } from "../features/changes/api";

const NEXT: Partial<Record<ChangeStatus, string>> = {
  open: "Awaiting review",
  needs_update: "Changes requested",
  approved: "Ready to merge",
};

/** What a change request waits for, beside its status badge. */
export function ReviewTag({ status }: { status: ChangeStatus }) {
  return NEXT[status] ? <span className="muted small">{NEXT[status]}</span> : null;
}
