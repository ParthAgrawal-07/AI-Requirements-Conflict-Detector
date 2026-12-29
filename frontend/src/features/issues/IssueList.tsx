import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ApiError } from "../../api/client";
import { ago } from "../../app/ago";
import { useAuth } from "../../app/auth";
import { useProjectRealtime } from "../../app/socket";
import { useAddress } from "../../app/useAddress";
import { usePermissions } from "../../app/usePermissions";
import { Badge } from "../../components/Badge";
import { useKeptText } from "../../app/useKeptText";
import { Button } from "../../components/Button";
import { Drawer } from "../../components/Drawer";
import { EmptyState } from "../../components/EmptyState";
import { Icon, type IconName } from "../../components/Icon";
import { LoadError } from "../../components/LoadError";
import { Loading } from "../../components/Loading";
import { scopeFromParams } from "../dashboard/drilldown";
import { ScopeNote } from "../dashboard/ScopeNote";
import { useToast } from "../../components/Toast";
import { SeverityBadge } from "../findings/SeverityBadge";
import { RequirementsPicker } from "../requirements/RequirementPicker";
import {
  CLOSE_REASON_TEXT,
  ownLabels,
  severityOf,
  sourceOf,
  titleOf,
  useCreateIssue,
  useIssues,
  type Issue,
  type IssueStatus,
} from "./api";
import { RaiseConcernDialog } from "./RaiseConcernDialog";

const PAGE = 25;
const STATUS_FILTERS: { value: IssueStatus | undefined; label: string }[] = [
  { value: "open", label: "Open" },
  { value: "closed", label: "Closed" },
  { value: undefined, label: "All" },
];

/** What "Show" offers, as the API reads it: a label the app writes, or ``auto``. */
const KINDS: { id: string; text: string; label?: string }[] = [
  { id: "conflicting", text: "Conflicts", label: "conflicting" },
  { id: "duplicate", text: "Possible duplicates", label: "duplicate" },
  { id: "severe", text: "High severity", label: "severity:high" },
  { id: "concern", text: "Raised by a person", label: "concern" },
  { id: "auto", text: "Found by the analysis" },
];

const LOOK: [label: string, icon: IconName, tone: string][] = [
  ["conflicting", "warning", "issue-conflict"],
  ["duplicate", "copy", "issue-duplicate"],
  ["dependent", "link", ""],
];

/** What kind of problem it is, as an icon before its title (the title says it in words). */
function KindIcon({ issue }: { issue: Issue }) {
  const [, icon, tone] = LOOK.find(([label]) => issue.labels.includes(label)) ?? ["", "question", ""];
  return (
    <span className={`issue-icon ${tone}`}>
      <Icon name={icon as IconName} size={15} />
    </span>
  );
}

const and = (names: string[]) => names.join(", ").replace(/, ([^,]*)$/, " and $1");

/** Who it waits for, where it came from and how old it is, in one sentence-like line. */
function facts(issue: Issue, me: string | undefined): string {
  const source = sourceOf(issue);
  const author = issue.author?.full_name;
  const people = [...issue.assignees]
    .sort((a, b) => Number(b.id === me) - Number(a.id === me))
    .map((person) => (person.id === me ? "you" : person.full_name));
  const missing = issue.requirements.filter((r) => !r.label || !issue.title.includes(r.label));
  return [
    people.length > 0 ? `For ${and(people)}` : "Nobody is assigned",
    missing.length > 0 && `about ${and(issue.requirements.map((r) => r.label ?? "an unnumbered requirement"))}`,
    source === "AI" ? "found by the analysis" : source === "Rule" ? "found by a rule check" : author && `raised by ${author}`,
    ago(issue.created_at),
    issue.comment_count > 0 && `${issue.comment_count} comment${issue.comment_count === 1 ? "" : "s"}`,
    issue.close_reason && CLOSE_REASON_TEXT[issue.close_reason],
  ]
    .filter(Boolean)
    .join(" · ");
}

/** The project's issues (US-52, Issues board): open first, by status, kind, label and "assigned to
 *  me", each with what is wrong, who it is for and how bad it is. A member who may open issues
 *  opens one here, or raises a concern (US-56): the first question of "New issue" tells which. */
export function IssueList() {
  const { workspaceId = "", projectId = "" } = useParams();
  useProjectRealtime(projectId);
  const { user } = useAuth();
  const { can } = usePermissions({ projectId });
  const navigate = useNavigate();
  const [params, change] = useAddress(); // the dashboard's "closed" tile opens closed issues
  const asked = params.get("status");
  const status: IssueStatus | undefined = asked === "all" ? undefined : asked === "closed" ? "closed" : "open";
  const scope = scopeFromParams(params); // a filtered dashboard card's issues (FR-28, B16)
  const kind = params.get("auto") === "true" ? "auto" : (params.get("kind") ?? "");
  const mine = params.get("mine") === "true";
  const label = params.get("label") ?? "";
  const [typedLabel, setTypedLabel] = useState(label); // the address follows a moment behind the keys
  const [offset, setOffset] = useState(0);
  const [adding, setAdding] = useState<"ask" | "issue" | "concern" | null>(null);
  const kindLabel = KINDS.find((item) => item.id === kind)?.label;
  const issues = useIssues(projectId, {
    status,
    label: kindLabel ?? (label || undefined),
    assignee: mine ? user?.id : undefined,
    auto: kind === "auto" || undefined,
    limit: PAGE,
    offset,
  }, scope);
  const page = issues.data;
  const base = `/w/${workspaceId}/p/${projectId}`;
  // A page past the end (the list shrank under the filter or by other people's changes) would
  // show "No issues here" with no pager to go back: step back to the last page (review B18).
  const total = page?.total;
  useEffect(() => {
    if (total !== undefined && offset > 0 && offset >= total) {
      setOffset(Math.max(0, Math.floor((total - 1) / PAGE) * PAGE));
    }
  }, [offset, total]);

  // The API takes one label: a kind that is one and a typed one replace each other.
  const byLabel = (next: string) => {
    setTypedLabel(next);
    change({ label: next || null, ...(kindLabel ? { kind: null } : {}) });
    setOffset(0);
  };

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>Issues</h1>
          <p className="page-sub">
            Problems and questions the team has to settle. Open one, agree on an answer, then change the wording or
            close it.
          </p>
        </div>
        {can("issue.open") && (
          <Button variant="primary" onClick={() => setAdding("ask")}>
            <Icon name="plus" />
            New issue
          </Button>
        )}
      </header>

      <ScopeNote scope={scope} ownerIsMe={scope.owner === user?.id} clearTo={`${base}/issues`} />
      <div className="filters" role="group" aria-label="Filter issues">
        <div className="pill-group">
          {STATUS_FILTERS.map((filter) => (
            <button
              key={filter.label}
              type="button"
              className="pill"
              aria-pressed={status === filter.value}
              onClick={() => {
                change({ status: filter.value === "open" ? null : (filter.value ?? "all") });
                setOffset(0);
              }}
            >
              {filter.label}
            </button>
          ))}
        </div>
        <button
          type="button"
          className="pill"
          aria-pressed={mine}
          onClick={() => {
            change({ mine: mine ? null : "true" });
            setOffset(0);
          }}
        >
          Assigned to me
        </button>
        <label>
          Show
          <select
            value={kind}
            onChange={(e) => {
              const next = e.target.value;
              if (KINDS.find((item) => item.id === next)?.label) setTypedLabel("");
              change({
                auto: next === "auto" ? "true" : null,
                kind: next && next !== "auto" ? next : null,
                ...(KINDS.find((item) => item.id === next)?.label ? { label: null } : {}),
              });
              setOffset(0);
            }}
          >
            <option value="">Everything</option>
            {KINDS.map((item) => (
              <option key={item.id} value={item.id}>{item.text}</option>
            ))}
          </select>
        </label>
        <label>
          Label
          <input
            className="input"
            placeholder="Any"
            value={typedLabel}
            onChange={(e) => byLabel(e.target.value.trim().toLowerCase())}
          />
        </label>
      </div>

      {issues.isLoading && <Loading label="Loading issues…" lines={6} />}
      {issues.isError && <LoadError query={issues}>The issues could not be loaded.</LoadError>}
      {page && page.items.length === 0 && (
        <EmptyState icon="issues" title="No issues here">
          A conflict between two owners opens one by itself. You can open one for anything the team should settle.
        </EmptyState>
      )}
      {page && page.items.length > 0 && (
        <p className="muted small list-count">
          {page.total} {status ? `${status} ` : ""}issue{page.total === 1 ? "" : "s"}, newest first
        </p>
      )}
      <ul className="row-list">
        {page?.items.map((issue) => {
          const severity = severityOf(issue);
          const labels = ownLabels(issue);
          return (
            <li key={issue.id} className="row-item issue-row">
              <KindIcon issue={issue} />
              <div className="issue-main">
                <p className="row-title">
                  <span className="row-key">{issue.key}</span>{" "}
                  <Link to={`${base}/issues/${issue.id}`}>{titleOf(issue)}</Link>
                </p>
                {issue.body && <p className="issue-why">{issue.body}</p>}
                <p className="row-meta">{facts(issue, user?.id)}</p>
              </div>
              <div className="row-tags">
                {labels.map((l) => (
                  <button key={l} type="button" className="label-chip" title={`Show issues labelled ${l}`} onClick={() => byLabel(l)}>
                    {l}
                  </button>
                ))}
                {severity && <SeverityBadge finding={{ severity, severity_source: null }} />}
                {/* With the open ones or the closed ones on screen, the state is said once, above. */}
                {!status && (
                  <Badge tone={issue.status === "open" ? "info" : "neutral"} icon={issue.status === "open" ? "issues" : "check"}>
                    {issue.status === "open" ? "Open" : "Closed"}
                  </Badge>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      {page && page.total > PAGE && (
        <nav className="pager" aria-label="Pages">
          <Button size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
            Previous
          </Button>
          <span className="muted">
            {offset + 1}–{Math.min(offset + PAGE, page.total)} of {page.total}
          </span>
          <Button size="sm" disabled={offset + PAGE >= page.total} onClick={() => setOffset(offset + PAGE)}>
            Next
          </Button>
        </nav>
      )}

      <Drawer open={adding === "ask"} onClose={() => setAdding(null)} title="New issue">
        <h3 className="mini-title">What is it about?</h3>
        <div className="new-issue-kinds">
          <button type="button" className="choice" onClick={() => setAdding("concern")}>
            <Icon name="warning" />
            <span>
              <strong>Something is wrong with a requirement</strong>
              <span className="muted">
                Two of them clash or repeat each other, or one is unclear or incomplete. It is also listed under
                Findings, with your name.
              </span>
            </span>
          </button>
          <button type="button" className="choice" onClick={() => setAdding("issue")}>
            <Icon name="question" />
            <span>
              <strong>A question or a decision</strong>
              <span className="muted">Start a discussion about one or more requirements, and close it once it is settled.</span>
            </span>
          </button>
        </div>
      </Drawer>
      {adding === "issue" && (
        <NewIssueDrawer
          open
          onClose={() => setAdding(null)}
          projectId={projectId}
          onCreated={(id) => navigate(`${base}/issues/${id}`)}
        />
      )}
      {adding === "concern" && (
        <RaiseConcernDialog
          open
          onClose={() => setAdding(null)}
          projectId={projectId}
          onRaised={(concern) => navigate(`${base}/issues/${concern.issue_id}`)}
        />
      )}
    </div>
  );
}

function NewIssueDrawer({
  open,
  onClose,
  projectId,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  projectId: string;
  onCreated: (issueId: string) => void;
}) {
  const notify = useToast();
  const create = useCreateIssue(projectId);
  const [title, setTitle] = useKeptText(`issue.title.${projectId}`);
  const [body, setBody] = useKeptText(`issue.body.${projectId}`);
  const [picked, setPicked] = useState<string[]>([]);
  const [labels, setLabels] = useState("");
  return (
    <Drawer open={open} onClose={onClose} title="New issue">
      <form
        className="form-stack"
        onSubmit={(event) => {
          event.preventDefault();
          create.mutate(
            {
              title: title.trim(),
              body: body.trim(),
              requirement_ids: picked,
              labels: labels.split(",").map((l) => l.trim()).filter(Boolean),
            },
            {
              onSuccess: (issue) => {
                setTitle("");
                setBody("");
                notify(`${issue.key} opened`, "success");
                onCreated(issue.id);
              },
              onError: (error) => notify(error instanceof ApiError ? error.message : "Could not open it", "error"),
            },
          );
        }}
      >
        <label>
          Title
          <input required minLength={3} maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
        </label>
        <RequirementsPicker
          projectId={projectId}
          label="Requirements it is about"
          value={picked}
          onChange={setPicked}
        />
        <label>
          Description
          <textarea rows={4} maxLength={10000} value={body} onChange={(e) => setBody(e.target.value)} />
        </label>
        <label>
          Labels <span className="muted small">(comma-separated)</span>
          <input value={labels} onChange={(e) => setLabels(e.target.value)} />
        </label>
        <div className="row-actions">
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" disabled={!title.trim() || picked.length === 0} loading={create.isPending}>
            Open issue
          </Button>
        </div>
      </form>
    </Drawer>
  );
}
