import { useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ApiError } from "../../api/client";
import { useKeptText } from "../../app/useKeptText";
import { usePermissions } from "../../app/usePermissions";
import { Badge } from "../../components/Badge";
import { Button } from "../../components/Button";
import { Icon } from "../../components/Icon";
import { Loading } from "../../components/Loading";
import { useToast } from "../../components/Toast";
import { useDocuments } from "../projects/api";
import { DocumentProgressList, UploadDialog } from "../projects/UploadDialog";
import {
  useProjectContext,
  useSaveContext,
  type BriefField,
  type BriefValues,
  type ProjectContext,
} from "./api";

// One text box per brief column. Lists are edited as text: actors one per line, glossary
// "term: meaning" per line.
type FormKey =
  | "purpose"
  | "scope_in"
  | "scope_out"
  | "actors"
  | "environment"
  | "glossary"
  | "constraints"
  | "quality_goals"
  | "regulations";
export type BriefForm = Record<FormKey, string>;

const FIELD_OF: Record<FormKey, BriefField> = {
  purpose: "purpose",
  scope_in: "scope",
  scope_out: "scope",
  actors: "actors",
  environment: "environment",
  glossary: "glossary",
  constraints: "constraints",
  quality_goals: "quality_goals",
  regulations: "regulations",
};

const LABELS: Record<FormKey, string> = {
  purpose: "Purpose and problem",
  scope_in: "In scope",
  scope_out: "Out of scope",
  actors: "User classes and actors (one per line)",
  environment: "Operating environment and domain",
  glossary: "Glossary (one “term: meaning” per line)",
  constraints: "Constraints and assumptions",
  quality_goals: "Quality goals",
  regulations: "Applicable regulations",
};

const REQUIRED: FormKey[] = ["purpose", "scope_in", "scope_out", "actors", "environment"];

// The brief is nine text boxes; three at a time are easier to face (ADR-74).
const STEPS: { name: string; keys: FormKey[] }[] = [
  { name: "What it is", keys: ["purpose", "scope_in", "scope_out"] },
  { name: "Who uses it, and where", keys: ["actors", "environment"] },
  { name: "More details (optional)", keys: ["glossary", "constraints", "quality_goals", "regulations"] },
];

export function toForm(values: BriefValues | undefined): BriefForm {
  return {
    purpose: values?.purpose ?? "",
    scope_in: values?.scope_in ?? "",
    scope_out: values?.scope_out ?? "",
    actors: (values?.actors ?? []).join("\n"),
    environment: values?.environment ?? "",
    glossary: (values?.glossary ?? []).map((g) => `${g.term}: ${g.meaning}`).join("\n"),
    constraints: values?.constraints ?? "",
    quality_goals: values?.quality_goals ?? "",
    regulations: values?.regulations ?? "",
  };
}

function lines(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

/** Only what the person changed, in the API's shape (editing a field confirms it). */
export function changedValues(form: BriefForm, saved: BriefForm): BriefValues {
  const changes: BriefValues = {};
  for (const key of Object.keys(form) as FormKey[]) {
    if (form[key].trim() === saved[key].trim()) continue;
    if (key === "actors") {
      changes.actors = lines(form.actors);
    } else if (key === "glossary") {
      changes.glossary = lines(form.glossary).map((line) => {
        const at = line.indexOf(":");
        return at > 0
          ? { term: line.slice(0, at).trim(), meaning: line.slice(at + 1).trim() }
          : { term: line, meaning: line };
      });
    } else {
      changes[key] = form[key].trim() || null;
    }
  }
  return changes;
}

/** What was typed and not saved yet, from the copy in this browser. */
function parseTyped(text: string): Partial<BriefForm> {
  try {
    const typed = JSON.parse(text || "{}") as Record<string, unknown>;
    return Object.fromEntries(
      Object.entries(typed).filter(([key, value]) => key in LABELS && typeof value === "string"),
    );
  } catch {
    return {};
  }
}

function statusOf(context: ProjectContext | undefined, field: BriefField) {
  return context?.fields.find((state) => state.field === field)?.status ?? null;
}

/** Setup wizard (US-24, US-60): the context step cannot be skipped. Upload the initial SRS
 *  (its brief is drafted by AI), write the brief, or both; AI-drafted fields stay labelled until
 *  someone confirms or edits them. Confirming every required field makes the project Active. */
export function SetupWizard() {
  const { workspaceId = "", projectId = "" } = useParams();
  const navigate = useNavigate();
  const notify = useToast();
  const { can } = usePermissions({ projectId });
  const documents = useDocuments(projectId);
  const processing = (documents.data?.items ?? []).some((doc) =>
    ["queued", "processing"].includes(doc.status),
  );
  const context = useProjectContext(projectId, { poll: processing });
  const save = useSaveContext(projectId);

  const saved = useMemo(() => toForm(context.data?.latest?.values), [context.data]);
  // Only what the person changed: a fresh AI draft or a save fills the rest, never over their words.
  const [typedText, setTypedText] = useKeptText(`brief.${projectId}`);
  const typed = useMemo(() => parseTyped(typedText), [typedText]);
  const form: BriefForm = { ...saved, ...typed };
  const [step, setStep] = useState(0);
  const formBox = useRef<HTMLFormElement>(null);
  const [confirm, setConfirm] = useState<Set<BriefField>>(new Set());
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (context.isLoading) return <div className="page"><Loading label="Loading the project context…" lines={6} /></div>;
  const data = context.data;
  const editable = can("project.context");
  const active = data?.project_status === "active";
  const last = step === STEPS.length - 1;

  const change = (key: FormKey, value: string) => {
    const next = { ...typed, [key]: value };
    if (value === saved[key]) delete next[key];
    setTypedText(Object.keys(next).length > 0 ? JSON.stringify(next) : "");
  };

  const goTo = (next: number) => {
    setStep(next);
    requestAnimationFrame(() => formBox.current?.querySelector("textarea")?.focus());
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    if (!last && !active) return goTo(step + 1); // Enter or Next: the browser has checked this step
    const gap = STEPS.findIndex(({ keys }) => keys.some((key) => REQUIRED.includes(key) && !form[key].trim()));
    if (gap >= 0) {
      goTo(gap);
      setError("Fill in the fields marked with * first.");
      return;
    }
    try {
      const result = await save.mutateAsync({
        fields: changedValues(form, saved),
        confirm: [...confirm],
        reason: data?.project_status === "active" ? "Edited in the setup wizard" : undefined,
      });
      setConfirm(new Set());
      setTypedText("");
      if (result.activated) {
        notify("Context confirmed. The project is Active and analysis is on.", "success");
        navigate(`/w/${workspaceId}/p/${projectId}`);
      } else {
        notify("Saved.", "success");
      }
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Could not save the context.");
    }
  };

  const fieldRow = (key: FormKey) => {
    const field = FIELD_OF[key];
    const status = statusOf(data, field);
    return (
      <div className="field" key={key}>
        <label htmlFor={`brief-${key}`}>
          {LABELS[key]} {REQUIRED.includes(key) && <span aria-hidden="true">*</span>}{" "}
          {status === "ai_drafted" && <Badge tone="ai">AI-drafted</Badge>}
          {status === "confirmed" && <Badge tone="approved">confirmed</Badge>}
        </label>
        <textarea
            id={`brief-${key}`}
            className="textarea"
            rows={key === "purpose" || key === "glossary" ? 4 : 2}
            required={REQUIRED.includes(key)}
            readOnly={!editable}
            value={form[key]}
            onChange={(event) => change(key, event.target.value)}
          />
        {status === "ai_drafted" && editable && form[key] === saved[key] && (
          <label className="checkbox field-hint">
            <input
              type="checkbox"
              checked={confirm.has(field)}
              onChange={(event) => {
                const next = new Set(confirm);
                if (event.target.checked) next.add(field);
                else next.delete(field);
                setConfirm(next);
              }}
            />{" "}
            The AI draft is right — confirm it as it is
          </label>
        )}
      </div>
    );
  };

  return (
    <div className="page page-narrow">
      <h1>Give the project its context</h1>
      <p className="page-sub">
        The AI reads this with every requirement, so it knows what the product is, who uses it and
        what your terms mean. Upload the initial SRS to have the brief drafted for you, write it
        yourself, or both.
      </p>
      {data && (
        <p role="status" className="muted">
          Step 2 of 2.{" "}
          <strong>
            {data.required_confirmed} of {data.required_total}
          </strong>{" "}
          required fields confirmed
          {data.missing_fields.length > 0 && <> · missing: {data.missing_fields.join(", ")}</>}
        </p>
      )}

      <section className="sheet setup-sheet">
        <h2 className="sheet-title">Initial SRS</h2>
        <DocumentProgressList documents={documents.data?.items ?? []} />
        {processing && (
          <p className="muted">Extracting… drafted fields appear below when it finishes.</p>
        )}
        {(can("doc.upload") || can("baseline.manage")) && (
          <Button onClick={() => setUploading(true)}>
            <Icon name="upload" />
            Upload initial SRS
          </Button>
        )}
      </section>

      <form ref={formBox} onSubmit={submit} className="sheet setup-sheet">
        <h2 className="sheet-title">Project brief</h2>
        <ol className="form-steps" aria-label="Parts of the brief">
          {STEPS.map(({ name, keys }, index) => (
            <li key={name}>
              <button type="button" aria-current={index === step ? "step" : undefined} onClick={() => setStep(index)}>
                <span className="step-mark" aria-hidden="true">
                  {keys.every((key) => form[key].trim()) ? <Icon name="check" /> : index + 1}
                </span>
                {name}
              </button>
            </li>
          ))}
        </ol>
        {typedText && (
          <p className="muted small" role="status">
            Your changes are kept in this browser until you save.{" "}
            <button type="button" className="link-button" onClick={() => setTypedText("")}>
              Discard them
            </button>
          </p>
        )}
        {!editable && (
          <p className="muted">Only members who can edit the project context can change this.</p>
        )}
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
        {STEPS[step].keys.map(fieldRow)}
        <div className="form-end">
          {step > 0 && <Button variant="ghost" onClick={() => goTo(step - 1)}>Back</Button>}
          {!last && (!editable || active) && <Button onClick={() => goTo(step + 1)}>Next</Button>}
          {!last && editable && !active && <Button type="submit" variant="primary">Next</Button>}
          {editable && (last || active) && (
            <Button type="submit" variant="primary" loading={save.isPending}>
              Save and confirm
            </Button>
          )}
        </div>
      </form>
      <UploadDialog projectId={projectId} open={uploading} onClose={() => setUploading(false)} />
    </div>
  );
}
