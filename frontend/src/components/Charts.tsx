import type { ReactNode } from "react";

// Small dependency-free charts. Every value is printed beside its mark, so a chart is never the
// only way to read a number, and colour never stands alone. Bars compare sizes, so they share one
// hue; only the parts of a whole are told apart by colour, and those carry the app's own meanings.
export interface Datum {
  key: string;
  label: string;
  value: number;
  to?: string | null;
  /** The part's colour in a share bar: a design token such as "var(--approved)". */
  tone?: string;
  link?: (children: ReactNode, to: string) => ReactNode;
}

/** Horizontal bars, longest = 100%. */
export function BarChart({ data, render }: { data: Datum[]; render?: (datum: Datum, count: ReactNode) => ReactNode }) {
  const max = Math.max(1, ...data.map((d) => d.value));
  return (
    <ul className="bars" role="list">
      {data.map((d) => {
        const count = render ? render(d, d.value) : d.value;
        return (
          <li key={d.key}>
            <span className="bar-label">{d.label}</span>
            <span className="bar-track" aria-hidden="true">
              {d.value > 0 && <span className="bar-fill" style={{ width: `${(d.value / max) * 100}%` }} />}
            </span>
            <span className="bar-value">{count}</span>
          </li>
        );
      })}
    </ul>
  );
}

/** One bar split by share, with its legend and numbers under it. */
export function ShareBar({ data, title, render }: { data: Datum[]; title: string; render?: (datum: Datum, count: ReactNode) => ReactNode }) {
  const total = data.reduce((sum, d) => sum + d.value, 0);
  return (
    <div className="share">
      <div className="share-bar" role="img" aria-label={`${title}: ${data.map((d) => `${d.label} ${d.value}`).join(", ")}`}>
        {data
          .filter((d) => d.value > 0)
          .map((d) => (
            <span key={d.key} title={`${d.label}: ${d.value}`} style={{ flexGrow: d.value, background: d.tone }} />
          ))}
      </div>
      <ul className="share-legend">
        {data.map((d) => (
          <li key={d.key}>
            <span className="share-dot" style={{ background: d.tone }} aria-hidden="true" />
            <span className="share-label">{d.label}</span>
            <strong>{render ? render(d, d.value) : d.value}</strong>
            <span className="muted small">{total > 0 ? `${Math.round((d.value / total) * 100)}%` : ""}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
