import type { ReactNode } from "react";
import { Icon } from "../../components/Icon";
import { ProtectedBadge } from "../compliance/ProtectedBadge";
import { CATEGORY_ICONS, highlight, type Finding, type FindingRequirement } from "./api";

export interface TieProps {
  finding: Pick<Finding, "category" | "evidence_spans" | "requirements">;
  /** The heading level of the requirement IDs: none in a list, where the card is one item. */
  headings?: boolean;
  /** Under each text, e.g. where the requirement comes from. */
  under?: (requirement: FindingRequirement) => ReactNode;
}

/** The requirements a finding is about, tied by the problem between them: the two texts side by
 *  side with the clashing words marked, joined by the category's own mark. On a phone the tie runs
 *  downwards. A finding on one requirement has nothing to tie. */
export function Tie({ finding, headings = false, under }: TieProps) {
  const pair = finding.requirements.length === 2;
  const Title = headings ? "h3" : "p";
  return (
    <div className={pair ? "tie" : "tie tie-stack"} data-category={finding.category}>
      {finding.requirements.map((requirement, index) => {
        const spans = finding.evidence_spans.filter((span) => span.requirement_id === requirement.id);
        const content = (
          <>
            <Title className="tie-id">
              {requirement.label ?? "Unnumbered"}
              {headings && requirement.is_protected && <ProtectedBadge compact />}
            </Title>
            <p className="tie-text">
              {highlight(requirement.body, spans).map((part, at) =>
                part.marked ? <mark key={at}>{part.text}</mark> : <span key={at}>{part.text}</span>,
              )}
            </p>
            {under?.(requirement)}
          </>
        );
        return [
          pair && index === 1 && (
            <span key="mark" className="tie-mark" aria-hidden="true">
              <span>
                <Icon name={CATEGORY_ICONS[finding.category]} size={15} />
              </span>
            </span>
          ),
          headings ? (
            <section key={requirement.id} className="tie-end" aria-label={requirement.label ?? "Requirement"}>
              {content}
            </section>
          ) : (
            <div key={requirement.id} className="tie-end">
              {content}
            </div>
          ),
        ];
      })}
    </div>
  );
}
