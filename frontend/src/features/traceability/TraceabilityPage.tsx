import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ApiError, apiFetch } from "../../api/client";
import { apiDownload } from "../../api/download";
import type { Page, RequirementState, UUID } from "../../api/types";
import { useProjectRealtime } from "../../app/socket";
import { Badge } from "../../components/Badge";
import { Button } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { Icon } from "../../components/Icon";
import { Loading } from "../../components/Loading";
import { useToast } from "../../components/Toast";

const GAPS = ["unowned", "unlinked", "undecided", "unbaselined"] as const;
type Gap = (typeof GAPS)[number];

const GAP_LABEL: Record<Gap, string> = {
  unowned: "No owner",
  unlinked: "No relation",
  undecided: "Open finding",
  unbaselined: "Not in a baseline",
};

export interface TraceLine {
  requirement_id: UUID;
  source_req_id: string | null;
  body: string;
  state: RequirementState;
  version: number;
  owner_name: string | null;
  source: string;
  related: { requirement_id: UUID; label: string; relation: string }[];
  findings_open: number;
  findings_decided: number;
  changes: { change_request_id: UUID; key: string; status: string }[];
  baseline: string | null;
  baseline_version: number | null;
  gaps: Gap[];
}
type TracePage = Page<TraceLine> & { gap_counts: Record<Gap, number> };

const PAGE_SIZE = 50;

/** Requirements traceability matrix (DR-06, ADR-52): each requirement from its source to the
 *  baseline that holds it, and what is missing on the way. The filter is in the address. */
export function TraceabilityPage() {
  const { workspaceId = "", projectId = "" } = useParams();
  useProjectRealtime(projectId);
  const base = `/w/${workspaceId}/p/${projectId}`;
  const [params, setParams] = useSearchParams();
  const gap = GAPS.find((item) => item === params.get("gap"));
  const page = Math.max(1, Math.floor(Number(params.get("page"))) || 1);
  const offset = (page - 1) * PAGE_SIZE;
  const notify = useToast();
  const [saving, setSaving] = useState(false);

  // "requirements" first: whatever refreshes the requirements refreshes this too.
  const { data, error, isFetching, refetch } = useQuery({
    queryKey: ["requirements", projectId, "traceability", gap, offset],
    queryFn: ({ signal }) =>
      apiFetch<TracePage>(`/projects/${projectId}/traceability`, { query: { gap, limit: PAGE_SIZE, offset }, signal }),
    placeholderData: keepPreviousData,
  });

  const show = (next: { gap?: Gap; page?: number }) => {
    const query = new URLSearchParams();
    if (next.gap) query.set("gap", next.gap);
    if (next.page && next.page > 1) query.set("page", String(next.page));
    setParams(query);
  };
  const download = () => {
    setSaving(true);
    apiDownload(`/projects/${projectId}/traceability`, "traceability.csv", { format: "csv", ...(gap && { gap }) })
      .catch((failure: unknown) => notify(failure instanceof ApiError ? failure.message : "The download failed", "error"))
      .finally(() => setSaving(false));
  };
  const total = data?.total ?? 0;

  return (
    <div className="page">
      <div className="page-header">
        <div>
          <h1>Traceability</h1>
          <p className="page-sub">
            Each requirement from its source to the baseline that holds it. Rejected and deprecated ones are left out.
          </p>
        </div>
        <Button disabled={saving || total === 0} onClick={download}>
          <Icon name="download" />
          {saving ? "Preparing…" : "Download CSV"}
        </Button>
      </div>

      <div className="toolbar">
        <div className="pill-group" role="group" aria-label="Show what is missing">
          <button type="button" className="pill" aria-pressed={!gap} onClick={() => show({})}>
            All
          </button>
          {GAPS.map((item) => (
            <button key={item} type="button" className="pill" aria-pressed={gap === item} onClick={() => show({ gap: item })}>
              {GAP_LABEL[item]}
              {data ? ` (${data.gap_counts[item]})` : ""}
            </button>
          ))}
        </div>
      </div>

      {error ? (
        <div className="card empty-state error-state" role="alert">
          Could not load the matrix. <Button size="sm" onClick={() => void refetch()}>Try again</Button>
        </div>
      ) : !data ? (
        <Loading lines={8} />
      ) : total === 0 ? (
        <EmptyState icon="trace" title={gap ? "Nothing is missing here." : "No requirements yet."} />
      ) : (
        <>
          {/* Wider than a phone: the box scrolls, and takes focus so the arrow keys can do it. */}
          <div className="table-wrap trace-wrap" tabIndex={0} role="region" aria-label="Traceability matrix" aria-busy={isFetching}>
            <table className="table trace-table">
              <thead>
                <tr>
                  {["Requirement", "Source", "Related to", "Findings", "Change requests", "Baseline", "Missing"].map((name) => (
                    <th key={name} scope="col">{name}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.items.map((line) => (
                  <tr key={line.requirement_id}>
                    <th scope="row">
                      <Link to={`${base}/map?focus=${line.requirement_id}`}>
                        {line.source_req_id ?? "Unnumbered"}
                      </Link>
                      <span className="muted small"> {line.state.replace("_", " ")} v{line.version}</span>
                      <p title={line.body}>{line.body}</p>
                      <span className="muted small">{line.owner_name}</span>
                    </th>
                    <td>{line.source}</td>
                    <td>
                      <ul>
                        {line.related.map((other) => (
                          <li key={`${other.relation} ${other.requirement_id}`}>
                            {other.relation}{" "}
                            <Link to={`${base}/map?focus=${other.requirement_id}`}>{other.label}</Link>
                          </li>
                        ))}
                      </ul>
                    </td>
                    <td>
                      {line.findings_open + line.findings_decided > 0 &&
                        `${line.findings_open} open, ${line.findings_decided} decided`}
                    </td>
                    <td>
                      <ul>
                        {line.changes.map((change) => (
                          <li key={change.change_request_id}>
                            <Link to={`${base}/changes/${change.change_request_id}`}>{change.key}</Link>{" "}
                            <span className="muted small">{change.status.replace("_", " ")}</span>
                          </li>
                        ))}
                      </ul>
                    </td>
                    <td>{line.baseline && `${line.baseline} (v${line.baseline_version})`}</td>
                    <td>
                      {line.gaps.map((item) => (
                        <Badge key={item} tone="proposed" icon="gap">{GAP_LABEL[item]}</Badge>
                      ))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="pager">
            <span className="muted" aria-live="polite">
              Showing {Math.min(offset + 1, total)}–{Math.min(offset + PAGE_SIZE, total)} of {total}
            </span>
            <Button size="sm" disabled={page === 1} onClick={() => show({ gap, page: page - 1 })}>Previous</Button>
            <Button size="sm" disabled={offset + PAGE_SIZE >= total} onClick={() => show({ gap, page: page + 1 })}>Next</Button>
          </div>
        </>
      )}
    </div>
  );
}
