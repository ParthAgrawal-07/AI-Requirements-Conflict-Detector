import { Fragment, useState, type ReactNode } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ago } from "../../app/ago";
import { useAuth } from "../../app/auth";
import { useProjectRealtime } from "../../app/socket";
import { Badge } from "../../components/Badge";
import { usePermissions } from "../../app/usePermissions";
import { DiffSide, withoutLabel } from "../../components/BeforeAfter";
import { Button } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { Icon } from "../../components/Icon";
import { LoadError } from "../../components/LoadError";
import { Loading } from "../../components/Loading";
import { scopeFromParams } from "../dashboard/drilldown";
import { ScopeNote } from "../dashboard/ScopeNote";
import { STATUS_TEXT, STATUS_TONE, useChangeRequests, useReviewRequests, type ChangeRequest, type ReviewRequest } from "./api";

const PAGE = 25;
type View = "progress" | "draft" | "merged" | "closed" | "all";
const VIEWS: { id: View; label: string }[] = [
  { id: "progress", label: "In progress" },
  { id: "draft", label: "Drafts" },
  { id: "merged", label: "Merged" },
  { id: "closed", label: "Closed" },
  { id: "all", label: "All" },
];

/** The requests in progress by who has to act next; the first group that matches takes it. */
const STEPS: {
  title: string;
  hint: string;
  action: string;
  mine: boolean; // the person looking is the one it waits for
  takes: (change: ChangeRequest, asked: boolean, proposed: boolean) => boolean;
}[] = [
  {
    title: "Waiting for your review",
    hint: "Compare the two wordings and say whether the new one can go in.",
    action: "Review",
    mine: true,
    takes: (change, asked) => change.status === "open" && asked,
  },
  {
    title: "Waiting for you to update",
    hint: "You proposed these. A reviewer asked for something else, or the requirement changed in the meantime.",
    action: "Update",
    mine: true,
    takes: (change, _, proposed) => change.status === "needs_update" && proposed,
  },
  {
    title: "Approved, not merged yet",
    hint: "The reviewers agree. Merging puts the new wording into the requirement.",
    action: "Open",
    mine: false,
    takes: (change) => change.status === "approved",
  },
  { title: "Waiting for someone else", hint: "Nothing for you to do yet.", action: "Open", mine: false, takes: () => true },
];

/** The project's change requests (US-33): the ones in progress by who has to act next, each with
 *  the wording now and the proposed one. A new one starts here, from **Propose change** on a
 *  requirement (the map's drawer) or on an issue. */
export function ChangeRequestList() {
  const { workspaceId = "", projectId = "" } = useParams();
  useProjectRealtime(projectId);
  const { user } = useAuth();
  // A dashboard risk card opens the ones in progress at that risk, about the card's requirements
  // (FR-28, review B16) — until another view is chosen here.
  const [params] = useSearchParams();
  const scope = scopeFromParams(params);
  const [risk, setRisk] = useState(params.get("open") === "true" ? (params.get("risk") ?? undefined) : undefined);
  const [view, setView] = useState<View>("progress");
  const [offset, setOffset] = useState(0);
  const list = useChangeRequests(
    projectId,
    {
      status: view === "progress" || view === "all" ? undefined : view,
      open: view === "progress" || undefined,
      risk,
      limit: PAGE,
      offset,
    },
    scope,
  );
  const { can } = usePermissions({ projectId });
  const base = `/w/${workspaceId}/p/${projectId}`;
  const items = list.data?.items ?? [];
  const total = list.data?.total ?? 0;
  // Read from the requests themselves: a notification is gone once it is read, the review is not done.
  const waiting = view === "progress" ? items.filter((change) => change.status === "open") : [];
  const { loading, requests } = useReviewRequests(waiting);
  const pending = (change: ChangeRequest) => (requests.get(change.id) ?? []).filter((request) => !request.approved);
  const asked = (change: ChangeRequest) => pending(change).find((request) => request.reviewer?.id === user?.id);

  const stepOf = (change: ChangeRequest) =>
    STEPS.find((step) => step.takes(change, asked(change) !== undefined, change.proposer?.id === user?.id));
  const steps = STEPS.map((step) => ({ ...step, items: items.filter((change) => stepOf(change) === step) })).filter(
    (step) => step.items.length > 0,
  );

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>Change requests</h1>
          <p className="page-sub">
            Proposed new wording for requirements. Reviewers compare it with the wording now, and it goes in once they
            agree.
          </p>
        </div>
        {can("rcr.open") && (
          <Link className="btn btn-primary" to={`${base}/changes/new`}>
            <Icon name="plus" />
            New change request
          </Link>
        )}
      </header>
      <ScopeNote scope={scope} clearTo={`${base}/changes`} />
      {risk && (
        <p className="muted small">
          Open requests whose latest checks rate them {risk === "unknown" ? "not yet checked" : `${risk} risk`}.
        </p>
      )}
      <div className="filters">
        <div className="pill-group" role="group" aria-label="Which change requests">
          {VIEWS.map((item) => (
            <button
              key={item.id}
              type="button"
              className="pill"
              aria-pressed={view === item.id}
              onClick={() => {
                setView(item.id);
                setRisk(undefined);
                setOffset(0);
              }}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>
      {(list.isLoading || loading) && <Loading />}
      {list.isError && <LoadError query={list}>The change requests could not be loaded.</LoadError>}
      {list.isSuccess && items.length === 0 && (
        <EmptyState icon="changes" title="No change requests here">
          {view === "progress"
            ? "Nothing is waiting for a review or a merge. Propose new wording to start one."
            : "Proposed changes to agreed requirements appear here."}
        </EmptyState>
      )}
      {view === "progress" ? (
        !loading &&
        steps.map(({ title, hint, action, mine, items: group }) => (
          <section key={title} className="queue-task" aria-label={title}>
            <h2>
              {title} <span className="count">{group.length}</span>
            </h2>
            <p className="muted small">{hint}</p>
            <ul className="row-list">
              {group.map((change) => (
                <ChangeRow key={change.id} change={change} base={base}>
                  {asked(change)?.required === false && <span className="muted small">Your review is optional</span>}
                  {!mine && change.status !== "approved" && (
                    <span className="muted small">
                      {change.status === "needs_update"
                        ? `Waiting for ${change.proposer?.full_name ?? "its author"} to update it`
                        : `Waiting for ${names(pending(change)) || "the reviewers"}`}
                    </span>
                  )}
                  <Link
                    className={`btn btn-sm${mine ? " btn-primary" : ""}`}
                    to={`${base}/changes/${change.id}`}
                    aria-label={`${action} ${change.key}`}
                  >
                    {action}
                  </Link>
                </ChangeRow>
              ))}
            </ul>
          </section>
        ))
      ) : (
        <ul className="row-list">
          {items.map((change) => (
            <ChangeRow key={change.id} change={change} base={base}>
              <Badge tone={STATUS_TONE[change.status]}>{STATUS_TEXT[change.status]}</Badge>
            </ChangeRow>
          ))}
        </ul>
      )}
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

/** "Riya and Meera", or "Riya, Meera and 2 more": the reviewers it cannot do without. */
function names(requests: ReviewRequest[]): string {
  const people = requests.flatMap((request) => (request.required && request.reviewer ? [request.reviewer.full_name] : []));
  const said = people.length > 3 ? [...people.slice(0, 2), `${people.length - 2} more`] : people;
  return said.join(", ").replace(/, ([^,]*)$/, " and $1");
}

/** One request: which requirement, its wording now and as proposed, and why. */
function ChangeRow({ change, base, children }: { change: ChangeRequest; base: string; children: ReactNode }) {
  const label = change.requirement.label;
  const before = withoutLabel(change.base_body, label);
  const after = change.proposed_body === null ? null : withoutLabel(change.proposed_body, label);
  return (
    <li className="row-item change-row">
      <div className="change-main">
        <p className="row-title">
          <Link to={`${base}/changes/${change.id}`}>
            <span className="row-key">{change.key}</span> {change.kind === "deprecate" ? "Deprecate" : "Change"}{" "}
            {label ?? "a requirement"}
          </Link>
        </p>
        <dl className="change-wording">
          <dt>Now</dt>
          <dd title={before}>{after === null ? before : <DiffSide before={before} after={after} side="before" />}</dd>
          <dt>New</dt>
          <dd title={after ?? undefined}>
            {after === null ? "Taken out of use, with no new wording" : <DiffSide before={before} after={after} side="after" />}
          </dd>
          <dt>Why</dt>
          <dd title={change.reason}>{change.reason}</dd>
        </dl>
        <p className="row-meta">
          By {change.proposer?.full_name ?? "a former member"} · {ago(change.created_at)}
          {change.resolves.length > 0 && " · settles "}
          {change.resolves.map((issue, index) => (
            <Fragment key={issue.id}>
              {index > 0 && ", "}
              <Link to={`${base}/issues/${issue.id}`} title={issue.title}>{issue.key}</Link>
            </Fragment>
          ))}
        </p>
      </div>
      <div className="row-tags">{children}</div>
    </li>
  );
}
