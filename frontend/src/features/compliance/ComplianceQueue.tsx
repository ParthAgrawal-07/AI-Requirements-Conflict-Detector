import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError } from "../../api/client";
import { usePermissions } from "../../app/usePermissions";
import { Button } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { Badge } from "../../components/Badge";
import { Icon } from "../../components/Icon";
import { LoadError } from "../../components/LoadError";
import { Loading } from "../../components/Loading";
import { LongTableBody, rowCount } from "../../components/LongTableBody";
import { useToast } from "../../components/Toast";
import { downloadTrail, useComplianceQueue, type QueueItem } from "./api";

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

/** How long something has waited, in days: what a queue is read for. */
function waited(iso: string | null): string {
  if (!iso) return "—";
  const days = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 86_400_000));
  return days === 0 ? "Since today" : `Waiting ${days} day${days === 1 ? "" : "s"}`;
}

/** The queue by what the reviewer has to do; the first group that matches takes the item. */
const TASKS: { title: string; hint: string; action: string; takes: (item: QueueItem) => boolean }[] = [
  {
    title: "Decide what to do about a problem",
    hint: "The analysis found something on a protected requirement. Say whether it is real.",
    action: "Decide",
    takes: (item) => item.kind === "finding",
  },
  {
    title: "Approve a change",
    hint: "Someone wants to reword a protected requirement. It cannot go in without you.",
    action: "Review",
    takes: (item) => item.kind === "change_request" && item.status !== "approved",
  },
  {
    title: "Sign off the current wording",
    hint: "Read the requirement as it stands and confirm that it is compliant.",
    action: "Sign off",
    takes: (item) => item.kind === "signoff",
  },
  { title: "Approved by compliance, not merged yet", hint: "", action: "Open", takes: () => true },
];

/** The compliance queue (Abhijeet — US-18, FR-36, NFR-13; interface design §14): what waits for a
 *  compliance reviewer — findings to decide, change requests to approve, requirements to sign
 *  off, grouped by that task, longest wait first — then every protected requirement with its sign-off, and the audit trail as CSV or JSON. */
export function ComplianceQueue() {
  const { workspaceId = "", projectId = "" } = useParams();
  const { can, isLoading } = usePermissions({ projectId });
  const allowed = can("protected.signoff") || can("req.protect") || can("audit.export");
  const queue = useComplianceQueue(projectId, allowed);
  const notify = useToast();
  const [exporting, setExporting] = useState<string | null>(null);
  const base = `/w/${workspaceId}/p/${projectId}`;

  const href = (item: QueueItem): string => {
    if (item.kind === "finding") return `${base}/findings?finding=${item.id}`;
    if (item.kind === "change_request") return `${base}/changes/${item.id}`;
    return `${base}/map?focus=${item.requirement_ids[0] ?? ""}`;
  };
  const exportTrail = async (format: "csv" | "json") => {
    setExporting(format);
    try {
      await downloadTrail(projectId, format);
      notify("Audit trail exported — the export itself is recorded", "success");
    } catch (error) {
      notify(error instanceof ApiError ? error.message : "The export failed", "error");
    } finally {
      setExporting(null);
    }
  };

  if (isLoading) return <div className="page"><Loading /></div>;
  if (!allowed) {
    return (
      <div className="page">
        <div className="page-header">
          <h1>Compliance</h1>
        </div>
        {/* Mirrors the backend grants: req.protect / audit.export (Owner, Admin, Compliance
            Reviewer) and protected.signoff (Compliance Reviewer). */}
        <EmptyState icon="shield" title="The compliance queue is not available to your role">
          Workspace owners, admins and compliance reviewers see it. Ask one of them if a requirement needs
          protecting or signing off.
        </EmptyState>
      </div>
    );
  }
  const data = queue.data;
  const pending = [...(data?.pending ?? [])].sort((a, b) => (a.since ?? "9").localeCompare(b.since ?? "9"));
  const tasks = TASKS.map((task) => ({
    ...task,
    items: pending.filter((item) => TASKS.find((candidate) => candidate.takes(item)) === task),
  })).filter((task) => task.items.length > 0);
  return (
    <div className="page compliance-page">
      <header className="page-header">
        <div>
          <h1>Compliance</h1>
          <p className="page-sub">
            Protected requirements only change when a compliance reviewer agrees. Every decision is recorded.
          </p>
        </div>
        {can("audit.export") && (
          <div className="page-actions" role="group" aria-label="Download the audit trail">
            <span className="muted small">Audit trail</span>
            <Button loading={exporting === "csv"} onClick={() => void exportTrail("csv")}>
              <Icon name="download" />
              CSV
            </Button>
            <Button loading={exporting === "json"} onClick={() => void exportTrail("json")}>
              <Icon name="download" />
              JSON
            </Button>
          </div>
        )}
      </header>
      {queue.isLoading && <Loading />}
      {queue.isError && <LoadError query={queue}>The compliance queue could not be loaded.</LoadError>}
      {data && (
        <>
          <section aria-labelledby="queue-pending">
            <h2 id="queue-pending" className="section-title">Waiting for compliance ({data.pending.length})</h2>
            {data.pending.length === 0 ? (
              <p className="muted">Nothing is waiting.</p>
            ) : (
              tasks.map(({ title, hint, action, items }) => (
                <div key={title} className="queue-task">
                  <h3>
                    {title} <span className="count">{items.length}</span>
                  </h3>
                  {hint && <p className="muted small">{hint}</p>}
                  <ul className="row-list">
                    {items.map((item) => (
                      <li key={`${item.kind}-${item.id}`} className="row-item">
                        <p className="row-title">{item.title}</p>
                        <p className="row-meta" title={item.since ? when(item.since) : undefined}>
                          {waited(item.since)}
                          {item.done_by_name && ` · ${item.done_by_name}`}
                        </p>
                        <div className="row-tags">
                          <Link className="btn btn-sm" to={href(item)} aria-label={`${action}: ${item.title}`}>
                            {action}
                          </Link>
                        </div>
                      </li>
                    ))}
                  </ul>
                </div>
              ))
            )}
          </section>
          <section aria-labelledby="queue-protected">
            <h2 id="queue-protected" className="section-title">Protected requirements ({data.protected.length})</h2>
            {data.protected.length === 0 ? (
              <p className="muted">No requirement is protected yet. Mark one from its drawer on the map.</p>
            ) : (
              <div className="table-wrap">
                <table className="table" aria-rowcount={rowCount(data.protected.length)}>
                  <thead>
                    <tr>
                      <th scope="col">Requirement</th>
                      <th scope="col">Why it is protected</th>
                      <th scope="col">Sign-off</th>
                    </tr>
                  </thead>
                  <LongTableBody items={data.protected} columns={3} itemKey={(row) => row.requirement_id}>
                    {(row) => {
                      const current = row.signed_off_version === row.current_version;
                      return (
                        <>
                          <td>
                            <Link to={`${base}/map?focus=${row.requirement_id}`}>
                              {row.label}
                            </Link>
                            <div className="muted small">
                              {row.state.replace("_", " ")} · v{row.current_version}
                            </div>
                          </td>
                          <td>
                            {row.protection_reason ?? <span className="muted">No reason given</span>}
                            {row.protected_at && (
                              <div className="muted small">
                                {row.protected_by_name && `${row.protected_by_name} · `}
                                {when(row.protected_at)}
                              </div>
                            )}
                          </td>
                          <td>
                            {current ? (
                              <Badge tone="approved">Signed off v{row.signed_off_version}</Badge>
                            ) : (
                              <Badge tone="proposed">
                                {row.signed_off_version === null
                                  ? "Not signed off"
                                  : `Signed off v${row.signed_off_version} — v${row.current_version} needs sign-off`}
                              </Badge>
                            )}
                            {row.signed_off_by_name && <div className="muted small">{row.signed_off_by_name}</div>}
                          </td>
                        </>
                      );
                    }}
                  </LongTableBody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}
