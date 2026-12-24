import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useProjectRealtime } from "../../app/socket";
import { Badge } from "../../components/Badge";
import { usePermissions } from "../../app/usePermissions";
import { Button } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { Icon } from "../../components/Icon";
import { Loading } from "../../components/Loading";
import { ReviewTag } from "../../components/ReviewTag";
import { useReviewRequestedIds } from "../notifications/api";
import { scopeFromParams } from "../dashboard/drilldown";
import { ScopeNote } from "../dashboard/ScopeNote";
import { STATUS_TEXT, STATUS_TONE, useChangeRequests, type ChangeStatus } from "./api";

const PAGE = 25;
const FILTERS: { id: ChangeStatus | "all"; label: string }[] = [
  { id: "all", label: "All" },
  { id: "open", label: "Open" },
  { id: "needs_update", label: "Needs update" },
  { id: "approved", label: "Approved" },
  { id: "draft", label: "Drafts" },
  { id: "merged", label: "Merged" },
  { id: "closed", label: "Closed" },
];

/** The project's change requests, newest first (US-33). A new one starts from **Propose change**
 *  on a requirement (the map's drawer) or on an issue. */
export function ChangeRequestList() {
  const { workspaceId = "", projectId = "" } = useParams();
  useProjectRealtime(projectId);
  // A dashboard risk card opens the open ones (all three open statuses) at that risk, about the
  // card's requirements (FR-28, review B16) — until another status is chosen here.
  const [params] = useSearchParams();
  const scope = scopeFromParams(params);
  const [drill, setDrill] = useState(params.get("open") === "true");
  const [status, setStatus] = useState<ChangeStatus | "all">(drill ? "all" : "open");
  const [offset, setOffset] = useState(0);
  const list = useChangeRequests(
    projectId,
    {
      status: status === "all" ? undefined : status,
      open: drill || undefined,
      risk: drill ? (params.get("risk") ?? undefined) : undefined,
      limit: PAGE,
      offset,
    },
    scope,
  );
  const { can } = usePermissions({ projectId });
  const reviewMine = useReviewRequestedIds();
  const base = `/w/${workspaceId}/p/${projectId}`;
  const items = list.data?.items ?? [];
  const total = list.data?.total ?? 0;

  return (
    <div className="page">
      <header className="page-header">
        <h1>Change requests</h1>
        {can("rcr.open") && (
          <Link className="btn btn-primary" to={`${base}/changes/new`}>
            <Icon name="plus" />
            New change request
          </Link>
        )}
      </header>
      <ScopeNote scope={scope} clearTo={`${base}/changes`} />
      {drill && params.get("risk") && (
        <p className="muted small">
          Open requests whose latest checks rate them{" "}
          {params.get("risk") === "unknown" ? "not yet checked" : `${params.get("risk")} risk`}.
        </p>
      )}
      <div className="filters">
        <label>
          Status
          <select
            value={status}
            onChange={(e) => {
              setStatus(e.target.value as ChangeStatus | "all");
              setDrill(false);
              setOffset(0);
            }}
          >
            {FILTERS.map((f) => (
              <option key={f.id} value={f.id}>
                {f.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      {list.isLoading && <Loading />}
      {list.isError && <p role="alert">The change requests could not be loaded.</p>}
      {list.isSuccess && items.length === 0 && (
        <EmptyState icon="changes" title="No change requests here">
          Proposed changes to agreed requirements appear here for review.
        </EmptyState>
      )}
      <ul className="row-list">
        {items.map((change) => (
          <li key={change.id} className="row-item">
            <p className="row-title">
              <Link to={`${base}/changes/${change.id}`}>
                <span className="row-key">{change.key}</span> {change.kind === "deprecate" ? "Deprecate" : "Change"}{" "}
                {change.requirement.label ?? "a requirement"}
              </Link>
            </p>
            <p className="row-meta">
              {change.reason.length > 120 ? `${change.reason.slice(0, 117)}…` : change.reason} · by{" "}
              {change.proposer?.full_name ?? "a former member"}
              {change.resolves.length > 0 && ` · Resolves ${change.resolves.map((i) => i.key).join(", ")}`}
            </p>
            <p className="row-tags">
              <ReviewTag status={change.status} mine={reviewMine.has(change.id)} />
              <Badge tone={STATUS_TONE[change.status]}>{STATUS_TEXT[change.status]}</Badge>
            </p>
          </li>
        ))}
      </ul>
      {/* Also past the last page (an item closed under it): Previous must stay reachable. */}
      {(total > PAGE || offset > 0) && (
        <div className="pager">
          <Button size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
            Previous
          </Button>
          <Button size="sm" disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>
            Next
          </Button>
        </div>
      )}
    </div>
  );
}
