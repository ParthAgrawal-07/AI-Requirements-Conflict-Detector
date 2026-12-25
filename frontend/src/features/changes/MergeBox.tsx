import { useState } from "react";
import { ApiError } from "../../api/client";
import { Button } from "../../components/Button";
import { Mark } from "../../components/Mark";
import { useToast } from "../../components/Toast";
import {
  ACTIVE,
  useAgreement,
  useCloseChangeRequest,
  useMerge,
  useWithdraw,
  type ChangeRequest,
  type Unmet,
} from "./api";

export interface MergeBoxProps {
  change: ChangeRequest;
  canMerge: boolean; // rcr.merge
  isProposer: boolean;
  onOpenChecks?: () => void;
}

/** The agreement conditions in the order of interface design §8b. The server sends only the unmet
 *  ones (GET …/agreement); the met ones are ticked here so the box reads as a full checklist. */
const CONDITIONS: { code: string; text: string; applies?: (change: ChangeRequest) => boolean }[] = [
  { code: "needs_update", text: "Based on the latest version" },
  { code: "checks_pending", text: "The checks are up to date" },
  { code: "approvals_missing", text: "Enough people approved" },
  { code: "reviewer_missing", text: "Every required reviewer approved" },
  { code: "compliance_missing", text: "Compliance approved", applies: (c) => c.requirement.is_protected },
  { code: "changes_requested", text: "Nobody is asking for changes" },
  { code: "high_finding_open", text: "No High-severity finding open", applies: (c) => c.kind === "modify" },
];

/** Not only waiting: someone has to change something. */
const BLOCKING = new Set(["needs_update", "changes_requested", "high_finding_open"]);

/** Merge (US-35, FR-98): every condition marked met or not met in the server's own words, merge disabled
 *  until all pass — an open High finding can be accepted as a risk with a reason. A refused merge
 *  (409 ``merge_blocked``) lists the conditions the server found unmet. Members without the merge
 *  permission see the box greyed out with why (interface design §1, principle 8). */
export function MergeBox({ change, canMerge, isProposer, onOpenChecks }: MergeBoxProps) {
  const active = ACTIVE.has(change.status);
  const agreement = useAgreement(change.id, active);
  const merge = useMerge(change);
  const close = useCloseChangeRequest(change.id);
  const withdraw = useWithdraw(change.id);
  const notify = useToast();
  const [riskReason, setRiskReason] = useState("");
  const [closing, setClosing] = useState(false);
  const [closeReason, setCloseReason] = useState("");
  const [closeError, setCloseError] = useState("");
  const [refused, setRefused] = useState<Unmet[]>([]);

  if (!active) {
    return (
      <section aria-label="Merge" className="merge-box merge-box-done">
        <p>
          {change.status === "merged"
            ? `Merged: ${change.requirement.label ?? "the requirement"} is now v${change.merged_version}.`
            : `${change.status === "withdrawn" ? "Withdrawn" : "Closed"} without merging.`}
        </p>
      </section>
    );
  }

  const unmet = agreement.data?.unmet ?? [];
  const unmetCodes = new Set(unmet.map((u) => u.code));
  const onlyRisk = unmet.length > 0 && unmet.every((u) => u.code === "high_finding_open");
  const ready = agreement.data?.mergeable === true || (onlyRisk && riskReason.trim().length >= 3);
  // What is left comes first; a rule this list does not know yet still shows, in the server's words.
  const rows = [
    ...unmet.map((u) => ({ code: u.code, text: u.message, met: false })),
    ...CONDITIONS.filter((c) => !unmetCodes.has(c.code) && (c.applies?.(change) ?? true)).map((c) => ({
      code: c.code,
      text: c.text,
      met: true,
    })),
  ];
  const fail = (error: unknown, fallback: string) => notify(error instanceof ApiError ? error.message : fallback, "error");

  return (
    <section aria-label="Merge" className="merge-box">
      <header className="merge-head">
        <h2 className="mini-title">{agreement.data && rows.every((row) => row.met) ? "Ready to merge" : "Before it can merge"}</h2>
        {agreement.data && (
          <span className="muted small">
            {rows.filter((row) => row.met).length} of {rows.length} done
          </span>
        )}
      </header>
      {agreement.isLoading ? (
        <p className="muted small">Checking the agreement rules…</p>
      ) : agreement.isError && !agreement.data ? (
        // Never an empty, all-clear checklist: without the rules' answer nothing is known (FR-98).
        <p role="alert">
          The agreement rules could not be checked.{" "}
          <Button size="sm" variant="ghost" onClick={() => void agreement.refetch()}>
            Try again
          </Button>
        </p>
      ) : (
        <ul className="readiness merge-list" aria-label="Agreement conditions">
          {rows.map((row) => (
            <li key={row.code} className={row.met ? "merge-met" : undefined}>
              <Mark state={row.met ? "ok" : BLOCKING.has(row.code) ? "no" : "wait"} words={row.met ? "Met: " : "Not met: "} />
              <span>{row.text}</span>
              {row.code === "checks_pending" && !row.met && onOpenChecks && (
                <Button size="sm" onClick={onOpenChecks}>
                  Open checks
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}

      {canMerge && unmetCodes.has("high_finding_open") && (
        <label className="field">
          Accept the open High-severity risk (reason)
          <textarea rows={2} maxLength={2000} value={riskReason} onChange={(e) => setRiskReason(e.target.value)} />
        </label>
      )}

      {refused.length > 0 && (
        <div role="alert" className="banner banner-warning">
          <p>
            <strong>The merge was refused:</strong>
          </p>
          <ul>
            {refused.map((u) => (
              <li key={u.code}>{u.message}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="row-actions">
        {isProposer && (
          <Button
            variant="ghost"
            loading={withdraw.isPending}
            onClick={() =>
              withdraw.mutate(undefined, {
                onSuccess: (next) => notify(`${next.key} withdrawn`, "success"),
                onError: (error) => fail(error, "Could not withdraw it"),
              })
            }
          >
            Withdraw
          </Button>
        )}
        {canMerge && !closing && (
          <Button variant="ghost" onClick={() => setClosing(true)}>
            Close without merging…
          </Button>
        )}
        <Button
          variant="primary"
          disabled={!canMerge || !ready}
          loading={merge.isPending}
          title={canMerge ? undefined : "You cannot merge change requests in this project"}
          onClick={() =>
            merge.mutate(onlyRisk ? riskReason.trim() : undefined, {
              onSuccess: (merged) => {
                setRefused([]);
                notify(`${merged.key} merged: ${merged.requirement.label ?? "the requirement"} is now v${merged.merged_version}`, "success");
              },
              onError: (error) => {
                if (error instanceof ApiError && error.code === "merge_blocked") {
                  setRefused(error.details.map((d) => ({ code: d.code ?? "unmet", message: d.message })));
                } else {
                  fail(error, "Could not merge it");
                }
              },
            })
          }
        >
          Merge into baseline
        </Button>
      </div>
      {canMerge && !ready && agreement.data && (
        <p className="muted small">Merging opens when everything above is done.</p>
      )}
      {!canMerge && <p className="muted small">You can review here; a member with the merge permission merges.</p>}

      {closing && (
        <form
          className="form-stack"
          aria-label="Close without merging"
          onSubmit={(event) => {
            event.preventDefault();
            // The browser checks the untrimmed text, so three spaces would pass minLength.
            if (closeReason.trim().length < 3) {
              setCloseError("Say why it is closed (at least 3 characters).");
              return;
            }
            setCloseError("");
            close.mutate(closeReason.trim(), {
              onSuccess: (next) => {
                setClosing(false);
                notify(`${next.key} closed`, "success");
              },
              onError: (error) => fail(error, "Could not close it"),
            });
          }}
        >
          <label>
            Why is it not going in?
            <textarea rows={2} required minLength={3} maxLength={2000} value={closeReason} onChange={(e) => setCloseReason(e.target.value)} />
            {closeError && (
              <span className="field-error small" role="alert">
                {closeError}
              </span>
            )}
          </label>
          <div className="row-actions">
            <Button variant="ghost" onClick={() => setClosing(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="danger" loading={close.isPending}>
              Close
            </Button>
          </div>
        </form>
      )}
    </section>
  );
}
