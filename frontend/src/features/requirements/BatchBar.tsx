import { useId, useState, type FormEvent } from "react";
import type { RequirementRead, RequirementState } from "../../api/types";
import { ApiError } from "../../api/client";
import { Button } from "../../components/Button";
import { useToast } from "../../components/Toast";
import { useUndo } from "../../app/useUndo";
import { useBatchUpdate, useProtectSeveral, type BatchChange, type BatchResult } from "./api";

type Action = "owner" | "group" | "Under_Review" | "Approved" | "Rejected" | "Implemented" | "protect";

const ACTIONS: { id: Action; label: string; permission: string }[] = [
  { id: "owner", label: "Change the owner", permission: "baseline.manage" },
  { id: "group", label: "Change the group", permission: "baseline.manage" },
  { id: "Under_Review", label: "Start the review", permission: "baseline.manage" },
  { id: "Approved", label: "Approve", permission: "baseline.manage" },
  { id: "Rejected", label: "Reject", permission: "baseline.manage" },
  { id: "Implemented", label: "Mark as implemented", permission: "req.implement" },
  { id: "protect", label: "Protect", permission: "req.protect" },
];

/** Whether this member may change several requirements in any way (then rows can be selected). */
export function mayBatch(can: (permission: string) => boolean): boolean {
  return ACTIONS.some((action) => can(action.permission));
}

const plural = (count: number) => `${count} requirement${count === 1 ? "" : "s"}`;

interface BatchBarProps {
  projectId: string;
  selected: RequirementRead[];
  people: { id: string; name: string }[];
  groups: string[];
  can: (permission: string) => boolean;
  onSelectPage?: () => void; // absent when the whole page is selected
  /** Keep only these selected: the ones that were not changed. */
  onDone: (left: string[]) => void;
}

/** One change for the selected requirements (US-04, ADR-54). The server checks each like a single
 *  change; what was not changed stays selected, with the reason. */
export function BatchBar({ projectId, selected, people, groups, can, onSelectPage, onDone }: BatchBarProps) {
  const actions = ACTIONS.filter((action) => can(action.permission));
  const [action, setAction] = useState<Action>(actions[0].id);
  const [owner, setOwner] = useState("");
  const [group, setGroup] = useState("");
  const [reason, setReason] = useState("");
  const [skipped, setSkipped] = useState<{ message: string; labels: string[] }[]>([]);
  const update = useBatchUpdate(projectId);
  const protect = useProtectSeveral(projectId);
  const notify = useToast();
  const undoable = useUndo();
  const listId = useId();
  const busy = update.isPending || protect.isPending;

  const label = (id: string) => {
    const row = selected.find((item) => item.requirement_id === id);
    return row?.source_req_id ?? (row ? `“${row.body.slice(0, 40)}”` : "One of them");
  };
  /** Owner and group can be put back: one request for each old value. A new state is a decision, with
   *  its own way back. */
  const putBack = async (field: "owner_id" | "stakeholder_group", rows: RequirementRead[]) => {
    for (const old of new Set(rows.map((row) => row[field]))) {
      const items = rows
        .filter((row) => row[field] === old)
        .map((row) => ({ requirement_id: row.requirement_id, version: row.current_version }));
      const change = field === "owner_id" ? { owner_id: old } : { stakeholder_group: old };
      const { skipped: left } = await update.mutateAsync({ items, ...change });
      if (left.length > 0) throw new ApiError(409, "skipped", left[0].message);
    }
  };
  const finish = (result: BatchResult) => {
    const said = `${plural(result.changed.length)} changed`;
    if (result.changed.length > 0 && (action === "owner" || action === "group")) {
      const rows = selected.filter((row) => result.changed.includes(row.requirement_id));
      undoable(said, () => putBack(action === "owner" ? "owner_id" : "stakeholder_group", rows));
    } else if (result.changed.length > 0) notify(said, "success");
    const reasons = new Map<string, string[]>(); // one line per reason, however many share it
    for (const item of result.skipped)
      reasons.set(item.message, [...(reasons.get(item.message) ?? []), label(item.requirement_id)]);
    setSkipped([...reasons].map(([message, labels]) => ({ message, labels })));
    setReason("");
    onDone(result.skipped.map((item) => item.requirement_id));
  };
  const fail = (error: unknown) =>
    notify(error instanceof ApiError ? error.message : "Could not change them", "error");

  function submit(event: FormEvent) {
    event.preventDefault();
    const items = selected.map((row) => ({ requirement_id: row.requirement_id, version: row.current_version }));
    if (action === "protect") {
      protect.mutate(
        { requirement_ids: items.map((item) => item.requirement_id), reason: reason.trim() || undefined },
        { onSuccess: () => finish({ changed: items.map((item) => item.requirement_id), skipped: [] }), onError: fail },
      );
      return;
    }
    const change: BatchChange =
      action === "owner" ? { owner_id: owner || null }
      : action === "group" ? { stakeholder_group: group.trim() || null }
      : { state: action as RequirementState, ...(action === "Rejected" ? { reason: reason.trim() } : {}) };
    update.mutate({ items, ...change }, { onSuccess: finish, onError: fail });
  }

  const left = skipped.reduce((count, item) => count + item.labels.length, 0);
  return (
    <div className="batch-bar" role="region" aria-label="Change the selected requirements">
      {selected.length > 0 && (
        <form onSubmit={submit}>
          <strong aria-live="polite">{selected.length} selected</strong>
          {onSelectPage && (
            <Button size="sm" variant="ghost" onClick={onSelectPage}>
              Select the whole page
            </Button>
          )}
          <select
            className="select"
            aria-label="What to do"
            value={action}
            onChange={(event) => setAction(event.target.value as Action)}
          >
            {actions.map((item) => (
              <option key={item.id} value={item.id}>
                {item.label}
              </option>
            ))}
          </select>
          {action === "owner" && (
            <select
              className="select"
              aria-label="New owner"
              value={owner}
              onChange={(event) => setOwner(event.target.value)}
            >
              <option value="">Nobody</option>
              {people.map((person) => (
                <option key={person.id} value={person.id}>
                  {person.name}
                </option>
              ))}
            </select>
          )}
          {action === "group" && (
            <>
              <input
                className="input"
                aria-label="New group"
                placeholder="Group, or empty for none"
                list={listId}
                maxLength={120}
                value={group}
                onChange={(event) => setGroup(event.target.value)}
              />
              <datalist id={listId}>
                {groups.map((name) => (
                  <option key={name} value={name} />
                ))}
              </datalist>
            </>
          )}
          {(action === "Rejected" || action === "protect") && (
            <input
              className="input"
              aria-label="Reason"
              placeholder={action === "protect" ? "Reason (optional)" : "Reason, kept on each of them"}
              minLength={3}
              maxLength={1000}
              required={action === "Rejected"}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
            />
          )}
          <Button type="submit" size="sm" variant={action === "Rejected" ? "danger" : "primary"} loading={busy}>
            Apply to {selected.length}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => { setSkipped([]); onDone([]); }}>
            Clear the selection
          </Button>
        </form>
      )}
      {skipped.length > 0 && (
        <div role="status">
          <p>{plural(left)} {left === 1 ? "was" : "were"} not changed:</p>
          <ul>
            {skipped.map(({ message, labels }) => (
              <li key={message}>
                {message}: <span className="mono">{labels.join(", ")}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
