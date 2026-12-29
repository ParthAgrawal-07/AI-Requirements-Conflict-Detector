import { useCallback } from "react";
import { useSearchParams } from "react-router-dom";

/** The filters or the tab of a page, in its address: a reload keeps them, and a copied link shows the
 *  other person the same thing (US-24, ADR-49). `null` takes a name out. No entry in the history: Back
 *  leaves the page, as people expect. */
export function useAddress(): [URLSearchParams, (changes: Record<string, string | null>) => void] {
  const [params, setParams] = useSearchParams();
  const change = useCallback(
    (changes: Record<string, string | null>) =>
      setParams(
        (current) => {
          const next = new URLSearchParams(current);
          for (const [name, value] of Object.entries(changes)) {
            if (value === null) next.delete(name);
            else next.set(name, value);
          }
          return next;
        },
        { replace: true },
      ),
    [setParams],
  );
  return [params, change];
}

/** The open tab as `?tab=`. One the person does not have (a link from somebody with another role)
 *  opens the first. */
export function useTab(ids: string[], first = ids[0]): [string, (id: string) => void] {
  const [params, change] = useAddress();
  const wanted = params.get("tab");
  const tab = wanted !== null && ids.includes(wanted) ? wanted : first;
  return [tab, useCallback((id: string) => change({ tab: id === first ? null : id }), [change, first])];
}
