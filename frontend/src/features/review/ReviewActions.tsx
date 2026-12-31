import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ApiError } from "../../api/client";
import { fetchAllPages } from "../../api/pages";
import { usePermissions } from "../../app/usePermissions";
import { useUndo } from "../../app/useUndo";
import { Badge } from "../../components/Badge";
import { Button } from "../../components/Button";
import { Icon } from "../../components/Icon";
import { Menu } from "../../components/Menu";
import { useToast } from "../../components/Toast";
import {
  isProtected,
  PAIR_CATEGORIES,
  SINGLE_CATEGORIES,
  STATUS_LABEL,
  useReviewFinding,
  type Finding,
  type FindingCategory,
  type ReviewAction,
} from "../findings/api";

export type ReviewMode = "confirm" | "dismiss" | "reclassify" | "merge" | null;

/** Lets a page open a form with a shortcut and move on after a decision (the Review Center). */
export interface ReviewControl {
  mode?: ReviewMode;
  onMode?: (mode: ReviewMode) => void;
  onDone?: (finding: Finding, action: ReviewAction) => void;
  /** The page takes A and D: say so on the buttons. */
  keys?: boolean;
}

export interface ReviewActionsProps extends ReviewControl {
  finding: Finding;
  projectId: string;
}

const LIVE = new Set(["flagged", "confirmed", "reclassified"]);
/** What "reopen" takes back completely. */
const UNDOABLE = new Set<ReviewAction>(["confirm", "dismiss", "merge"]);
const DONE: Record<ReviewAction, string> = {
  confirm: "Finding accepted",
  dismiss: "Finding dismissed",
  merge: "Finding merged",
  reclassify: "Finding reclassified",
  reopen: "Finding reopened",
  escalate: "Finding escalated",
};

/** Review a finding (US-10, FR-18–FR-21): confirm, dismiss with a reason, merge into another
 *  finding of the same category, reclassify, reopen, or escalate. The AI's own category stays
 *  visible after a reclassification (FR-20). A finding about a protected requirement can only be
 *  acted on by a compliance reviewer (CR-19): the server enforces it, and the panel says so
 *  instead of offering buttons that would be refused. */
export function ReviewActions({ finding, projectId, mode: givenMode, onMode, onDone, keys }: ReviewActionsProps) {
  const { can } = usePermissions({ projectId });
  const notify = useToast();
  const undoable = useUndo();
  const review = useReviewFinding(projectId);
  const [ownMode, setOwnMode] = useState<ReviewMode>(null);
  const mode = givenMode === undefined ? ownMode : givenMode;
  const setMode = onMode ?? setOwnMode;
  const [reason, setReason] = useState("");
  const [category, setCategory] = useState<FindingCategory | "">("");
  const [target, setTarget] = useState("");
  // Every finding of the category, asked for only when someone merges.
  const others = useQuery({
    queryKey: ["findings", projectId, "merge-targets", finding.category],
    enabled: mode === "merge",
    queryFn: ({ signal }) =>
      fetchAllPages<Finding>(`/projects/${projectId}/findings`, { category: finding.category }, signal),
  });

  const guarded = isProtected(finding);
  const allowed = guarded ? can("protected.signoff") : can("finding.review");
  const live = LIVE.has(finding.status);
  const kinds = finding.requirements.length === 2 ? PAIR_CATEGORIES : SINGLE_CATEGORIES;

  const act = (action: ReviewAction, extra: { reason?: string; category?: FindingCategory; merge_into?: string } = {}) =>
    review.mutate(
      { findingId: finding.id, input: { action, ...extra } },
      {
        onSuccess: () => {
          setMode(null);
          setReason("");
          // The Review Center has its own line with Undo, which goes back to the finding.
          if (!onDone && UNDOABLE.has(action) && finding.status === "flagged") {
            undoable(DONE[action], () => review.mutateAsync({ findingId: finding.id, input: { action: "reopen" } }));
          } else notify(DONE[action], "success");
          onDone?.(finding, action);
        },
        onError: (error) => notify(error instanceof ApiError ? error.message : "Review failed", "error"),
      },
    );

  return (
    <section className="review-actions" aria-label="Review">
      <p className="review-state">
        <Badge tone={finding.status === "dismissed" ? "neutral" : "info"}>{STATUS_LABEL[finding.status]}</Badge>
        {finding.ai_category && finding.ai_category !== finding.category && (
          <span className="muted small">AI said {finding.ai_category}</span>
        )}
        {finding.resolved && <Badge tone="approved">Resolved</Badge>}
      </p>
      {guarded && (
        <p className="muted small icon-line" role="note">
          <Icon name="flag" size={14} />
          Protected requirement: only a compliance reviewer can act on this finding.
        </p>
      )}
      {!allowed ? null : mode === null ? (
        <div className="row-actions">
          {(finding.status === "flagged" || finding.status === "reclassified") && (
            <Button size="sm" variant="primary" loading={review.isPending} onClick={() => act("confirm")}>
              <Icon name="check" size={14} />
              Confirm
              {keys && finding.status === "flagged" && <kbd aria-hidden="true">A</kbd>}
            </Button>
          )}
          {live && (
            <>
              <Button size="sm" onClick={() => setMode("dismiss")}>
                Dismiss…
                {keys && finding.status === "flagged" && <kbd aria-hidden="true">D</kbd>}
              </Button>
              {/* Escalate has no note field: sending ``reason`` here would audit leftover text. */}
              <Menu
                label="More"
                size="sm"
                variant="ghost"
                loading={review.isPending}
                items={[
                  { label: "Reclassify…", icon: "swap", onSelect: () => setMode("reclassify") },
                  { label: "Merge…", icon: "copy", onSelect: () => setMode("merge") },
                  { label: "Escalate", icon: "flag", onSelect: () => act("escalate") },
                ]}
              />
            </>
          )}
          {!live && (
            <Button size="sm" variant="ghost" loading={review.isPending} onClick={() => act("reopen")}>
              Reopen
            </Button>
          )}
        </div>
      ) : (
        <form
          className="form-stack"
          onSubmit={(event) => {
            event.preventDefault();
            if (mode === "confirm") act("confirm", { reason: reason.trim() || undefined });
            if (mode === "dismiss") act("dismiss", { reason: reason.trim() });
            if (mode === "reclassify" && category) act("reclassify", { category, reason: reason || undefined });
            if (mode === "merge" && target) act("merge", { merge_into: target, reason: reason || undefined });
          }}
        >
          {mode === "reclassify" && (
            <label>
              New category
              <select value={category} autoFocus onChange={(e) => setCategory(e.target.value as FindingCategory)} required>
                <option value="">Choose…</option>
                {kinds
                  .filter((kind) => kind !== finding.category)
                  .map((kind) => (
                    <option key={kind} value={kind}>
                      {kind}
                    </option>
                  ))}
              </select>
            </label>
          )}
          {mode === "merge" && (
            <label>
              Merge into
              <select value={target} autoFocus onChange={(e) => setTarget(e.target.value)} required>
                <option value="">Choose the finding that stays…</option>
                {(others.data?.items ?? [])
                  .filter((other) => other.id !== finding.id && LIVE.has(other.status))
                  .map((other) => (
                    <option key={other.id} value={other.id}>
                      {other.requirements.map((r) => r.label ?? "—").join(" ↔ ")} · AI score {other.confidence_percent}%
                    </option>
                  ))}
              </select>
            </label>
          )}
          <label>
            {mode === "dismiss" ? "Why is it not a real issue?" : "Note (optional)"}
            <textarea
              rows={2}
              maxLength={2000}
              value={reason}
              required={mode === "dismiss"}
              autoFocus={mode === "confirm" || mode === "dismiss"}
              minLength={mode === "dismiss" ? 3 : undefined}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <div className="row-actions">
            <Button type="submit" size="sm" variant="primary" loading={review.isPending}>
              {mode === "confirm" ? "Confirm finding" : mode === "dismiss" ? "Dismiss" : mode === "merge" ? "Merge" : "Reclassify"}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                setMode(null);
                setReason("");
              }}
            >
              Cancel
            </Button>
          </div>
        </form>
      )}
    </section>
  );
}
