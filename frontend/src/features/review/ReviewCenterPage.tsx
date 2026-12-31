import { useEffect, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ApiError } from "../../api/client";
import type { UUID } from "../../api/types";
import { useAuth } from "../../app/auth";
import { useProjectRealtime } from "../../app/socket";
import { usePermissions } from "../../app/usePermissions";
import { Button } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { FilterFold } from "../../components/FilterFold";
import { Loading } from "../../components/Loading";
import { useToast } from "../../components/Toast";
import { LoadError } from "../../components/LoadError";
import { useDebounced } from "../../hooks/useDebounced";
import { DiscussionPanel } from "../discussion/DiscussionPanel";
import { FindingBody } from "../findings/FindingDrawer";
import {
  isProtected,
  SEVERITY_WORD,
  useFinding,
  useReviewFinding,
  type Finding,
  type FindingCategory,
  type ReviewAction,
  type Severity,
} from "../findings/api";
import { AssignReviewer } from "./AssignReviewer";
import type { ReviewMode } from "./ReviewActions";
import { ReviewQueue } from "./ReviewQueue";
import { labelsOf, useAskClarification, useReviewProgress, useReviewQueue } from "./api";
import { useShortcuts } from "./useShortcuts";

const CATEGORIES: FindingCategory[] = ["Conflicting", "Duplicate", "Dependent", "Ambiguous", "Incomplete"];
const SEVERITIES = Object.keys(SEVERITY_WORD) as Severity[];
const SHORTCUTS = [
  ["J", "next"],
  ["K", "previous"],
  ["A", "accept"],
  ["D", "dismiss"],
  ["C", "ask for clarification"],
  ["/", "search"],
  ["Esc", "close the form"],
];
/** Undoing these brings the finding back as it was; a new category would stay. */
const UNDOABLE: Partial<Record<ReviewAction, string>> = {
  confirm: "accepted",
  dismiss: "dismissed",
  merge: "merged",
};

/** The Review Center (US-10, ADR-46): the findings nobody has decided yet, one after the other,
 *  without going back to the list. A decision moves on to the next one and can be undone. */
export function ReviewCenterPage() {
  const { workspaceId = "", projectId = "" } = useParams();
  const { user } = useAuth();
  const { can } = usePermissions({ projectId });
  const notify = useToast();
  useProjectRealtime(projectId);
  const [params, setParams] = useSearchParams();
  const [search, setSearch] = useState(params.get("q") ?? "");
  const q = useDebounced(search.trim(), 300);
  const mine = params.get("mine") === "true";
  const queue = useReviewQueue(projectId, {
    category: CATEGORIES.find((item) => item === params.get("category")),
    severity: SEVERITIES.find((item) => item === params.get("severity")),
    reviewer: mine ? user?.id : undefined,
    overdue: params.get("overdue") === "true" || undefined,
    q: q || undefined,
    sort: params.get("sort") === "severity" ? "severity" : "evidence",
  });
  const progress = useReviewProgress(projectId).data;
  const pages = queue.data?.pages ?? [];
  const items = [...new Map(pages.flatMap((page) => page.items).map((f) => [f.id, f])).values()];
  const total = pages[pages.length - 1]?.total ?? 0;

  const currentId = params.get("finding") ?? items[0]?.id ?? null;
  const index = items.findIndex((item) => item.id === currentId);
  const current = useFinding(currentId);
  // The list holds the whole finding, so the next one shows (and takes shortcuts) at once.
  const finding = current.data ?? items[index];

  const [mode, setMode] = useState<ReviewMode>(null);
  const [last, setLast] = useState<{ finding: Finding; action: ReviewAction } | null>(null);
  const undo = useReviewFinding(projectId);
  const ask = useAskClarification();
  const heading = useRef<HTMLHeadingElement>(null);
  const searchField = useRef<HTMLInputElement>(null);

  // Read ahead, so "next" never waits at the end of a page.
  const { hasNextPage, isFetching, fetchNextPage } = queue;
  useEffect(() => {
    if (hasNextPage && !isFetching && index >= items.length - 5) void fetchNextPage();
  }, [hasNextPage, isFetching, fetchNextPage, index, items.length]);

  function update(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== "finding") next.delete("finding");
    setParams(next, { replace: true });
  }

  function open(id: UUID | undefined) {
    setMode(null);
    update("finding", id ?? "");
    heading.current?.focus();
  }

  const step = (by: 1 | -1) => {
    const target = items[index < 0 ? 0 : index + by];
    if (target) open(target.id);
  };

  const mayReview = finding
    ? isProtected(finding) ? can("protected.signoff") : can("finding.review")
    : false;
  const undecided = finding?.status === "flagged";

  function askQuestion() {
    if (!finding || !undecided || !can("finding.review")) return;
    ask.mutate(finding.id, {
      onSuccess: () => notify("A clarification question is being written", "success"),
      onError: (error) => notify(error instanceof ApiError ? error.message : "Could not ask", "error"),
    });
  }

  const [shortcuts, setShortcuts] = useShortcuts({
    j: () => step(1),
    k: () => step(-1),
    a: () => mayReview && undecided && setMode("confirm"),
    d: () => mayReview && undecided && setMode("dismiss"),
    c: askQuestion,
    "/": () => searchField.current?.focus(),
    Escape: () => {
      setMode(null);
      heading.current?.focus();
    },
  });

  function decided(done: Finding, action: ReviewAction) {
    if (action === "escalate" || action === "reopen") return; // it still waits for a decision
    setLast({ finding: done, action });
    const at = items.findIndex((item) => item.id === done.id);
    open((at < 0 ? items[0] : items[at + 1] ?? items[at - 1])?.id);
  }

  const done = progress ? progress.total - progress.waiting : 0;
  return (
    <div className="page review-center">
      <div className="page-header">
        <div>
          <h1>Review Center</h1>
          <p className="page-sub">The findings nobody has decided yet, one after the other.</p>
        </div>
        <Link className="btn" to={`/w/${workspaceId}/p/${projectId}/findings`}>All findings</Link>
      </div>

      {progress && progress.total > 0 && (
        <div className="review-progress">
          <progress max={progress.total} value={done} aria-label="Findings decided" />
          <span>
            {done} of {progress.total} decided
            {progress.waiting_for_me > 0 && ` · ${progress.waiting_for_me} for you`}
            {progress.overdue > 0 && <strong> · {progress.overdue} past the due date</strong>}
          </span>
        </div>
      )}

      <FilterFold active={["category", "severity", "mine", "overdue"].filter((key) => params.get(key)).length + (search ? 1 : 0)}>
        <div className="filters" role="group" aria-label="Choose what to review">
          <label>
            Search
            <input ref={searchField} type="search" className="input" value={search} maxLength={200}
              placeholder="ID or words" onChange={(e) => { setSearch(e.target.value); update("finding", ""); }} />
          </label>
          <label>
            Category
            <select className="select" value={params.get("category") ?? ""} onChange={(e) => update("category", e.target.value)}>
              <option value="">All</option>
              {CATEGORIES.map((item) => <option key={item}>{item}</option>)}
            </select>
          </label>
          <label>
            Severity
            <select className="select" value={params.get("severity") ?? ""} onChange={(e) => update("severity", e.target.value)}>
              <option value="">All</option>
              {SEVERITIES.map((key) => <option key={key} value={key}>{SEVERITY_WORD[key]}</option>)}
            </select>
          </label>
          <label>
            Show first
            <select className="select" value={params.get("sort") ?? ""} onChange={(e) => update("sort", e.target.value)}>
              <option value="">Best supported</option>
              <option value="severity">Most severe</option>
            </select>
          </label>
          <div className="filter-checks">
          <label className="checkbox">
            <input type="checkbox" checked={mine} onChange={(e) => update("mine", e.target.checked ? "true" : "")} />
            Assigned to me
          </label>
          <label className="checkbox">
            <input type="checkbox" checked={params.get("overdue") === "true"}
              onChange={(e) => update("overdue", e.target.checked ? "true" : "")} />
            Past the due date
          </label>
          </div>
        </div>
      </FilterFold>

      {last && (
        <p className="review-last" role="status">
          {labelsOf(last.finding)}: {UNDOABLE[last.action] ?? "reclassified"}.{" "}
          {UNDOABLE[last.action] && (
            <Button size="sm" variant="ghost" loading={undo.isPending} onClick={() =>
              undo.mutate({ findingId: last.finding.id, input: { action: "reopen" } }, {
                onSuccess: () => { setLast(null); open(last.finding.id); },
                onError: (error) => notify(error instanceof ApiError ? error.message : "Could not undo it", "error"),
              })}>
              Undo
            </Button>
          )}
        </p>
      )}

      {queue.isError && (
        <div role="alert" className="page-state">
          The findings could not be loaded.{" "}
          <Button size="sm" onClick={() => void queue.refetch()}>Try again</Button>
        </div>
      )}
      <div className="review-columns">
        <ReviewQueue projectId={projectId} items={items} total={total} currentId={currentId} onOpen={open} />
        <section className="review-main" aria-label="Finding">
          <div className="review-steps">
            <h2 ref={heading} tabIndex={-1}>
              {finding ? `${finding.category}: ${labelsOf(finding)}` : "Finding"}
            </h2>
            {index >= 0 && <span className="muted">{index + 1} of {total}</span>}
            <Button size="sm" disabled={index <= 0} onClick={() => step(-1)}>Previous</Button>
            <Button size="sm" disabled={items.length === 0 || index === items.length - 1} onClick={() => step(1)}>Next</Button>
          </div>
          {!finding && (queue.isLoading || current.isLoading) && <Loading lines={6} />}
          {current.isError && !finding && <LoadError query={current}>This finding could not be loaded.</LoadError>}
          {queue.isSuccess && !currentId && (
            <div aria-live="polite">
              <EmptyState icon="review" title="Nothing is waiting here">
                Every finding that matches has a decision.
              </EmptyState>
            </div>
          )}
          {finding && (
            <div key={finding.id} className="review-finding">
              <FindingBody projectId={projectId} finding={finding} review={{ mode, onMode: setMode, onDone: decided, keys: shortcuts }} />
              {undecided && !finding.clarification && can("finding.review") &&
                ["Conflicting", "Ambiguous", "Incomplete"].includes(finding.category) && (
                <Button size="sm" loading={ask.isPending} onClick={askQuestion}>Ask for clarification</Button>
              )}
              <AssignReviewer projectId={projectId} finding={finding} mayAssign={mayReview} />
              {finding.requirements.map((requirement) => (
                <Discussion key={requirement.id} projectId={projectId} id={requirement.id} label={requirement.label} />
              ))}
            </div>
          )}
        </section>
      </div>

      <footer className="review-keys muted small">
        <label className="checkbox">
          <input type="checkbox" checked={shortcuts} onChange={(e) => setShortcuts(e.target.checked)} />
          Keyboard shortcuts
        </label>
        {shortcuts && SHORTCUTS.map(([key, what]) => <span key={key}><kbd>{key}</kbd> {what}</span>)}
      </footer>
    </div>
  );
}

/** The requirement's own discussion (US-53), loaded only when somebody opens it. */
function Discussion({ projectId, id, label }: { projectId: string; id: UUID; label: string | null }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="review-discussion" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>Discuss {label ?? "this requirement"}</summary>
      {open && <DiscussionPanel projectId={projectId} requirementId={id} label={label} />}
    </details>
  );
}
