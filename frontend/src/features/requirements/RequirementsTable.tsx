import { useEffect, useState } from "react";
import type { RequirementRead, RequirementState } from "../../api/types";
import { useAuth } from "../../app/auth";
import { Badge } from "../../components/Badge";
import type { BadgeTone } from "../../components/Badge";
import { useParams, useSearchParams } from "react-router-dom";
import { usePermissions } from "../../app/usePermissions";
import { Button } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { Icon } from "../../components/Icon";
import { Drawer } from "../../components/Drawer";
import { Loading } from "../../components/Loading";
import { useMembers } from "../channels/api";
import { hasScope, scopeFromParams, type DrillScope } from "../dashboard/drilldown";
import { ScopeNote } from "../dashboard/ScopeNote";
import { BatchBar, mayBatch } from "./BatchBar";
import { useRequirements, type RequirementFilters } from "./api";
import { statement } from "./statement";
import { OwnerChip } from "./OwnerChip";
import { OwnershipRequestDialog } from "./OwnershipRequestDialog";
import { VersionHistory } from "./VersionHistory";
import { ViewOptions } from "./ViewOptions";
import { COLUMNS, useRequirementViews, type ColumnId } from "./views";

type Filter = "all" | "Approved" | "Proposed" | "mine";
const FILTERS: { id: Filter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "Approved", label: "Approved" },
  { id: "Proposed", label: "Proposed" },
  { id: "mine", label: "Mine" },
];

const STATE_TONE: Record<RequirementState, BadgeTone> = {
  Proposed: "proposed",
  Under_Review: "proposed",
  Approved: "approved",
  Implemented: "approved",
  Rejected: "neutral",
  Deprecated: "neutral",
};

const ORIGINS = ["document", "post", "change_request"] as const;
const ORIGIN_LABEL: Record<RequirementRead["origin"], string> = {
  document: "Document",
  post: "Post",
  change_request: "Change request",
};

export function StateBadge({ requirement }: { requirement: RequirementRead }) {
  const label = requirement.state.replace("_", " ");
  return (
    <Badge tone={STATE_TONE[requirement.state]}>
      {label}
    </Badge>
  );
}

/** The requirements screen's table (US-04): printed ID, text, state, owner, origin, group,
 *  with search, state/origin filters and pages. Shows why it is empty when it is.
 *
 *  The filters live in the page's address, so reloading, going back and sharing a link all keep
 *  them. `state`, `owner`, `req_type`, `group` and `priority` are a dashboard card's population
 *  (B16); `show` is a state filter chosen here, which replaces that population. */
export function RequirementsTable({
  projectId,
  extractionFailed = false,
}: {
  projectId: string;
  extractionFailed?: boolean;
}) {
  // Another project starts afresh: no dialog, search text or page of the one before.
  return <RequirementList key={projectId} projectId={projectId} extractionFailed={extractionFailed} />;
}

function RequirementList({ projectId, extractionFailed }: { projectId: string; extractionFailed: boolean }) {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const views = useRequirementViews(user?.id ?? "", projectId);
  const { columns, pageSize } = views.layout;
  const [options, setOptions] = useState(false);

  const show = params.get("show");
  const drill: DrillScope = show ? {} : scopeFromParams(params);
  const filter: Filter =
    FILTERS.find((item) => item.id === (show ?? drill.state))?.id ?? "all";
  const origin = ORIGINS.find((item) => item === params.get("origin"));
  const q = (params.get("q") ?? "").slice(0, 200);
  const page = Math.max(1, Math.floor(Number(params.get("page"))) || 1);
  const offset = (page - 1) * pageSize;

  /** Any change but a page turn starts again at the first page. */
  const change = (changes: Record<string, string | undefined>, options?: { replace: boolean }) =>
    setParams((current) => {
      const next = new URLSearchParams(current);
      next.delete("page");
      for (const [key, value] of Object.entries(changes)) {
        if (value) next.set(key, value);
        else next.delete(key);
      }
      return next;
    }, options);

  const [search, setSearch] = useState(q);
  const [searched, setSearched] = useState(q);
  if (q !== searched) {
    // The address changed: a link, a saved view, or the back button.
    setSearched(q);
    if (q !== search.trim()) setSearch(q);
  }
  useEffect(() => {
    if (search.trim() === q) return;
    const timer = setTimeout(() => change({ q: search.trim() || undefined }, { replace: true }), 300); // don't query on every keystroke
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `change` is new on every render
  }, [search, q]);

  const onFilterChange = (next: Filter) =>
    change({
      show: next === "all" ? undefined : next,
      state: undefined, owner: undefined, req_type: undefined, group: undefined, priority: undefined,
    });

  const filters: RequirementFilters = {
    ...drill,
    q: q || undefined,
    state: filter === "Approved" || filter === "Proposed" ? filter : drill.state,
    owner: filter === "mine" ? user?.id : drill.owner,
    origin,
    limit: pageSize,
    offset,
  };
  const { data, isLoading, isError, error, isFetching, refetch } = useRequirements(projectId, filters);
  const filtered = Boolean(q || origin || filter !== "all" || hasScope(drill));
  function resetFilters() {
    setSearch("");
    setParams({}, { replace: true });
  }
  // What a saved view keeps: the filters without the page.
  const kept = new URLSearchParams(params);
  kept.delete("page");
  const current = views.views.find(
    (view) => view.query === kept.toString() && view.columns.join() === columns.join() && view.pageSize === pageSize,
  );
  const shown = (id: ColumnId) => columns.includes(id);
  const total = data?.total ?? 0;
  const turnTo = (next: number) =>
    setParams((now) => {
      const nextParams = new URLSearchParams(now);
      if (next > 1) nextParams.set("page", String(next));
      else nextParams.delete("page");
      return nextParams;
    });
  // An old link, or more rows per page, can point past the end: show the last page instead.
  const beyond = Boolean(data) && !isFetching && total > 0 && offset >= total;
  useEffect(() => {
    if (beyond) turnTo(Math.ceil(total / pageSize));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `turnTo` is new on every render
  }, [beyond, total, pageSize]);
  const [ownership, setOwnership] = useState<RequirementRead | null>(null);
  const [history, setHistory] = useState<RequirementRead | null>(null);
  // The dialog follows the refreshed row (an accepted request changes the owner); the clicked
  // copy only stands in while the row is off the current page.
  const selected = ownership
    ? (data?.items.find((item) => item.requirement_id === ownership.requirement_id) ?? ownership)
    : null;
  const { can, isOn } = usePermissions({ projectId });
  // Only rows on this page can be selected: nobody changes what they do not see.
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set());
  const [batched, setBatched] = useState(false); // keeps the reasons of the last batch on the screen
  const rows = data?.items ?? [];
  const chosen = rows.filter((row) => picked.has(row.requirement_id));
  const selecting = isOn("batch_edit") && mayBatch(can);
  const pick = (id: string, on: boolean) => {
    setBatched(true);
    setPicked(new Set(on ? [...picked, id] : [...picked].filter((other) => other !== id)));
  };
  const pickPage = (on: boolean) => {
    setBatched(true);
    setPicked(new Set(on ? rows.map((row) => row.requirement_id) : []));
  };
  const { workspaceId } = useParams();
  const members = useMembers(workspaceId);
  const names = new Map((members.data ?? []).map((m) => [m.user.id, m.user.full_name]));

  return (
    <section aria-label="Requirements" className="requirements-board">
      <ScopeNote
        scope={drill}
        ownerIsMe={drill.owner === user?.id}
        clearTo={`/w/${workspaceId ?? ""}/p/${projectId}/requirements`}
      />
      <div className="toolbar">
        <div className="pill-group" role="group" aria-label="Filter by state">
          {FILTERS.map((item) => (
            <button
              key={item.id}
              type="button"
              className="pill"
              aria-pressed={filter === item.id}
              onClick={() => onFilterChange(item.id)}
            >
              {item.label}
            </button>
          ))}
        </div>
        <div className="toolbar-end">
          {views.views.length > 0 && (
            <select
              className="select"
              aria-label="Saved view"
              value={current?.name ?? ""}
              onChange={(event) => {
                const view = views.views.find((item) => item.name === event.target.value);
                if (!view) return;
                views.setLayout(view);
                setParams(view.query);
              }}
            >
              <option value="">{current ? "No saved view" : "Saved views"}</option>
              {views.views.map((view) => (
                <option key={view.name}>{view.name}</option>
              ))}
            </select>
          )}
          <label className="visually-hidden" htmlFor="req-origin">
            Origin
          </label>
          <select
            id="req-origin"
            className="select"
            value={origin ?? ""}
            onChange={(event) =>
              change({ origin: event.target.value || undefined })
            }
          >
            <option value="">Any origin</option>
            <option value="document">Document</option>
            <option value="post">Post</option>
            <option value="change_request">Change request</option>
          </select>
          <label className="visually-hidden" htmlFor="req-search">
            Search requirements
          </label>
          <div className="search">
            <Icon name="search" />
            <input
              id="req-search"
              className="input"
              type="search"
              maxLength={200}
              placeholder="Search ID or text"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </div>
          {(filtered || search) && (
            <Button size="sm" variant="ghost" onClick={resetFilters}>Clear filters</Button>
          )}
          <Button onClick={() => setOptions(true)}>
            <Icon name="filter" />
            View options
          </Button>
        </div>
      </div>

      {selecting && batched && (
        <BatchBar
          projectId={projectId}
          selected={chosen}
          people={(members.data ?? []).map((m) => ({ id: m.user.id, name: m.user.full_name }))}
          groups={[...new Set(rows.flatMap((row) => row.stakeholder_group ?? []))].sort()}
          can={can}
          onSelectPage={chosen.length < rows.length ? () => pickPage(true) : undefined}
          onDone={(left) => setPicked(new Set(left))}
        />
      )}
      <div className="table-wrap" aria-busy={isFetching}>
        {isError ? (
          <div className="empty-state error-state" role="alert">
            <strong>Could not load requirements:</strong>{" "}
            <span>{error instanceof Error ? error.message : "error"}</span>{" "}
            <Button size="sm" onClick={() => void refetch()}>Try again</Button>
          </div>
        ) : isLoading ? (
          <Loading label="Loading requirements…" lines={8} />
        ) : total === 0 ? (
          <NoRows filtered={filtered} failed={extractionFailed && !filtered} />
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th scope="col">
                  {selecting && (
                    <input
                      type="checkbox"
                      aria-label="Select the whole page"
                      checked={chosen.length === rows.length}
                      ref={(box) => {
                        if (box) box.indeterminate = chosen.length > 0 && chosen.length < rows.length;
                      }}
                      onChange={(event) => pickPage(event.target.checked)}
                    />
                  )}
                  ID
                </th>
                <th scope="col">Statement</th>
                {COLUMNS.filter((column) => shown(column.id)).map((column) => (
                  <th key={column.id} scope="col">{column.label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data?.items.map((item) => (
                <tr key={item.requirement_id}>
                  <td className="mono">
                    {selecting && (
                      <input
                        type="checkbox"
                        aria-label={`Select ${item.source_req_id ?? item.body.slice(0, 60)}`}
                        checked={picked.has(item.requirement_id)}
                        onChange={(event) => pick(item.requirement_id, event.target.checked)}
                      />
                    )}
                    {item.source_req_id ?? <span className="muted">—</span>}
                    {item.is_protected && (
                      <span className="protected-flag" role="img" title="Protected" aria-label="Protected">
                        <Icon name="flag" size={13} />
                      </span>
                    )}
                  </td>
                  <td>
                    {statement(item)}
                    {item.needs_review && (
                      <div className="cell-note">
                        <Badge tone="info" icon="question" title={item.review_reasons.join(" ")}>
                          Check extraction
                        </Badge>
                      </div>
                    )}
                  </td>
                  {shown("state") && <td className="col-actions">
                    <StateBadge requirement={item} />
                    <button
                      type="button"
                      className="cell-button"
                      title="Version history"
                      aria-label={`History of ${item.source_req_id ?? "this requirement"}`}
                      onClick={() => setHistory(item)}
                    >
                      v{item.current_version}
                    </button>
                  </td>}
                  {shown("owner") && <td className="col-actions">
                    <button
                      type="button"
                      className="cell-button"
                      title="Ownership"
                      aria-label={`Ownership of ${item.source_req_id ?? "this requirement"}`}
                      onClick={() => setOwnership(item)}
                    >
                      <OwnerChip ownerName={item.owner_name} group={null} />
                    </button>
                  </td>}
                  {shown("origin") && <td className="origin-value"><span className="mobile-label" aria-hidden="true">Origin </span>{ORIGIN_LABEL[item.origin]}</td>}
                  {shown("group") && <td>
                    <span className="mobile-label" aria-hidden="true">Group </span>
                    {item.stakeholder_group ?? <span className="muted">—</span>}
                  </td>}
                  {shown("section") && <td>
                    <span className="mobile-label" aria-hidden="true">Section </span>
                    {item.section_heading ?? <span className="muted">—</span>}
                  </td>}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {total > 0 && (
        <div className="pager">
          <span className="muted" aria-live="polite">
            Showing {offset + 1}–{Math.min(offset + pageSize, total)} of {total}
          </span>
          <Button
            size="sm"
            disabled={offset === 0}
            onClick={() => turnTo(page - 1)}
          >
            Previous
          </Button>
          <Button
            size="sm"
            disabled={offset + pageSize >= total}
            onClick={() => turnTo(page + 1)}
          >
            Next
          </Button>
        </div>
      )}

      <ViewOptions open={options} onClose={() => setOptions(false)} views={views} query={kept.toString()} />

      <Drawer
        open={history !== null}
        onClose={() => setHistory(null)}
        title={`History of ${history?.source_req_id ?? "requirement"}`}
      >
        {history && <VersionHistory requirementId={history.requirement_id} />}
      </Drawer>

      {selected && (
        <OwnershipRequestDialog
          open
          onClose={() => setOwnership(null)}
          projectId={projectId}
          requirement={selected}
          canRequest={can("req.propose")}
          canManage={can("baseline.manage")}
          names={names}
        />
      )}
    </section>
  );
}

function NoRows({ filtered, failed }: { filtered: boolean; failed: boolean }) {
  if (failed) {
    return (
      <p className="empty-state" role="status">
        Extraction failed, so there are no requirements yet. The reason is shown on the
        document above; fix the file and upload it again.
      </p>
    );
  }
  if (filtered) {
    return <EmptyState icon="search" title="No requirements match these filters" />;
  }
  return (
    <EmptyState icon="list" title="No requirements yet">
      Upload an SRS to extract them, or wait for a running upload to finish.
    </EmptyState>
  );
}
