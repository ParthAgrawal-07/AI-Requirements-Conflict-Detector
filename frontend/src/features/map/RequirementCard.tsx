import { memo } from "react";
import { Badge, type BadgeTone } from "../../components/Badge";
import { Icon, type IconName } from "../../components/Icon";
import type { RequirementState } from "../../api/types";
import type { GraphNode } from "./api";

const TONE: Record<RequirementState, BadgeTone> = {
  Proposed: "proposed",
  Under_Review: "info",
  Approved: "approved",
  Implemented: "approved",
  Rejected: "neutral",
  Deprecated: "neutral",
};

const TYPE: Record<string, string | undefined> = { non_functional: "Non-functional", constraint: "Constraint" };

export interface RequirementCardProps {
  node: GraphNode;
  /** The statement; undefined while it is loading. */
  text: string | undefined;
  unclear: boolean;
  incomplete: boolean;
}

/** One requirement on the map, readable without opening it: its ID, its state and what it says.
 *  Drawn over the canvas, which handles the pointer; the table view is its accessible twin. */
export const RequirementCard = memo(function RequirementCard({ node, text, unclear, incomplete }: RequirementCardProps) {
  const notes: [boolean, IconName, string][] = [
    [node.is_protected, "shield", "Protected"],
    [unclear, "question", "Unclear wording"],
    [incomplete, "gap", "Missing details"],
    [node.open_issues > 0, "issues", node.open_issues === 1 ? "1 issue" : `${node.open_issues} issues`],
  ];
  const type = TYPE[node.req_type ?? ""]; // most are functional, so only the others say it
  const shown = notes.filter(([on]) => on);
  return (
    <div className="map-card" data-id={node.id}>
      <div className="map-card-head">
        <strong>{node.label ?? "Unnumbered"}</strong>
        <Badge tone={TONE[node.state]}>{node.state.replace("_", " ")}</Badge>
      </div>
      <p>{text ?? ""}</p>
      {(shown.length > 0 || type) && (
        <div className="map-card-notes">
          {shown.map(([, icon, label]) => (
            <span key={label}>
              <Icon name={icon} size={12} />
              {label}
            </span>
          ))}
          {type && <span className="map-card-type">{type}</span>}
        </div>
      )}
    </div>
  );
});
