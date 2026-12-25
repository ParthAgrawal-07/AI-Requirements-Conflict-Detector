import { Badge } from "../../components/Badge";
import type { Finding } from "./api";

type Scored = Pick<Finding, "source" | "category" | "ai_category" | "confidence_percent" | "reliability" | "rules_agreeing">;

const measuredCategory = (finding: Scored) => finding.ai_category ?? finding.category;

const agrees = (finding: Scored) => (finding.rules_agreeing ?? []).length > 0;

/** The AI's own score, named as such, beside how often findings like it were right when measured
 *  (US-07, ADR-43). The score averaged 95% where 75% were right, so it is never shown alone as
 *  "confidence". Rule checks and people's concerns have no score. */
export function AiScore({ finding }: { finding: Scored }) {
  if (finding.source !== "AI") return null;
  const measured = finding.reliability;
  return (
    <span className="ai-score">
      <span className="confidence">AI score {finding.confidence_percent}%</span>
      {agrees(finding) && (
        <>
          {" "}
          <Badge tone="approved" icon="check">
            A rule check agrees
          </Badge>
        </>
      )}
      {measured && (
        <span className="muted small">
          {" "}
          · right {measured.right} of {measured.findings} times in tests
        </span>
      )}
    </span>
  );
}

/** The same in a sentence, for the side-by-side view, with how sure the measurement itself is. */
export function AiScoreNote({ finding }: { finding: Scored }) {
  if (finding.source !== "AI") return null;
  const measured = finding.reliability;
  return (
    <p className="small ai-score-note">
      {agrees(finding) && <>A rule check found the same conflict: {finding.rules_agreeing?.join("; ").toLowerCase()}. </>}
      The AI scored this {finding.confidence_percent}% itself.{" "}
      {measured ? (
        <>
          In tests, {measured.right} of {measured.findings} {measuredCategory(finding).toLowerCase()} findings {agrees(finding) ? "with that agreement " : ""}were right.
          That is a small sample, so expect between {measured.low_percent}% and {measured.high_percent}%.
        </>
      ) : (
        <>How often it is right has not been measured for this AI model.</>
      )}{" "}
      Check it against the text.
    </p>
  );
}
