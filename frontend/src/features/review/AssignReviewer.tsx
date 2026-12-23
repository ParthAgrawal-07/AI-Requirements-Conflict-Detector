import { useState } from "react";
import { useParams } from "react-router-dom";
import { ApiError } from "../../api/client";
import { Button } from "../../components/Button";
import { useToast } from "../../components/Toast";
import { useMembers } from "../channels/api";
import type { Finding } from "../findings/api";
import { useAssignReviewer } from "./api";

/** Who should decide the finding, and by when (ADR-46). The server refuses a person who may not
 *  decide it, and tells the chosen one. */
export function AssignReviewer({ projectId, finding, mayAssign }: { projectId: string; finding: Finding; mayAssign: boolean }) {
  const { workspaceId } = useParams();
  const members = useMembers(workspaceId).data ?? [];
  const notify = useToast();
  const assign = useAssignReviewer(projectId, finding.id);
  const [reviewer, setReviewer] = useState(finding.reviewer_id ?? "");
  const [due, setDue] = useState(finding.review_due_on ?? "");
  const nameOf = (id: string) => members.find((m) => m.user.id === id)?.user.full_name ?? "A former member";
  const live = finding.status !== "dismissed" && finding.status !== "merged";

  if (!mayAssign || !live) {
    if (!finding.reviewer_id && !finding.review_due_on) return null;
    return (
      <p className="small">
        {finding.reviewer_id ? `Assigned to ${nameOf(finding.reviewer_id)}` : "Not assigned"}
        {finding.review_due_on && `, due ${finding.review_due_on}`}
      </p>
    );
  }
  const changed = reviewer !== (finding.reviewer_id ?? "") || due !== (finding.review_due_on ?? "");
  return (
    <form
      className="review-assign"
      aria-label="Assignment"
      onSubmit={(event) => {
        event.preventDefault();
        assign.mutate({ reviewer_id: reviewer || null, due_on: due || null }, {
          onSuccess: () => notify("Assignment saved", "success"),
          onError: (error) => notify(error instanceof ApiError ? error.message : "Could not save it", "error"),
        });
      }}
    >
      <label>
        Reviewer
        <select className="select" value={reviewer} onChange={(e) => setReviewer(e.target.value)}>
          <option value="">Nobody yet</option>
          {reviewer && !members.some((m) => m.user.id === reviewer) && <option value={reviewer}>{nameOf(reviewer)}</option>}
          {members.map((m) => <option key={m.user.id} value={m.user.id}>{m.user.full_name}</option>)}
        </select>
      </label>
      <label>
        Decide by
        <input type="date" className="input" value={due} onChange={(e) => setDue(e.target.value)} />
      </label>
      <Button type="submit" size="sm" disabled={!changed} loading={assign.isPending}>Save</Button>
    </form>
  );
}
