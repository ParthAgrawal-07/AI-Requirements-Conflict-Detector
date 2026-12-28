import { useEffect, useMemo, useState } from "react";
import { ApiError } from "../../api/client";
import { Badge } from "../../components/Badge";
import { Button } from "../../components/Button";
import { Icon, type IconName } from "../../components/Icon";
import { LoadError } from "../../components/LoadError";
import { useToast } from "../../components/Toast";
import { AiKeyNotice } from "../auth/AiKeyNotice";
import { useBaselines } from "../baselines/api";
import {
  KIND_GROUPS,
  useChanges,
  useMarkSeen,
  useSummarise,
  type ChangeEvent,
  type ChangeKind,
  type Summary,
  type SummaryStart,
} from "./changes";

export interface ChangesPanelProps {
  projectId: string;
  names: Map<string, string>;
  /** The time slider's point: only changes up to that map revision (null = now). */
  untilRevision: number | null;
  /** The node under the pointer on the map: the panel lists its changes while it is hovered. */
  hoveredNode: string | null;
  onSelect: (elementIds: string[]) => void;
}

const ICONS: Record<ChangeKind, IconName> = {
  added: "plus",
  changed: "edit",
  state: "check",
  owner: "user",
  analysed: "search",
  conflict_found: "warning",
  conflict_resolved: "check",
  reviewed: "review",
  issue: "issues",
  change_request: "changes",
  merged: "baselines",
  concern: "flag",
  link: "link",
};
/** Shown at once; the rest waits behind a button instead of in a second scroll bar. */
const STEP = 8;

function time(iso: string): string {
  return new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

function day(iso: string): string {
  const date = new Date(iso);
  const today = new Date();
  const yesterday = new Date();
  yesterday.setDate(today.getDate() - 1);
  if (date.toDateString() === today.toDateString()) return "Today";
  if (date.toDateString() === yesterday.toDateString()) return "Yesterday";
  return date.toLocaleDateString([], {
    month: "short",
    day: "numeric",
    year: date.getFullYear() === today.getFullYear() ? undefined : "numeric",
  });
}

/** The page of changes cut into days, in the order they come. */
function byDay(items: ChangeEvent[]): { day: string; items: ChangeEvent[] }[] {
  const days: { day: string; items: ChangeEvent[] }[] = [];
  for (const item of items) {
    const name = day(item.at);
    if (days[days.length - 1]?.day !== name) days.push({ day: name, items: [] });
    days[days.length - 1].items.push(item);
  }
  return days;
}

/** The Changes panel beside the map (Pranshu — US-55, FR-95, FR-96; interface design §9): every
 *  change as a sentence under its day, newest first, filtered by person, kind and time; selecting one highlights
 *  its elements on the map; "Summarise changes since…" gives exact counts, the important changes
 *  and — on request — an AI paragraph, labelled AI, never part of the numbers. */
export function ChangesPanel({ projectId, names, untilRevision, hoveredNode, onSelect }: ChangesPanelProps) {
  const [actor, setActor] = useState("");
  const [group, setGroup] = useState("");
  const [since, setSince] = useState("");
  const [before, setBefore] = useState<string | undefined>(undefined);
  const [shown, setShown] = useState(STEP);
  const kinds: ChangeKind[] = KIND_GROUPS.find((g) => g.label === group)?.kinds ?? [];
  const filters = useMemo(
    () => ({
      actor: actor || undefined,
      kinds,
      requirement: hoveredNode ?? undefined,
      since: since ? new Date(since).toISOString() : undefined,
      untilRevision,
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [actor, group, hoveredNode, since, untilRevision],
  );
  const changes = useChanges(projectId, filters, before);
  const seen = useMarkSeen(projectId);
  useEffect(() => {
    setBefore(undefined); // a new filter starts from the newest change again
    setShown(STEP);
  }, [filters]);
  useEffect(() => {
    seen.mutate();
    // Opening the map counts as a visit, once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]);

  const items = changes.data?.items ?? [];
  const active = [actor, group, since].filter(Boolean).length;
  return (
    <section className="changes-panel" aria-label="Changes panel">
      <h2 className="mini-title">Latest changes</h2>
      <details className="panel-fold">
        <summary>
          <Icon name="filter" size={14} />
          Filter
          {active > 0 && <span className="count">{active} on</span>}
        </summary>
        <div className="changes-filters" role="group" aria-label="Filter changes">
        <label>
          Person
          <select className="select" value={actor} onChange={(e) => setActor(e.target.value)}>
            <option value="">Everyone</option>
            {[...names].map(([id, name]) => (
              <option key={id} value={id}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Kind of change
          <select className="select" value={group} onChange={(e) => setGroup(e.target.value)}>
            <option value="">All kinds</option>
            {KIND_GROUPS.map((g) => (
              <option key={g.label} value={g.label}>
                {g.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Since
          <input type="date" className="input" value={since} onChange={(e) => setSince(e.target.value)} />
        </label>
        </div>
      </details>
      {hoveredNode && <p className="muted small">Showing the changes of the requirement under the pointer.</p>}
      {untilRevision !== null && <p className="muted small">Up to the point you chose on the time slider.</p>}
      {changes.isError && <LoadError query={changes}>The change log could not be loaded.</LoadError>}
      {!changes.isLoading && items.length === 0 && <p className="muted small">No changes match.</p>}
      {byDay(items.slice(0, shown)).map((entry) => (
        <section key={entry.day} aria-label={entry.day}>
          <h3 className="feed-day">{entry.day}</h3>
          <ol className="feed-days">
            {entry.items.map((item) => (
              <li key={item.id}>
                <button
                  type="button"
                  className="feed-item feed-change"
                  onClick={() => onSelect([...item.node_ids, ...item.edge_ids])}
                >
                  <span className={`feed-icon feed-${item.kind}`}>
                    <Icon name={ICONS[item.kind] ?? "dot"} size={14} />
                  </span>
                  <span>
                    {item.sentence}
                    {item.backfilled && <span className="muted small"> (from the audit log)</span>}
                  </span>
                  <time className="muted" dateTime={item.at}>
                    {time(item.at)}
                  </time>
                </button>
              </li>
            ))}
          </ol>
        </section>
      ))}
      {items.length > shown ? (
        <Button size="sm" onClick={() => setShown(shown + STEP)}>
          Show more
        </Button>
      ) : (
        changes.data?.next_before && (
          <Button
            size="sm"
            onClick={() => {
              setBefore(changes.data?.next_before ?? undefined);
              setShown(STEP);
            }}
          >
            Older changes
          </Button>
        )
      )}
      <SummaryBox projectId={projectId} />
    </section>
  );
}

function SummaryBox({ projectId }: { projectId: string }) {
  const baselines = useBaselines(projectId);
  const summarise = useSummarise(projectId);
  const notify = useToast();
  const [start, setStart] = useState("visit");
  const [date, setDate] = useState("");
  const [narrative, setNarrative] = useState(false);
  const result: Summary | undefined = summarise.data;

  const chosen = (): SummaryStart | null => {
    if (start === "visit") return { kind: "visit" };
    if (start === "date") return date ? { kind: "date", since: new Date(date).toISOString() } : null;
    return { kind: "baseline", baselineId: start };
  };
  const run = () => {
    const value = chosen();
    if (!value) return;
    summarise.mutate(
      { start: value, narrative },
      { onError: (error) => notify(error instanceof ApiError ? error.message : "Could not summarise", "error") },
    );
  };
  const copy = async () => {
    if (!result) return;
    try {
      await navigator.clipboard.writeText(result.markdown);
      notify("Summary copied as Markdown", "success");
    } catch {
      notify("Copy is not available in this browser", "error");
    }
  };

  return (
    <details className="panel-fold summary-box">
      <summary>
        <Icon name="list" size={14} />
        Summarise the changes
      </summary>
      <div className="summary-form">
        <label>
          Since
          <select className="select" value={start} onChange={(e) => setStart(e.target.value)}>
            <option value="visit">my last visit</option>
            <option value="date">a date…</option>
            {(baselines.data ?? []).map((b) => (
              <option key={b.id} value={b.id}>
                baseline {b.label}
              </option>
            ))}
          </select>
        </label>
        {start === "date" && (
          <label>
            <span className="sr-only">Date</span>
            <input type="date" className="input" value={date} onChange={(e) => setDate(e.target.value)} />
          </label>
        )}
        <label className="checkbox">
          <input type="checkbox" checked={narrative} onChange={(e) => setNarrative(e.target.checked)} /> Add a paragraph
          written by AI
        </label>
        <Button size="sm" loading={summarise.isPending} onClick={run}>
          Summarise
        </Button>
      </div>
      {result && (
        <div aria-live="polite">
          <p className="small">
            <strong>Since {result.since_label}:</strong>{" "}
            {result.count_lines.length ? result.count_lines.join(" · ") : "no counted changes"}.
          </p>
          {result.highlights.length > 0 && (
            <ul className="small">
              {result.highlights.map((h) => (
                <li key={h.id}>{h.sentence}</li>
              ))}
            </ul>
          )}
          {result.narrative && (
            <p className="ai-paragraph small">
              <Badge tone="ai">AI</Badge> {result.narrative.text}
            </p>
          )}
          {narrative && result.narrative_status === "no_model" && (
            <>
              <p className="muted small">The AI paragraph was not written: the counts and list above are complete.</p>
              <AiKeyNotice />
            </>
          )}
          {narrative && result.narrative_status === "unavailable" && (
            <p className="muted small">The AI paragraph is not available right now.</p>
          )}
          <Button size="sm" variant="ghost" onClick={copy}>
            Copy as Markdown
          </Button>
        </div>
      )}
    </details>
  );
}
