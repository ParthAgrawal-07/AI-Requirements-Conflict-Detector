import { useMemo, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { useProjectRealtime } from "../../app/socket";
import { usePermissions } from "../../app/usePermissions";
import { Button } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { Icon } from "../../components/Icon";
import { LoadError } from "../../components/LoadError";
import { Loading } from "../../components/Loading";
import { ChangesPanel } from "../analytics/ChangesPanel";
import { useMembers } from "../channels/api";
import { RequirementPicker } from "../requirements/RequirementPicker";
import { useGraph, useSavePositions, useStatements, type EdgeKind, type GraphEdge, type GraphNode } from "./api";
import { ChangesFeed } from "./ChangesFeed";
import { neighbourhood } from "./explore";
import { FullScreenButton } from "./FullScreenButton";
import { GraphCanvas } from "./GraphCanvas";
import {
  draftOverlay,
  loadDraftPreview,
  overlayOf,
  useGraphPreview,
  useHistoricMap,
  useRevisions,
  type DraftPreview,
} from "./history";
import { arrange, arrangeBy } from "./layout";
import { Legend } from "./Legend";
import { MapKey } from "./MapKey";
import { NodeDrawer } from "./NodeDrawer";
import { PreviewLayer, type Layers } from "./PreviewLayer";
import { TableView } from "./TableView";
import { TimeSlider } from "./TimeSlider";
import { useGraphDeltas } from "./useGraphDeltas";
import { useMapLayout } from "./useMapLayout";

const BASELINE_STATES = new Set(["Approved", "Implemented"]);
const PROPOSED_STATES = new Set(["Proposed", "Under_Review"]);
const CLUSTER_ABOVE = 300; // nodes: above this the map opens clustered by group (US-50)
type GroupBy = "" | "group" | "type" | "owner";
const NO_NODES: GraphNode[] = [];
const NO_EDGES: GraphEdge[] = [];
const OPEN: ReadonlySet<GraphEdge["status"]> = new Set(["flagged", "confirmed", "reclassified"]);

function summary(nodes: readonly GraphNode[], edges: readonly GraphEdge[]): string {
  const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
  const conflicts = edges.filter((edge) => edge.kind === "conflict" && OPEN.has(edge.status)).length;
  const total = count(nodes.length, "requirement", "requirements");
  if (nodes.length === 0) return total;
  return conflicts === 0
    ? `${total}, no open conflicts between them`
    : `${total}, ${count(conflicts, "open conflict", "open conflicts")} to settle`;
}

/** The live requirements map (US-14, interface design §9): requirements and their relationships,
 *  kept current by graph.delta, with filters, search, focus mode, the written feed and a table view.
 *  Sprint 6 (Pranshu): layers Baseline / Proposed / Preview (US-50), the time slider (a point in the
 *  past shows that map read-only), grouping and clusters, and the Changes panel (US-55). */
export function MapPage() {
  const { workspaceId, projectId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  useProjectRealtime(projectId);
  const graph = useGraph(projectId);
  const { feed, pulsing } = useGraphDeltas(projectId);
  const { can } = usePermissions({ projectId });
  const save = useSavePositions(projectId);
  const { data: said } = useStatements(projectId);
  const members = useMembers(workspaceId);
  const names = useMemo(
    () => new Map((members.data ?? []).map((m) => [m.user.id, m.user.full_name])),
    [members.data],
  );

  const [hiddenKinds, setHiddenKinds] = useState<Set<EdgeKind>>(new Set());
  const [showRetired, setShowRetired] = useState(false);
  const [showUnrelated, setShowUnrelated] = useState(true);
  const [changesOpen, setChangesOpen] = useState(false);
  const [layers, setLayers] = useState<Layers>({
    baseline: true,
    proposed: true, // on by default (SX-17)
    preview: params.get("preview") === "draft",
  });
  const [changeRequestId, setChangeRequestId] = useState<string | null>(params.get("preview_cr"));
  const [draft, setDraft] = useState<DraftPreview | null>(() =>
    params.get("preview") === "draft" ? loadDraftPreview(projectId) : null,
  );
  const [snapshotId, setSnapshotId] = useState<string | null>(null);
  const [group, setGroup] = useState("");
  const [owner, setOwner] = useState("");
  const [groupBy, setGroupBy] = useState<GroupBy | null>(null); // null = the default for the size
  const [search, setSearch] = useState("");
  const [depth, setDepth] = useState<1 | 2>(1);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [table, setTable] = useState(false);
  const [highlight, setHighlight] = useState<ReadonlySet<string>>(new Set());
  const [hovered, setHovered] = useState<string | null>(null);
  const focusId = params.get("focus");
  const aroundId = params.get("around"); // the map shows only this requirement's relationships
  const screen = useRef<HTMLDivElement>(null);

  const revisions = useRevisions(projectId);
  const historic = useHistoricMap(projectId, snapshotId);
  const readOnly = snapshotId !== null;
  const preview = useGraphPreview(layers.preview && !readOnly ? changeRequestId : null);

  const select = (id: string | null) =>
    setParams((current) => {
      const next = new URLSearchParams(current);
      if (id) next.set("focus", id);
      else next.delete("focus");
      return next;
    });

  const explore = (id: string | null) =>
    setParams((current) => {
      const next = new URLSearchParams(current);
      next.delete("focus"); // the drawer would cover the map it asks for
      if (id) next.set("around", id);
      else next.delete("around");
      return next;
    });

  const data = readOnly ? historic.data : graph.data;
  const mayMove = !readOnly && can("req.comment");
  const layout = useMapLayout(data?.nodes ?? NO_NODES, data?.edges ?? NO_EDGES, mayMove ? save.mutate : null);

  // What the filters leave: the key counts these, and hides some of their lines.
  const { shown, between } = useMemo(() => {
    if (!data) return { shown: NO_NODES, between: NO_EDGES };
    const term = search.trim().toLowerCase();
    const kept = data.nodes.filter(
      (node) =>
        (layers.baseline || !BASELINE_STATES.has(node.state)) &&
        (layers.proposed || !PROPOSED_STATES.has(node.state)) &&
        (showRetired || BASELINE_STATES.has(node.state) || PROPOSED_STATES.has(node.state)) &&
        (!group || node.group === group) &&
        (!owner || node.owner_id === owner) &&
        (!term || `${node.label ?? ""} ${said?.get(node.id) ?? ""}`.toLowerCase().includes(term)),
    );
    if (aroundId) {
      const near = neighbourhood(kept, data.edges, aroundId, depth);
      return { shown: near.nodes, between: near.edges };
    }
    const ids = new Set(kept.map((node) => node.id));
    return { shown: kept, between: data.edges.filter((edge) => ids.has(edge.source) && ids.has(edge.target)) };
  }, [data, showRetired, layers, group, owner, search, said, aroundId, depth]);
  const related = useMemo(
    () => new Set(between.filter((edge) => edge.source !== edge.target).flatMap((edge) => [edge.source, edge.target])),
    [between],
  );
  const visible = useMemo(() => {
    const edges = between.filter((edge) => !hiddenKinds.has(edge.kind));
    if (aroundId) return neighbourhood(shown, edges, aroundId, depth);
    // One that was opened by a link is shown whatever the key says.
    const nodes = showUnrelated ? shown : shown.filter((node) => related.has(node.id) || node.id === focusId);
    return { nodes, edges };
  }, [shown, between, related, hiddenKinds, showUnrelated, aroundId, depth, focusId]);
  const groups = useMemo(
    () => [...new Set((data?.nodes ?? []).map((n) => n.group).filter((g): g is string => Boolean(g)))].sort(),
    [data],
  );
  const pulse = useMemo(() => new Set([...pulsing, ...highlight]), [pulsing, highlight]);
  const overlay = useMemo(() => {
    if (!layers.preview || readOnly) return null;
    if (changeRequestId) return preview.data ? overlayOf(preview.data) : null;
    return draft ? draftOverlay(draft) : null;
  }, [layers.preview, readOnly, changeRequestId, preview.data, draft]);
  const effectiveGroupBy: GroupBy = groupBy ?? (shown.length > CLUSTER_ABOVE ? "group" : "");
  const groupOf = useMemo(() => {
    if (!effectiveGroupBy) return null;
    return (node: GraphNode): string | null => {
      if (effectiveGroupBy === "group") return node.group;
      if (effectiveGroupBy === "type") return node.req_type ? node.req_type.replace("_", "-") : null;
      return node.owner_id ? (names.get(node.owner_id) ?? "Another member") : "Unassigned";
    };
  }, [effectiveGroupBy, names]);

  // The shared layout, or one of its own for a view that is not the whole map: around one
  // requirement, or in groups. Those are never saved.
  const ownLayout = Boolean(aroundId) || groupOf !== null;
  const { nodes, edges } = useMemo(() => {
    let places = layout.places;
    if (groupOf) places = arrangeBy(visible.nodes, visible.edges, groupOf);
    else if (aroundId) places = arrange(visible.nodes.map((node) => node.id), visible.edges);
    return {
      nodes: visible.nodes.map((node) => ({ ...node, ...places.get(node.id) })),
      edges: visible.edges,
    };
  }, [visible, layout.places, groupOf, aroundId]);

  const toggleKinds = (values: EdgeKind[]) => {
    const next = new Set(hiddenKinds);
    const on = values.every((value) => next.has(value));
    values.forEach((value) => (on ? next.delete(value) : next.add(value)));
    setHiddenKinds(next);
  };
  const around = aroundId ? data?.nodes.find((node) => node.id === aroundId) : undefined;
  const point = (revisions.data ?? []).find((p) => p.id === snapshotId);

  return (
    <div className="page map-page" ref={screen}>
      <header className="page-header">
        <div>
          <h1>Map</h1>
          <p className="page-sub">
            {data
              ? readOnly
                ? `The map as it was at ${historic.data?.label ?? "that point"}. It cannot be changed, and the cards show today's wording.`
                : summary(data.nodes, data.edges)
              : "Requirements and how they are related"}
          </p>
        </div>
        <div className="page-actions">
          <Button aria-expanded={changesOpen} onClick={() => setChangesOpen(!changesOpen)}>
            <Icon name="clock" />
            Latest changes
          </Button>
          <Button aria-pressed={table} onClick={() => setTable(!table)}>
            <Icon name="list" />
            Table view
          </Button>
          <FullScreenButton target={screen} />
        </div>
      </header>

      <div className="map-explore">
        <RequirementPicker
          projectId={projectId}
          label="See one requirement and what it is related to"
          value={aroundId ?? ""}
          onChange={(id) => explore(id || null)}
          lazy
        />
        {aroundId && data && (
          <p role="status">
            {nodes.length === 0
              ? `${around ? (around.label ?? "This requirement") : "This requirement"} is not on the map with these filters.`
              : `Showing ${around?.label ?? "one requirement"} and ${nodes.length - 1} related to it${depth === 1 ? "" : ", up to two steps away"}.`}{" "}
            <Button size="sm" variant="ghost" onClick={() => explore(null)}>
              Show the whole map
            </Button>
          </p>
        )}
      </div>

      <details
        className="map-options"
        open={filtersOpen}
        onToggle={(event) => setFiltersOpen(event.currentTarget.open)}
      >
        <summary>
          <Icon name="filter" size={15} />
          More filters
        </summary>
        <div className="map-toolbar" role="toolbar" aria-label="Map filters">
          <PreviewLayer
            projectId={projectId}
            layers={layers}
            onLayers={setLayers}
            changeRequestId={changeRequestId}
            onChangeRequest={setChangeRequestId}
            draft={draft}
            onClearDraft={() => setDraft(null)}
            readOnly={readOnly}
          />
          <button type="button" className="pill" aria-pressed={showRetired} onClick={() => setShowRetired(!showRetired)}>
            Rejected / deprecated
          </button>
          <label>
            <span className="sr-only">Group</span>
            <select className="select" value={group} onChange={(e) => setGroup(e.target.value)}>
              <option value="">Every group</option>
              {groups.map((g) => (
                <option key={g} value={g}>
                  {g}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span className="sr-only">Owner</span>
            <select className="select" value={owner} onChange={(e) => setOwner(e.target.value)}>
              <option value="">Every owner</option>
              {[...names].map(([id, name]) => (
                <option key={id} value={id}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <label className="small">
            Put in boxes by{" "}
            <select className="select" value={effectiveGroupBy} onChange={(e) => setGroupBy(e.target.value as GroupBy)}>
              <option value="">nothing</option>
              <option value="group">stakeholder group</option>
              <option value="type">type</option>
              <option value="owner">owner</option>
            </select>
          </label>
          <label>
            <span className="sr-only">Filter by ID or words</span>
            <input
              className="input"
              type="search"
              placeholder="ID or words…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </label>
          <label className="small">
            Around a requirement, show{" "}
            <select className="select" value={depth} onChange={(e) => setDepth(Number(e.target.value) as 1 | 2)}>
              <option value={1}>what it is related to</option>
              <option value={2}>two steps from it</option>
            </select>
          </label>
        </div>
      </details>

      {(readOnly ? historic.isLoading : graph.isLoading) && <Loading label="Loading the map…" lines={8} />}
      {graph.isError && <LoadError query={graph}>The map could not be loaded.</LoadError>}
      <div className={changesOpen ? "map-body map-body-changes" : "map-body"}>
        <div className="map-main">
          {data && data.nodes.length > 0 && !table && (
            <div className="map-bar">
              <MapKey
                edges={between}
                hidden={hiddenKinds}
                onToggle={toggleKinds}
                unrelated={aroundId ? 0 : shown.length - related.size}
                showUnrelated={showUnrelated}
                onUnrelated={() => setShowUnrelated(!showUnrelated)}
              />
              <Legend />
            </div>
          )}
          {data &&
            (table ? (
              <TableView nodes={nodes} edges={edges} names={names} onSelect={select} />
            ) : (
              <GraphCanvas
                nodes={nodes}
                edges={edges}
                texts={said}
                pulsing={pulse}
                focusId={focusId}
                focusDepth={depth}
                onSelect={select}
                onMoved={mayMove && !ownLayout ? save.mutate : null}
                onTidy={ownLayout ? null : layout.tidy}
                onUndoTidy={ownLayout ? null : layout.undo}
                preview={overlay}
                onHover={setHovered}
                groupOf={groupOf}
                subject={`${aroundId ?? ""} ${depth} ${effectiveGroupBy} ${snapshotId ?? ""} ${layout.tidied}`}
              />
            ))}
          {data && data.nodes.length === 0 && (
            <EmptyState icon="map" title="No requirements yet">
              Upload an SRS or propose a requirement: it appears here as soon as it is analysed.
            </EmptyState>
          )}
          <TimeSlider
            points={revisions.data ?? []}
            value={snapshotId}
            onChange={(id) => setSnapshotId(id)}
          />
          {!readOnly && <ChangesFeed items={feed} onSelect={(ids) => setHighlight(new Set(ids))} />}
        </div>
        <div className="map-side" hidden={!changesOpen}>
          <ChangesPanel
            projectId={projectId}
            names={names}
            untilRevision={readOnly && point ? point.graph_revision : null}
            hoveredNode={changesOpen ? hovered : null}
            onSelect={(ids) => setHighlight(new Set(ids))}
          />
        </div>
      </div>
      <NodeDrawer projectId={projectId} requirementId={focusId} names={names} onClose={() => select(null)} onExplore={explore} />
    </div>
  );
}
