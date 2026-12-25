export interface LoadingProps {
  /** What is on its way, for screen readers. */
  label?: string;
  /** Grey lines to hold the space of what is coming. */
  lines?: number;
}

/** The shape of a list while it loads, so the page does not jump when it arrives. */
export function Loading({ label = "Loading…", lines = 4 }: LoadingProps) {
  return (
    <div className="loading">
      <p className="muted sr-only">{label}</p>
      <div className="skeleton" aria-hidden="true">
        {Array.from({ length: lines }, (_, index) => (
          <span key={index} />
        ))}
      </div>
    </div>
  );
}
