import type { ReactNode } from "react";
import { ApiError } from "../api/client";
import { Button } from "./Button";

export interface LoadErrorProps {
  /** The query that failed (TanStack Query): asked again by the button. */
  query: { refetch: () => unknown; isFetching: boolean; error: unknown };
  /** What could not be loaded, as a sentence. */
  children: ReactNode;
  className?: string;
}

/** Says what could not be loaded and offers to try again, so nobody has to reload the page and lose
 *  their place. Without the button when asking again cannot help: not there, or not allowed. */
export function LoadError({ query, children, className = "" }: LoadErrorProps) {
  const final = query.error instanceof ApiError && [403, 404].includes(query.error.status);
  return (
    <div role="alert" className={`load-error ${className}`.trim()}>
      <span>{children}</span>
      {!final && (
        <Button size="sm" loading={query.isFetching} onClick={() => void query.refetch()}>
          Try again
        </Button>
      )}
    </div>
  );
}
