import { useState } from "react";
import { ApiError } from "../../api/client";
import type { UUID } from "../../api/types";
import { usePermissions } from "../../app/usePermissions";
import { Button } from "../../components/Button";
import { Icon } from "../../components/Icon";
import { useToast } from "../../components/Toast";
import { useUndo } from "../../app/useUndo";
import { CATEGORY_ICONS, isProtected, SEVERITY_WORD, useReviewFinding, type Finding } from "../findings/api";
import { labelsOf, MAX_BATCH, useDismissSeveral } from "./api";

interface ReviewQueueProps {
  projectId: string;
  items: Finding[];
  total: number;
  currentId: UUID | null;
  onOpen: (id: UUID | undefined) => void;
}

/** What waits, in order. False alarms can be ticked and dismissed together with one reason; each
 *  gets its own record. Protected ones can be ticked only by who may decide them (CR-19). */
export function ReviewQueue({ projectId, items, total, currentId, onOpen }: ReviewQueueProps) {
  const { can } = usePermissions({ projectId });
  const notify = useToast();
  const undoable = useUndo();
  const dismiss = useDismissSeveral(projectId);
  const review = useReviewFinding(projectId);
  const [ticked, setTicked] = useState<Set<UUID>>(new Set());
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState("");
  // A finding that left the queue (decided, filtered out) is no longer part of the selection.
  const chosen = items.filter((item) => ticked.has(item.id)).map((item) => item.id);
  const mayDismiss = (item: Finding) => (isProtected(item) ? can("protected.signoff") : can("finding.review"));
  const eligible = items.filter(mayDismiss);

  /** One after the other: each is a decision with its own record. */
  async function reopen(ids: UUID[]) {
    for (const findingId of ids) await review.mutateAsync({ findingId, input: { action: "reopen" } });
  }

  function send() {
    dismiss.mutate({ finding_ids: chosen, reason: reason.trim() }, {
      onSuccess: ({ dismissed, skipped }) => {
        setTicked(new Set());
        setAsking(false);
        setReason("");
        const why = [...new Set(skipped.map((s) => s.message))].join("; ");
        const said = `${dismissed.length} dismissed${skipped.length ? `, ${skipped.length} left as they were: ${why}` : ""}`;
        if (dismissed.length > 0) undoable(said, () => reopen(dismissed));
        else notify(said, "info");
        if (currentId && dismissed.includes(currentId)) onOpen(undefined);
      },
      onError: (error) => notify(error instanceof ApiError ? error.message : "Could not dismiss them", "error"),
    });
  }

  if (items.length === 0) return null;
  return (
    <section className="review-queue" aria-label="Waiting">
      <h2>{total} waiting</h2>
      {chosen.length > 0 && !asking && (
        <div className="row-actions">
          <Button size="sm" variant="ghost" onClick={() => setTicked(new Set())}>Clear</Button>
          <Button size="sm" onClick={() => setAsking(true)}>Dismiss {chosen.length} selected…</Button>
        </div>
      )}
      {asking && chosen.length > 0 && (
        <form className="form-stack" onSubmit={(event) => { event.preventDefault(); send(); }}>
          <label>
            Why are these {chosen.length} not real issues?
            <textarea rows={2} required minLength={3} maxLength={2000} autoFocus value={reason}
              onChange={(e) => setReason(e.target.value)} />
          </label>
          <div className="row-actions">
            <Button size="sm" variant="ghost" onClick={() => setAsking(false)}>Cancel</Button>
            <Button type="submit" size="sm" variant="primary" loading={dismiss.isPending}>Dismiss {chosen.length}</Button>
          </div>
        </form>
      )}
      <ol>
        {items.map((item) => (
          <li key={item.id} data-current={item.id === currentId || undefined}>
            {eligible.length > 0 && (
              <input
                type="checkbox"
                aria-label={`Select ${labelsOf(item)}`}
                checked={ticked.has(item.id)}
                disabled={!mayDismiss(item) || (!ticked.has(item.id) && chosen.length >= MAX_BATCH)}
                onChange={(event) => {
                  const next = new Set(ticked);
                  if (event.target.checked) next.add(item.id);
                  else next.delete(item.id);
                  setTicked(next);
                }}
              />
            )}
            <button type="button" aria-current={item.id === currentId || undefined} onClick={() => onOpen(item.id)}>
              <span className="review-ids">{labelsOf(item)}</span>
              <span className="muted small icon-line" data-category={item.category}>
                <Icon name={CATEGORY_ICONS[item.category]} size={13} />
                {item.category}
                {item.severity && ` · ${SEVERITY_WORD[item.severity]}`}
                {item.review_due_on && ` · due ${item.review_due_on}`}
              </span>
            </button>
          </li>
        ))}
      </ol>
    </section>
  );
}
