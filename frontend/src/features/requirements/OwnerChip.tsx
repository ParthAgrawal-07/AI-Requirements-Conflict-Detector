import { Icon } from "../../components/Icon";

export interface OwnerChipProps {
  ownerName: string | null;
  group: string | null;
}

/** Who owns a requirement and for which stakeholder group (US-36, interface design §6). */
export function OwnerChip({ ownerName, group }: OwnerChipProps) {
  return (
    <span className="owner-chip" title="Owner · stakeholder group">
      <Icon name="user" size={14} />
      {ownerName ?? <span className="muted">Unassigned</span>}
      {group && <span className="muted"> · {group}</span>}
    </span>
  );
}
