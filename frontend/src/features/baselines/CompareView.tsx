import type { ReactNode } from "react";
import { BeforeAfter, withoutLabel } from "../../components/BeforeAfter";
import { Icon, type IconName } from "../../components/Icon";
import { LoadError } from "../../components/LoadError";
import { useComparison } from "./api";

export interface CompareViewProps {
  base: string | null;
  target: string | null;
}

/** One kind of difference: its count, then its requirements. A long one folds away. */
function Group({ icon, kind, count, title, children }: {
  icon: IconName; kind: string; count: number; title: string; children: ReactNode;
}) {
  if (count === 0) return null;
  return (
    <details className={`compare-group compare-${kind}`} open>
      <summary>
        <span className="compare-icon">
          <Icon name={icon} size={14} />
        </span>
        <h3>{title}</h3>
        <span className="count">{count}</span>
      </summary>
      <ul className="compare-list">{children}</ul>
    </details>
  );
}

/** What changed from one snapshot to another (US-40): changed with both texts, added, removed. */
export function CompareView({ base, target }: CompareViewProps) {
  const comparison = useComparison(base, target);
  if (!base || !target) return <p className="muted">Choose two baselines to compare.</p>;
  if (base === target) return <p className="muted">Choose two different baselines.</p>;
  if (comparison.isLoading) return <p className="muted">Comparing…</p>;
  if (comparison.isError || !comparison.data) return <LoadError query={comparison}>The comparison could not be loaded.</LoadError>;
  const { added, changed, removed, unchanged } = comparison.data;
  const from = comparison.data.base.label;
  const to = comparison.data.target.label;
  return (
    <section aria-label={`${from} compared with ${to}`} className="compare-result">
      <p className="compare-counts">
        <strong>{added.length}</strong> added · <strong>{changed.length}</strong> changed ·{" "}
        <strong>{removed.length}</strong> removed · {unchanged} unchanged
      </p>
      {added.length + changed.length + removed.length === 0 && (
        <p className="muted">
          {from} and {to} hold the same requirements.
        </p>
      )}

      <Group icon="edit" kind="changed" count={changed.length} title="Changed">
        {changed.map((entry) => (
          <li key={entry.requirement_id}>
            <span className="row-key">{entry.label ?? "Unnumbered"}</span>
            <BeforeAfter
              before={withoutLabel(entry.before, entry.label)}
              after={withoutLabel(entry.after, entry.label)}
              beforeTitle={`In ${from} · v${entry.from_version}`}
              afterTitle={`In ${to} · v${entry.to_version}`}
              label={`Changes to ${entry.label ?? "the requirement"}`}
            />
          </li>
        ))}
      </Group>
      <Group icon="plus" kind="added" count={added.length} title="Added">
        {added.map((entry) => (
          <li key={entry.requirement_id}>
            <span className="row-key">{entry.label ?? "Unnumbered"}</span>
            <p>{withoutLabel(entry.body ?? "", entry.label)}</p>
          </li>
        ))}
      </Group>
      <Group icon="minus" kind="removed" count={removed.length} title="Removed">
        {removed.map((entry) => (
          <li key={entry.requirement_id}>
            <span className="row-key">{entry.label ?? "Unnumbered"}</span>
            <p>
              {withoutLabel(entry.body ?? "", entry.label)}
              {entry.state && <span className="muted small"> Now {entry.state.replace("_", " ").toLowerCase()}.</span>}
            </p>
          </li>
        ))}
      </Group>
    </section>
  );
}
