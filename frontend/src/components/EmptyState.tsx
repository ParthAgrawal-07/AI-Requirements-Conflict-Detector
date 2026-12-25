import type { ReactNode } from "react";
import { Icon, type IconName } from "./Icon";

export interface EmptyStateProps {
  icon?: IconName;
  title: string;
  /** What will be here, or how to get something here. */
  children?: ReactNode;
  action?: ReactNode;
}

/** A list with nothing in it: says so, says what belongs there, and offers the way to it. */
export function EmptyState({ icon = "inbox", title, children, action }: EmptyStateProps) {
  return (
    <div className="placeholder">
      <span className="placeholder-icon">
        <Icon name={icon} size={20} />
      </span>
      <p className="placeholder-title">{title}</p>
      {children && <p className="muted">{children}</p>}
      {action && <div className="placeholder-action">{action}</div>}
    </div>
  );
}
