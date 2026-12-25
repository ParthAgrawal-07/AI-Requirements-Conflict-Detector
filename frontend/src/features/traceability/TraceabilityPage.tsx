import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ApiError, apiFetch } from "../../api/client";
import { apiDownload } from "../../api/download";
import type { Page, RequirementState, UUID } from "../../api/types";
import { useProjectRealtime } from "../../app/socket";
import { withoutLabel } from "../../components/BeforeAfter";
import { Button } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { Icon } from "../../components/Icon";
import { Loading } from "../../components/Loading";
import { useToast } from "../../components/Toast";

const GAPS = ["unowned", "unlinked", "undecided", "unbaselined"] as const;
type Gap = (typeof GAPS)[number];

/** What each check asks: the words for what is missing, for nothing missing, and how to put it right. */
const CHECKS: Record<Gap, { title: string; missing: string; none: string; fix: string }> = {
  unowned: {
    title: "Owner",
    missing: "have no owner",
    none: "Every requirement has one",
    fix: "These have no owner. Open one on the map and choose Ownership to ask for it or to give it to someone.",
  },
  unlinked: {
    title: "Links to others",
    missing: "are linked to nothing",
    none: "Every requirement is linked",
    fix: "These are not linked to any other requirement. Open one on the map and add a link under Discussion, such as “depends on”.",
  },
  undecided: {
    title: "Findings",
    missing: "have a finding to decide",
    none: "Every finding is decided",
    fix: "The analysis or a person reported something about these. Open one and say whether it is real.",
  },
  unbaselined: {
    title: "Baseline",
    missing: "are in no baseline",
    none: "Every approved one is in a baseline",
    fix: "These are approved, but no baseline holds their current version. The next baseline you create takes them in.",
  },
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
const COLUMNS = ["Requirement", "Owner", "Came from", "Linked to", "Findings", "Change requests", "Baseline"];

/** Something that is missing, where it belongs in the row, as the way to put it right. */
function Missing({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link className="trace-gap" to={to}>
      <Icon name="gap" size={13} />
      {children}
    </Link>
  );
}

/** "srs.pdf, page 3" on two lines; what was written here has no file to name. */
function Source({ source }: { source: string }) {
  if (source === "Post") return <>Written in a channel</>;
  const cut = source.search(/, (?=[^,]*$)/);
  if (cut < 0) return <>{source}</>;
  return (
    <>
      {source.slice(0, cut)}
      <span className="muted small"> {source.slice(cut + 2)}</span>
    </>
  );
}

function TraceRow({ line, base }: { line: TraceLine; base: string }) {
  const place = `${base}/map?focus=${line.requirement_id}`;
  const missing = new Set(line.gaps);
  const none = <span className="muted">None</span>;
  return (
    <tr role="row">
      <th role="rowheader" scope="row">
        <Link to={place}>{line.source_req_id ?? "Unnumbered"}</Link>
        <span className="muted small"> {line.state.replace("_", " ")}, version {line.version}</span>
        <p title={line.body}>{withoutLabel(line.body, line.source_req_id)}</p>
      </th>
      <td role="cell" data-label="Owner">
        {missing.has("unowned") ? <Missing to={place}>No owner</Missing> : line.owner_name}
      </td>
      <td role="cell" data-label="Came from"><Source source={line.source} /></td>
      <td role="cell" data-label="Linked to">
        {missing.has("unlinked") ? (
          <Missing to={place}>Not linked</Missing>
        ) : (
          <ul>
            {line.related.map((other) => (
              <li key={`${other.relation} ${other.requirement_id}`}>
                {other.relation} <Link to={`${base}/map?focus=${other.requirement_id}`}>{other.label}</Link>
              </li>
            ))}
          </ul>
        )}
      </td>
      <td role="cell" data-label="Findings">
        {line.findings_open > 0 && <Missing to={place}>{line.findings_open} to decide</Missing>}
        {line.findings_decided > 0 && <span className="muted small">{line.findings_decided} decided</span>}
        {line.findings_open + line.findings_decided === 0 && none}
      </td>
      <td role="cell" data-label="Change requests">
        {line.changes.length === 0 ? none : (
          <ul>
            {line.changes.map((change) => (
              <li key={change.change_request_id}>
                <Link to={`${base}/changes/${change.change_request_id}`}>{change.key}</Link>{" "}
                <span className="muted small">{change.status.replace("_", " ")}</span>
              </li>
            ))}
          </ul>
        )}
      </td>
      <td role="cell" data-label="Baseline">
        {line.baseline && (
          <span className="trace-baseline">
            {line.baseline}
            {line.baseline_version !== line.version && (
              <span className="muted small"> has version {line.baseline_version}</span>
            )}
          </span>
        )}
        {missing.has("unbaselined") ? (
          <Missing to={`${base}/baselines`}>{line.baseline ? `Version ${line.version} is in none` : "In no baseline"}</Missing>
        ) : (
          !line.baseline && <span className="muted">After approval</span>
        )}
      </td>
    </tr>
  );
}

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
            Follow each requirement from where it came from to the baseline it ended up in, and see what is still
            missing. Rejected and deprecated ones are left out.
          </p>
        </div>
        <Button disabled={saving || total === 0} onClick={download}>
          <Icon name="download" />
          {saving ? "Preparing…" : "Download CSV"}
        </Button>
      </div>

      {data && (
        <div className="trace-checks" role="group" aria-label="What is still missing">
          {GAPS.map((item) => {
            const { title, missing, none } = CHECKS[item];
            const count = data.gap_counts[item];
            const body = (
              <>
                <span className="kpi-label">{title}</span>
                {count > 0 ? (
                  <>
                    <span className="kpi-value">{count}</span>
                    <span className="trace-missing">{missing}</span>
                  </>
                ) : (
                  <span className="trace-ok"><Icon name="check" size={15} />{none}</span>
                )}
              </>
            );
            return count > 0 || gap === item ? (
              <button key={item} type="button" className="kpi" aria-pressed={gap === item} onClick={() => show({ gap: gap === item ? undefined : item })}>
                {body}
              </button>
            ) : (
              <div key={item} className="kpi">{body}</div>
            );
          })}
        </div>
      )}
      {gap && (
        <p className="trace-filter" role="status">
          <span>{CHECKS[gap].fix}</span>
          <Button size="sm" onClick={() => show({})}>Show all requirements</Button>
        </p>
      )}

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
          {/* Narrow screens show each row as a card, so the roles are written out: CSS that changes how
              a table is laid out takes them away. The box still scrolls, and takes the arrow keys. */}
          <div className="table-wrap trace-wrap" tabIndex={0} role="region" aria-label="Traceability matrix" aria-busy={isFetching}>
            <table className="table trace-table" role="table">
              <thead role="rowgroup">
                <tr role="row">
                  {COLUMNS.map((name) => (
                    <th key={name} role="columnheader" scope="col">{name}</th>
                  ))}
                </tr>
              </thead>
              <tbody role="rowgroup">
                {data.items.map((line) => (
                  <TraceRow key={line.requirement_id} line={line} base={base} />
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
