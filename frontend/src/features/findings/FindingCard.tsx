import { Badge } from "../../components/Badge";
import { Button } from "../../components/Button";
import { SourceBadge } from "../../components/SourceBadge";
import { ProtectedBadge } from "../compliance/ProtectedBadge";
import { AiScore } from "./AiScore";
import { STATUS_LABEL, type Finding } from "./api";
import { CategoryBadge } from "./CategoryBadge";
import { LowConfidence } from "./LowConfidence";
import { SeverityBadge } from "./SeverityBadge";
import { Tie } from "./Tie";

export interface FindingCardProps {
  finding: Finding;
  onOpen?: (finding: Finding) => void;
}

/** A finding in a list (US-07): what kind and how bad (US-08), the requirement texts tied by the
 *  problem, then why. The AI's own score stands beside how often such findings were right in tests
 *  (ADR-43); "AI" says who produced it (DR-04). */
export function FindingCard({ finding, onOpen }: FindingCardProps) {
  const labels = finding.requirements.map((r) => r.label ?? "unnumbered requirement");
  return (
    <article className="finding-card" aria-label={`${finding.category} finding about ${labels.join(" and ")}`}>
      <header className="finding-header">
        <CategoryBadge category={finding.category} />
        <SeverityBadge finding={finding} />
        {finding.requirements.some((requirement) => requirement.is_protected) && (
          <ProtectedBadge compact />
        )}
        {finding.status !== "flagged" && <Badge tone="neutral">{STATUS_LABEL[finding.status]}</Badge>}
        <span className="finding-found">
          <AiScore finding={finding} />
          {/* Who found it (NFR-17): rule checks and people's concerns are not AI output. */}
          <SourceBadge source={finding.source} />
        </span>
      </header>
      <Tie finding={finding} />
      <div className="finding-foot">
        <div>
          <p className="finding-explanation">{finding.explanation}</p>
          {finding.source === "AI" && finding.low_confidence && <LowConfidence />}
        </div>
        {onOpen && (
          <Button size="sm" onClick={() => onOpen(finding)}>
            View side by side
          </Button>
        )}
      </div>
    </article>
  );
}
