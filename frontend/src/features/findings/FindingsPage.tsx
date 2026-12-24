import { useEffect } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useAuth } from "../../app/auth";
import { useProjectRealtime } from "../../app/socket";
import { Button } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { FilterFold } from "../../components/FilterFold";
import { Loading } from "../../components/Loading";
import {
  SEVERITY_WORD,
  STATUS_LABEL,
  useFindings,
  type FindingCategory,
  type Severity,
  type FindingStatus,
} from "./api";
import { FindingCard } from "./FindingCard";
import { FindingDrawer } from "./FindingDrawer";
import { hasScope, scopeFromParams } from "../dashboard/drilldown";
import { ScopeNote } from "../dashboard/ScopeNote";

const CATEGORIES: FindingCategory[] = ["Conflicting", "Duplicate", "Dependent", "Ambiguous", "Incomplete"];
const STATUSES = Object.keys(STATUS_LABEL) as FindingStatus[];
const SEVERITIES = Object.keys(SEVERITY_WORD) as Severity[];
const SOURCES = { ai: "AI", rule: "Rule", person: "Person" };
const PAGE = 20;

/** The project's findings (US-05, US-07, US-10): most confident first, filter by category, review
 *  state or low confidence, open one side by side and review it there. */
export function FindingsPage() {
  const { workspaceId = "", projectId = "" } = useParams();
  const { user } = useAuth();
  useProjectRealtime(projectId);
  // A dashboard tile or a notification opens this page already filtered (FR-28, US-38).
  const [params, setParams] = useSearchParams();
  const category = CATEGORIES.find((item) => item === params.get("category"));
  const status = STATUSES.find((item) => item === params.get("status"));
  const severity = SEVERITIES.find((item) => item === params.get("severity"));
  const source = params.get("source") || undefined;
  const scope = scopeFromParams(params);
  const includeDismissed = params.get("include_dismissed") === "true";
  const lowOnly = params.get("low_confidence") === "true";
  const bySeverity = params.get("sort") === "severity";
  const active = [category, status, severity, source, lowOnly, includeDismissed].filter(Boolean).length;
  const filtered = active > 0 || hasScope(scope);
  const pageNumber = Number(params.get("page"));
  const offset = Number.isSafeInteger(pageNumber) && pageNumber > 1 ? (pageNumber - 1) * PAGE : 0;

  function update(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (key !== "finding") next.delete("page");
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  }

  const findings = useFindings(projectId, {
    category,
    status,
    low_confidence: lowOnly ? true : undefined,
    severity,
    source,
    include_dismissed: includeDismissed || undefined,
    sort: bySeverity ? "severity" : "evidence",
    limit: PAGE,
    offset,
  }, scope);
  const page = findings.data;
  // Reviewing the final item on a filtered page can remove that entire page.
  const outOfRange = !findings.isPlaceholderData && page && offset > 0 && offset >= page.total;
  useEffect(() => {
    if (!outOfRange) return;
    const next = new URLSearchParams(params);
    next.delete("page");
    setParams(next, { replace: true });
  }, [outOfRange, params, setParams]);

  return (
    <div className="page">
      <div className="page-header">
        <div>
          <h1>Findings</h1>
          <p className="page-sub">
            Found by AI analysis and rule checks — both can miss issues, and people decide.
          </p>
        </div>
        <Link className="btn btn-primary" to={`/w/${workspaceId}/p/${projectId}/review`}>Review one by one</Link>
      </div>
      <ScopeNote
        scope={scope}
        ownerIsMe={scope.owner === user?.id}
        clearTo={`/w/${workspaceId}/p/${projectId}/findings`}
      />
      <FilterFold active={active}>
        <div className="filters" role="group" aria-label="Filter findings">
          <label>
            Category{" "}
            <select
              value={category ?? ""}
              className="select"
              onChange={(event) => update("category", event.target.value)}
            >
              <option value="">All</option>
              {CATEGORIES.map((item) => (
                <option key={item}>{item}</option>
              ))}
            </select>
          </label>
          <label>
            Review{" "}
            <select
              value={status ?? ""}
              className="select"
              onChange={(event) => update("status", event.target.value)}
            >
              <option value="">All</option>
              {STATUSES.map((item) => (
                <option key={item} value={item}>
                  {STATUS_LABEL[item]}
                </option>
              ))}
            </select>
          </label>
          <label>
            Severity
            <select className="select" value={severity ?? ""} onChange={(e) => update("severity", e.target.value)}>
              <option value="">All</option>
              {SEVERITIES.map((key) => <option key={key} value={key}>{SEVERITY_WORD[key]}</option>)}
            </select>
          </label>
          <label>
            Found by
            <select className="select" value={source ?? ""} onChange={(e) => update("source", e.target.value)}>
              <option value="">All</option>
              {Object.entries(SOURCES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              {source && !Object.keys(SOURCES).includes(source) && <option value={source}>{source}</option>}
            </select>
          </label>
          <label>
            Show first
            <select className="select" value={bySeverity ? "severity" : ""} onChange={(e) => update("sort", e.target.value)}>
              <option value="">Best supported</option>
              <option value="severity">Most severe</option>
            </select>
          </label>
          <div className="filter-checks">
            <label className="checkbox">
              <input type="checkbox" checked={lowOnly}
                onChange={(e) => update("low_confidence", e.target.checked ? "true" : "")} />
              Only low confidence
            </label>
            {!status && (
              <label className="checkbox">
                <input type="checkbox" checked={includeDismissed}
                  onChange={(e) => update("include_dismissed", e.target.checked ? "true" : "")} />
                Include dismissed
              </label>
            )}
          </div>
          {filtered && <Button size="sm" variant="ghost" onClick={() => setParams({}, { replace: true })}>Clear filters</Button>}
        </div>
      </FilterFold>
      {findings.isLoading && <Loading label="Loading findings…" lines={6} />}
      {findings.isError && (
        <div role="alert" className="page-state">
          The findings could not be loaded.{" "}
          <Button size="sm" onClick={() => void findings.refetch()}>Try again</Button>
        </div>
      )}
      {page && !outOfRange && !findings.isPlaceholderData && page.items.length === 0 && (
        <div aria-live="polite">
          <EmptyState icon="findings" title={filtered ? "No findings match these filters" : "No findings yet"}>
            {filtered ? "Change or clear the filters to see more results." : "They appear here when an analysis finishes."}
          </EmptyState>
        </div>
      )}
      <div className="finding-list" aria-busy={findings.isFetching}>
        {page?.items.map((finding) => (
          <FindingCard key={finding.id} finding={finding} onOpen={(f) => update("finding", f.id)} />
        ))}
      </div>
      {page && !outOfRange && page.total > PAGE && (
        <nav className="pager" aria-label="Pages">
          <Button size="sm" disabled={offset === 0} onClick={() => update("page", offset === PAGE ? "" : String(offset / PAGE))}>
            Previous
          </Button>
          <span className="muted">
            {offset + 1}–{Math.min(offset + PAGE, page.total)} of {page.total}
          </span>
          <Button size="sm" disabled={offset + PAGE >= page.total} onClick={() => update("page", String(offset / PAGE + 2))}>
            Next
          </Button>
        </nav>
      )}
      <FindingDrawer projectId={projectId} key={params.get("finding")} findingId={params.get("finding")} onClose={() => update("finding", "")} />
    </div>
  );
}
