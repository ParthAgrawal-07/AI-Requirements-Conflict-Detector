import { useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch } from "../../api/client";
import type { Project } from "../../api/types";
import { Button } from "../../components/Button";
import { Loading } from "../../components/Loading";
import { useToast } from "../../components/Toast";
import { useProject } from "../projects/api";

// API by Parth (ADR-42): the values are part of PATCH /projects/{p}; the server applies them to every AI call.

// Groq is the only provider the app calls (ADR-57). A project that had ruled it out has external AI off.
const usesGroq = (project: Project) => project.ai_external_enabled && (project.ai_providers?.includes("groq") ?? true);

/** AI and privacy (NFR-14): what may leave our servers, and how long uploaded files are kept. */
export function PrivacyTab({ projectId }: { projectId: string }) {
  const project = useProject(projectId);
  if (!project.data) return <Loading />;
  return <PrivacyForm key={projectId} project={project.data} />;
}

function PrivacyForm({ project }: { project: Project }) {
  const queryClient = useQueryClient();
  const notify = useToast();
  const [external, setExternal] = useState(usesGroq(project));
  const [redact, setRedact] = useState(project.ai_redaction_enabled);
  const [terms, setTerms] = useState(project.ai_redacted_terms.join("\n"));
  const [days, setDays] = useState(project.document_retention_days?.toString() ?? "");

  const save = useMutation({
    mutationFn: () =>
      apiFetch<Project>(`/projects/${project.id}`, {
        method: "PATCH",
        json: {
          ai_external_enabled: external,
          ai_providers: null,
          ai_redaction_enabled: redact,
          ai_redacted_terms: terms.split("\n").map((term) => term.trim()).filter(Boolean),
          document_retention_days: days === "" ? null : Number(days),
        },
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["project", project.id] });
      notify("Saved. It applies from the next analysis step", "success");
    },
    onError: (error) => notify(error instanceof ApiError ? error.message : "Could not save", "error"),
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    save.mutate();
  }

  return (
    <form aria-label="AI and privacy" className="form-stack" onSubmit={submit}>
      <label className="checkbox">
        <input type="checkbox" checked={external} onChange={(event) => setExternal(event.target.checked)} />
        Send requirement text to an external AI provider, Groq
      </label>
      <p className="muted small">
        {external
          ? "The AI finds conflicts the rules cannot see, and drafts questions and suggestions. Each call goes out on the Groq key of the person whose action started it."
          : "Local only: rules and the similarity model run on our own servers and nothing is sent out. Findings that need the AI are not made."}
      </p>
      {external && (
        <>
          <label className="checkbox">
            <input type="checkbox" checked={redact} onChange={(event) => setRedact(event.target.checked)} />
            Hide confidential details before sending
          </label>
          <p className="muted small">
            E-mail addresses, phone, card and bank account numbers and access keys are replaced by placeholders and put
            back in the answer. Names in a sentence are only hidden when you list them here.
          </p>
          {redact && (
            <label>
              Also hide these words, one per line
              <textarea rows={4} value={terms} onChange={(event) => setTerms(event.target.value)} />
            </label>
          )}
        </>
      )}
      <label>
        Delete uploaded files after this many days
        <input
          type="number"
          min={1}
          max={3650}
          value={days}
          placeholder="Keep them"
          onChange={(event) => setDays(event.target.value)}
        />
        <span className="muted small">
          Only the file is deleted. The requirements taken from it, findings and history stay.
        </span>
      </label>
      <div>
        <Button type="submit" variant="primary" loading={save.isPending}>
          Save
        </Button>
      </div>
    </form>
  );
}
