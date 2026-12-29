import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch } from "../../api/client";
import { Badge, type BadgeTone } from "../../components/Badge";
import { Button } from "../../components/Button";
import type { IconName } from "../../components/Icon";
import { useToast } from "../../components/Toast";

// API by Parth (ADR-39, ADR-40): GET /projects/{p}/system-status, GET /projects/{p}/jobs?status=failed,
// POST /projects/{p}/jobs/{id}/retry. All need project.manage.

type ComponentState = "operational" | "rate_limited" | "unavailable" | "not_configured" | "unknown";

interface SystemStatus {
  checked_at: string;
  components: { component: string; state: ComponentState; detail: string | null; reported_at: string | null }[];
}

interface FailedJobs {
  items: { job_id: string; task: string; attempts: number; last_error: string | null; finished_at: string | null }[];
  total: number;
}

const NAMES: Record<string, string> = {
  api: "API",
  database: "Database",
  queue: "Job queue",
  document_extraction: "Document extraction",
  embeddings: "Similarity model",
  ai_classification: "AI classification",
  rule_based_analysis: "Rule-based analysis",
  backups: "Backups",
  audit_trail: "Audit trail",
};

const STATES: Record<ComponentState, { tone: BadgeTone; label: string; icon?: IconName }> = {
  operational: { tone: "approved", label: "Working", icon: "check" },
  rate_limited: { tone: "proposed", label: "Rate limited", icon: "clock" },
  unavailable: { tone: "conflict", label: "Not available" },
  not_configured: { tone: "neutral", label: "Not set up" },
  unknown: { tone: "neutral", label: "Not known yet", icon: "question" },
};

const TASKS: Record<string, string> = {
  "documents.process": "Reading an uploaded document",
  "analysis.run_document": "Analysing a document",
};

const REFRESH_MS = 30_000;

function when(value: string | null): string {
  return value ? new Date(value).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "";
}

/** System status (NFR-08): which parts work right now, and the background jobs that gave up. */
export function SystemStatusTab({ projectId }: { projectId: string }) {
  const status = useQuery({
    queryKey: ["system-status", projectId],
    queryFn: () => apiFetch<SystemStatus>(`/projects/${projectId}/system-status`),
    refetchInterval: REFRESH_MS,
  });
  return (
    <section aria-label="System status" className="form-stack">
      {status.isPending && <p className="muted">Checking…</p>}
      {status.isError && (
        <p role="alert">The status could not be read. {status.error instanceof ApiError ? status.error.message : ""}</p>
      )}
      {status.data && (
        <ul className="status-list" aria-label="Components">
          {status.data.components.map((part) => {
            const state = STATES[part.state];
            return (
              <li key={part.component}>
                <strong>{NAMES[part.component] ?? part.component}</strong>
                <Badge tone={state.tone} icon={state.icon}>
                  {state.label}
                </Badge>
                <span className="muted small">
                  {part.detail}
                  {part.reported_at && ` Last report: ${when(part.reported_at)}.`}
                </span>
              </li>
            );
          })}
        </ul>
      )}
      <FailedJobsList projectId={projectId} />
    </section>
  );
}

function FailedJobsList({ projectId }: { projectId: string }) {
  const queryClient = useQueryClient();
  const notify = useToast();
  const jobs = useQuery({
    queryKey: ["failed-jobs", projectId],
    queryFn: () => apiFetch<FailedJobs>(`/projects/${projectId}/jobs`, { query: { status: "failed" } }),
    refetchInterval: REFRESH_MS,
  });
  const retry = useMutation({
    mutationFn: (jobId: string) => apiFetch(`/projects/${projectId}/jobs/${jobId}/retry`, { method: "POST" }),
    onSuccess: () => {
      notify("Started again", "success");
      void queryClient.invalidateQueries({ queryKey: ["documents", projectId] });
    },
    onError: (error) => notify(error instanceof ApiError ? error.message : "Could not start it again", "error"),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["failed-jobs", projectId] }),
  });
  if (!jobs.data) return null;
  return (
    <div>
      <h2>Background jobs that failed</h2>
      {jobs.data.items.length === 0 ? (
        <p className="muted">None. Jobs that fail are tried up to four times before they show here.</p>
      ) : (
        <ul className="status-list" aria-label="Failed jobs">
          {jobs.data.items.map((job) => (
            <li key={job.job_id}>
              <strong>{TASKS[job.task] ?? job.task}</strong>
              <Button
                size="sm"
                loading={retry.isPending && retry.variables === job.job_id}
                onClick={() => retry.mutate(job.job_id)}
              >
                Try again
              </Button>
              <span className="muted small">
                {job.last_error} {job.attempts} attempt{job.attempts === 1 ? "" : "s"}, stopped {when(job.finished_at)}.
              </span>
            </li>
          ))}
        </ul>
      )}
      {jobs.data.total > jobs.data.items.length && (
        <p className="muted small">
          The latest {jobs.data.items.length} of {jobs.data.total}.
        </p>
      )}
    </div>
  );
}
