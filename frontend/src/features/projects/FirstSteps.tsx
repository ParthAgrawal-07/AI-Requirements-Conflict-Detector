import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Icon } from "../../components/Icon";
import { Button } from "../../components/Button";
import { useBaselines } from "../baselines/api";
import { useMembers } from "../channels/api";
import { useFindings } from "../findings/api";

const storeKey = (projectId: string) => `rcd.first-steps.${projectId}`;

export interface FirstStepsProps {
  projectId: string;
  contextConfirmed: boolean;
  hasDocuments: boolean;
  canInvite: boolean;
  onUpload: () => void;
}

/** The way from a new project to its first baseline, for the person who runs it. Every tick comes
 *  from the project itself, never from a click here. The first baseline ends it for good. */
export function FirstSteps(props: FirstStepsProps) {
  const { projectId } = props;
  const [hidden, setHidden] = useState(() => localStorage.getItem(storeKey(projectId)) === "hidden");
  const baselines = useBaselines(projectId);
  if (hidden || !baselines.data || baselines.data.length > 0) return null;
  return (
    <Steps
      {...props}
      onHide={() => {
        localStorage.setItem(storeKey(projectId), "hidden");
        setHidden(true);
      }}
    />
  );
}

function Steps({ projectId, contextConfirmed, hasDocuments, canInvite, onUpload, onHide }: FirstStepsProps & { onHide: () => void }) {
  const { workspaceId = "" } = useParams();
  const base = `/w/${workspaceId}/p/${projectId}`;
  const members = useMembers(workspaceId);
  const confirmed = useFindings(projectId, { status: "confirmed", limit: 1, offset: 0 });
  const dismissed = useFindings(projectId, { status: "dismissed", limit: 1, offset: 0 });

  const steps = [
    {
      done: contextConfirmed,
      name: "Confirm the project context",
      why: "Analysis starts once the project says what it is about.",
      action: <Link to={`${base}/setup`}>Open setup</Link>,
    },
    {
      done: hasDocuments,
      name: "Upload the SRS",
      why: "Every requirement in the PDF or Word file is listed and checked.",
      action: <Button size="sm" onClick={onUpload}>Choose a file</Button>,
    },
    ...(canInvite
      ? [{
          done: (members.data?.length ?? 0) > 1,
          name: "Invite the team",
          why: "Owners and reviewers join with a code.",
          action: <Link to={`/w/${workspaceId}/members`}>Get a join code</Link>,
        }]
      : []),
    {
      done: (confirmed.data?.total ?? 0) + (dismissed.data?.total ?? 0) > 0,
      name: "Decide the first finding",
      why: "Confirm what is a real problem and dismiss what is not.",
      action: <Link to={`${base}/review`}>Open the Review Center</Link>,
    },
    {
      done: false, // the first baseline ends this list
      name: "Freeze the first baseline",
      why: "It keeps the agreed requirements to compare later changes with.",
      action: <Link to={`${base}/baselines`}>Open Baselines</Link>,
    },
  ];
  const next = steps.findIndex((step) => !step.done);

  return (
    <section className="sheet first-steps" aria-labelledby="first-steps-title">
      <header className="sheet-head">
        <h2 id="first-steps-title" className="sheet-title">First steps</h2>
        <span className="muted small">
          {steps.filter((step) => step.done).length} of {steps.length} done
        </span>
        <Button size="sm" variant="ghost" onClick={onHide}>Hide these steps</Button>
      </header>
      <ol>
        {steps.map((step, index) => (
          <li key={step.name} data-done={step.done} aria-current={index === next ? "step" : undefined}>
            <span className="step-mark" aria-hidden="true">{step.done ? <Icon name="check" /> : index + 1}</span>
            <div>
              <strong>{step.name}</strong>
              {step.done ? <span className="sr-only"> (done)</span> : <p className="muted small">{step.why}</p>}
            </div>
            {!step.done && step.action}
          </li>
        ))}
      </ol>
    </section>
  );
}
