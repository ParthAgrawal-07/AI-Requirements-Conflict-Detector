import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { apiFetch } from "../../api/client";
import type { UUID } from "../../api/types";

type EntryKey = "conflicts" | "overdue" | "my_findings" | "my_reviews" | "my_issues" | "failed_jobs";

export interface Attention {
  analysis: "complete" | "running" | "failed";
  entries: { key: EntryKey; count: number; items: { id: UUID; key: string }[] }[];
}

/** [one, many], and where the work is. ``item``: the few first ones are linked one by one. */
const ENTRIES: Record<EntryKey, { one: string; many: string; to: string; item?: string; urgent?: boolean }> = {
  conflicts: { one: "high-severity conflict to decide", many: "high-severity conflicts to decide", to: "/review?category=Conflicting&severity=high", urgent: true },
  overdue: { one: "finding past its due date", many: "findings past their due date", to: "/review?overdue=true", urgent: true },
  my_findings: { one: "finding assigned to you", many: "findings assigned to you", to: "/review?mine=true" },
  my_reviews: { one: "change request waits for your review", many: "change requests wait for your review", to: "/changes?open=true", item: "/changes" },
  my_issues: { one: "open issue assigned to you", many: "open issues assigned to you", to: "/issues", item: "/issues" },
  failed_jobs: { one: "background job failed", many: "background jobs failed", to: "/settings?tab=system-status" },
};

/** What needs the signed-in person first (US-13, ADR-48): only work they can do, each line opens
 *  it. The key starts with "findings", so a decision anywhere refreshes it. */
export function NeedsAttention({ projectId, base }: { projectId: string; base: string }) {
  const { data } = useQuery({
    queryKey: ["findings", projectId, "attention"],
    queryFn: ({ signal }) => apiFetch<Attention>(`/projects/${projectId}/attention`, { signal }),
    refetchOnMount: "always",
  });
  if (!data) return null; // Home works without it
  return (
    <section className="attention" aria-label="Needs your attention">
      <h2 className="section-title">Needs your attention</h2>
      {data.analysis !== "complete" && (
        <p className="attention-note" role="status">
          {data.analysis === "running"
            ? "An analysis is still running, so more findings may appear."
            : "The last analysis failed, so findings may be missing."}
        </p>
      )}
      {data.entries.length === 0 ? (
        <p className="muted">Nothing is waiting for you.</p>
      ) : (
        <ul>
          {data.entries.map(({ key, count, items }) => {
            const entry = ENTRIES[key];
            return (
              <li key={key} data-urgent={entry.urgent || undefined}>
                <Link to={base + entry.to}>
                  <strong>{count}</strong> {count === 1 ? entry.one : entry.many}
                </Link>
                {entry.item && items.map((item) => (
                  <Link key={item.id} className="mono small" to={`${base}${entry.item}/${item.id}`}>{item.key}</Link>
                ))}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
