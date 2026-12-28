import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError } from "../../api/client";
import { usePermissions } from "../../app/usePermissions";
import { Badge } from "../../components/Badge";
import { Button } from "../../components/Button";
import { Drawer } from "../../components/Drawer";
import { LoadError } from "../../components/LoadError";
import { Loading } from "../../components/Loading";
import { SourceBadge } from "../../components/SourceBadge";
import { useToast } from "../../components/Toast";
import { ReviewActions, type ReviewControl } from "../review/ReviewActions";
import { AiScore, AiScoreNote } from "./AiScore";
import { CategoryBadge } from "./CategoryBadge";
import { LowConfidence } from "./LowConfidence";
import { SeverityControl } from "./SeverityControl";
import { SuggestionPanel } from "./SuggestionPanel";
import { Tie } from "./Tie";
import {
  useAnswerClarification,
  useFinding,
  type Clarification,
  type Finding,
  type FindingRequirement,
} from "./api";

export interface FindingDrawerProps {
  projectId: string;
  findingId: string | null;
  onClose: () => void;
}

function Source({ requirement }: { requirement: FindingRequirement }) {
  const { workspaceId, projectId } = useParams();
  if (requirement.origin === "post" && requirement.origin_message_id) {
    return <span className="tie-source">From a post in a channel</span>;
  }
  const where = [requirement.section_heading, requirement.location].filter(Boolean).join(" · ");
  return (
    <span className="tie-source">
      {where || "From an uploaded document"}
      {requirement.document_id && workspaceId && projectId && (
        <>
          {" · "}
          <Link to={`/w/${workspaceId}/p/${projectId}/requirements`}>Requirements</Link>
        </>
      )}
    </span>
  );
}

/** The finding's clarification question (US-09) and, until someone answers it, the answer form
 *  (FR-23). An answered question shows the resolution instead. */
function ClarificationPanel({ projectId, finding, clarification }: { projectId: string; finding: Finding; clarification: Clarification }) {
  const { can } = usePermissions({ projectId });
  const notify = useToast();
  const answer = useAnswerClarification(projectId, finding.id);
  const [resolution, setResolution] = useState("");
  return (
    <section className="clarification" aria-label="Clarification">
      <h3>Clarification question</h3>
      <p>
        {clarification.question} <Badge tone="ai">AI</Badge>
      </p>
      {clarification.answered ? (
        <p>
          <strong>Answer:</strong> {clarification.resolution}
        </p>
      ) : (
        can("req.comment") && (
          <form
            className="form-stack"
            onSubmit={(event) => {
              event.preventDefault();
              answer.mutate(
                { clarificationId: clarification.id, resolution: resolution.trim() },
                {
                  onSuccess: () => {
                    setResolution("");
                    notify("Answer recorded", "success");
                  },
                  onError: (error) => notify(error instanceof ApiError ? error.message : "Could not save the answer", "error"),
                },
              );
            }}
          >
            <label>
              Answer
              <textarea rows={2} maxLength={2000} required value={resolution} onChange={(e) => setResolution(e.target.value)} />
            </label>
            <div className="row-actions">
              <Button type="submit" size="sm" loading={answer.isPending} disabled={!resolution.trim()}>
                Record answer
              </Button>
            </div>
          </form>
        )
      )}
    </section>
  );
}

/** Who produced the finding, from its actual source (NFR-17): a rule or a person's concern is
 *  never presented as model output (review B23). */
function Provenance({ finding }: { finding: Finding }) {
  if (finding.source === "Rule") return <>Found by a rule check of the stated values, without AI.</>;
  if (finding.source === "Person") return <>Raised by a project member.</>;
  return (
    <>
      Produced by AI analysis{finding.context_version ? ` with project context v${finding.context_version}` : ""}
      {finding.prompt_version ? ` · prompts ${finding.prompt_version}` : ""}.
    </>
  );
}

/** Everything about one finding, for the drawer and the Review Center (US-05, US-07): both
 *  requirements with the problem clause highlighted, then why, what is vague or missing, how sure
 *  the analysis is, its clarification question (US-09), suggestions and the review actions (US-10). */
export function FindingBody({ projectId, finding: data, review }: { projectId: string; finding: Finding; review?: ReviewControl }) {
  return (
    <div className="finding-body">
      <div className="finding-header">
        <CategoryBadge category={data.category} />
        <AiScore finding={data} />
        <SourceBadge source={data.source} />
      </div>
      <SeverityControl projectId={projectId} finding={data} />
      {data.source === "AI" && data.low_confidence && <LowConfidence />}
      <Tie finding={data} headings under={(requirement) => <Source requirement={requirement} />} />
      <section aria-labelledby="finding-why">
        <h3 id="finding-why">Why</h3>
        <p className="finding-why">{data.explanation}</p>
        {data.vague_terms.length > 0 && (
          <p>
            <strong>Vague wording:</strong> {data.vague_terms.map((term) => `“${term}”`).join(", ")}
          </p>
        )}
        {data.missing_information.length > 0 && (
          <>
            <strong>What is missing</strong>
            <ul>
              {data.missing_information.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </>
        )}
        <AiScoreNote finding={data} />
        <p className={data.source === "AI" ? "small finding-provenance" : "muted small"}>
          <Provenance finding={data} /> People decide what to do with it.
        </p>
      </section>
      {data.clarification && (
        <ClarificationPanel projectId={projectId} finding={data} clarification={data.clarification} />
      )}
      <SuggestionPanel findingId={data.id} />
      <ReviewActions finding={data} projectId={projectId} {...review} />
    </div>
  );
}

export function FindingDrawer({ projectId, findingId, onClose }: FindingDrawerProps) {
  const finding = useFinding(findingId);
  const data = finding.data;
  return (
    <Drawer open={findingId !== null} title={data ? `${data.category} finding` : "Finding"} onClose={onClose}>
      {finding.isLoading && <Loading />}
      {finding.isError && <LoadError query={finding}>This finding could not be loaded.</LoadError>}
      {data && <FindingBody projectId={projectId} finding={data} />}
    </Drawer>
  );
}
