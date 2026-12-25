import { useState, type ReactNode } from "react";
import { Icon } from "./Icon";

export interface FilterFoldProps {
  /** How many filters are set: said on the fold, so a closed one never hides why a list is short. */
  active: number;
  children: ReactNode;
}

/** The filters above a list. On a phone they start folded, so the list itself is the first thing. */
export function FilterFold({ active, children }: FilterFoldProps) {
  const [open, setOpen] = useState(() => window.innerWidth > 760);
  return (
    <details className="filter-fold" open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>
        <Icon name="filter" size={15} />
        Filters
        {active > 0 && <span className="count">{active} on</span>}
      </summary>
      {children}
    </details>
  );
}
