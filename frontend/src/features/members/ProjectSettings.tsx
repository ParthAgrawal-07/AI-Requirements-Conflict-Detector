import { useEffect, useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { ApiError, apiFetch } from "../../api/client";
import { useTab } from "../../app/useAddress";
import { usePermissions } from "../../app/usePermissions";
import { Button } from "../../components/Button";
import { Tabs } from "../../components/Tabs";
import { useToast } from "../../components/Toast";
import { AiKeyNotice } from "../auth/AiKeyNotice";
import { DeleteProject } from "../setup/DeleteForGood";
import { useProject } from "../projects/api";
import { AlertsTab } from "./AlertsTab";
import { DecisionRulesTab } from "./DecisionRulesTab";
import { PrivacyTab } from "./PrivacyTab";
import { SystemStatusTab } from "./SystemStatusTab";

// API by Heet (US-06): GET /projects/{p}/thresholds/preview, POST /projects/{p}/reanalyse;
// the values are saved with PATCH /projects/{p} (Parth). Key: ["threshold-preview", p, s, c].

interface PairExample {
  a_label: string | null;
  b_label: string | null;
  similarity: number;
  finding: string | null;
  found_by: string | null;
}

interface ThresholdPreview {
  similarity: {
    threshold: number;
    current: number;
    pairs_above: number;
    pairs_compared: number;
    above: PairExample[];
    below: PairExample[];
    truncated: boolean;
  };
  confidence: { threshold: number; current: number; confident: number; low_confidence: number };
}

const PREVIEW_DEBOUNCE_MS = 400;

function usePreview(projectId: string, similarity: number, confidence: number) {
  return useQuery({
    queryKey: ["threshold-preview", projectId, similarity, confidence],
    queryFn: () =>
      apiFetch<ThresholdPreview>(`/projects/${projectId}/thresholds/preview`, { query: { similarity, confidence } }),
    placeholderData: keepPreviousData,
  });
}

const percent = (value: number) => `${Math.round(value * 100)}%`;
const FOUND_BY: Record<string, string> = { rule: "Rule", person: "Person" };

/** Pairs closest to the limit. One decimal: 74.9% and 75.1% fall on different sides of 75%. */
function Examples({ title, rows }: { title: string; rows: PairExample[] }) {
  return (
    <div>
      <h3 className="mini-title">{title}</h3>
      {rows.length === 0 ? (
        <p className="muted small">None</p>
      ) : (
        <ul className="pair-list">
          {rows.map((row, index) => (
            <li key={index}>
              <span className="row-key">
                {row.a_label ?? "?"} · {row.b_label ?? "?"}
              </span>{" "}
              <span>{(row.similarity * 100).toFixed(1)}% alike</span>
              {row.finding && (
                <span className="muted small">
                  {" "}
                  {row.finding} ({FOUND_BY[row.found_by ?? ""] ?? "AI"})
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Thresholds (US-06): sliders with a live preview of what a candidate value would compare and
 *  skip, saved without code changes and applied by re-analysis (no re-upload). */
export function ThresholdsTab({ projectId }: { projectId: string }) {
  const project = useProject(projectId);
  const queryClient = useQueryClient();
  const notify = useToast();
  const [similarity, setSimilarity] = useState<number | null>(null);
  const [confidence, setConfidence] = useState<number | null>(null);
  const [previewed, setPreviewed] = useState<[number, number] | null>(null);
  const sim = similarity ?? project.data?.similarity_threshold ?? 0.75;
  const conf = confidence ?? project.data?.confidence_threshold ?? 0.5;
  useEffect(() => {
    const timer = setTimeout(() => setPreviewed([sim, conf]), PREVIEW_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [sim, conf]);
  const preview = usePreview(projectId, previewed?.[0] ?? sim, previewed?.[1] ?? conf);

  const save = useMutation({
    mutationFn: () =>
      apiFetch(`/projects/${projectId}`, {
        method: "PATCH",
        json: { similarity_threshold: sim, confidence_threshold: conf },
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["project", projectId] });
      notify("Thresholds saved — re-analyse to apply them to existing requirements", "success");
    },
    onError: (error) => notify(error instanceof ApiError ? error.message : "Could not save", "error"),
  });
  const reanalyse = useMutation({
    mutationFn: () => apiFetch<{ queued: number }>(`/projects/${projectId}/reanalyse`, { method: "POST" }),
    onSuccess: (result) => notify(`Re-analysis queued for ${result.queued} item${result.queued === 1 ? "" : "s"}`, "success"),
    onError: (error) => notify(error instanceof ApiError ? error.message : "Could not re-analyse", "error"),
  });
  const data = preview.data;
  const changed =
    project.data && (sim !== project.data.similarity_threshold || conf !== project.data.confidence_threshold);

  return (
    <section aria-label="Thresholds" className="form-stack">
      <div className="threshold">
        <h2>Which requirements should the AI compare?</h2>
        <p className="muted">
          The AI checks two requirements against each other only when they are alike enough. Rule checks always run.
        </p>
        <label>
          <span className="threshold-value">
            Similarity threshold <strong>{percent(sim)}</strong>
          </span>
          <input
            type="range"
            min={0.3}
            max={0.95}
            step={0.01}
            value={sim}
            aria-valuetext={`${percent(sim)} alike`}
            onChange={(event) => setSimilarity(Number(event.target.value))}
          />
          <span className="threshold-ends" aria-hidden="true">
            <span>Compares more, uses more AI</span>
            <span>Compares only near copies</span>
          </span>
        </label>
        {data && (
          <div className="threshold-result" aria-live="polite">
            <p>
              <strong>{data.similarity.pairs_above.toLocaleString()}</strong> of{" "}
              {data.similarity.pairs_compared.toLocaleString()} pairs would be compared
              {sim !== data.similarity.current && ` (saved now: ${percent(data.similarity.current)})`}.
            </p>
            {data.similarity.truncated && <p className="muted small">Large project: the first 500 requirements.</p>}
            <details className="panel-fold">
              <summary>See the pairs just above and below {percent(data.similarity.threshold)}</summary>
              <div className="preview-columns">
                <Examples title="Just above: compared" rows={data.similarity.above} />
                <Examples title="Just below: skipped" rows={data.similarity.below} />
              </div>
            </details>
          </div>
        )}
      </div>
      <div className="threshold">
        <h2>When is an AI finding too unsure?</h2>
        <p className="muted">
          Findings the AI scores below this are marked “low confidence”. They stay in the list.
        </p>
        <label>
          <span className="threshold-value">
            AI score threshold <strong>{percent(conf)}</strong>
          </span>
          <input
            type="range"
            min={0}
            max={1}
            step={0.05}
            value={conf}
            aria-valuetext={percent(conf)}
            onChange={(event) => setConfidence(Number(event.target.value))}
          />
          <span className="threshold-ends" aria-hidden="true">
            <span>Marks fewer</span>
            <span>Marks more</span>
          </span>
        </label>
        {data && (
          <div className="threshold-result" aria-live="polite">
            <p>
              <strong>{data.confidence.low_confidence}</strong> of{" "}
              {data.confidence.confident + data.confidence.low_confidence} AI findings would be marked
              {conf !== data.confidence.current && ` (saved now: ${percent(data.confidence.current)})`}.
            </p>
            <p className="muted small">The AI scores nearly everything above 90%, so lower settings mark very few.</p>
          </div>
        )}
      </div>
      <AiKeyNotice>Until then, re-analysing runs the rules only.</AiKeyNotice>
      <div className="threshold-save">
        <div className="button-row">
          <Button variant="primary" disabled={!changed} loading={save.isPending} onClick={() => save.mutate()}>
            Save thresholds
          </Button>
          <Button loading={reanalyse.isPending} onClick={() => reanalyse.mutate()}>
            Re-analyse the project
          </Button>
        </div>
        <p className="muted small">
          Saving changes what happens to new text. Re-analyse to apply it to the requirements already here: that sends
          what the AI has not checked yet to Groq, on your key.
        </p>
      </div>
    </section>
  );
}

/** Project settings (US-06, US-57, NFR-08, ADR-53): thresholds, decision rules, privacy, alerts and system status. Managers only edit. */
export function ProjectSettings({ tab: initial = "thresholds" }: { tab?: "thresholds" | "decision-rules" }) {
  const { workspaceId = "", projectId = "" } = useParams();
  const { can } = usePermissions({ projectId });
  const tabs = [
    ...(can("project.manage") ? [{ id: "thresholds", label: "Thresholds" }] : []),
    { id: "decision-rules", label: "Decision rules" },
    ...(can("project.manage")
      ? [
          { id: "privacy", label: "AI and privacy" },
          { id: "alerts", label: "Alerts to other apps" },
          { id: "system-status", label: "System status" },
        ]
      : []),
    ...(can("workspace.manage") ? [{ id: "delete", label: "Delete" }] : []),
  ];
  // ?tab=system-status: "background jobs failed" on Home opens the right one.
  const ids = tabs.map((item) => item.id);
  const [selected, setTab] = useTab(ids, ids.includes(initial) ? initial : "decision-rules");
  return (
    <div className="page project-settings">
      <header className="page-header">
        <h1>Project settings</h1>
      </header>
      <Tabs label="Project settings" tabs={tabs} selected={selected} onSelect={setTab}>
        {selected === "thresholds" && <ThresholdsTab projectId={projectId} />}
        {selected === "decision-rules" && <DecisionRulesTab workspaceId={workspaceId} projectId={projectId} />}
        {selected === "privacy" && <PrivacyTab projectId={projectId} />}
        {selected === "alerts" && <AlertsTab projectId={projectId} />}
        {selected === "system-status" && <SystemStatusTab projectId={projectId} />}
        {selected === "delete" && <DeleteProject workspaceId={workspaceId} projectId={projectId} />}
      </Tabs>
    </div>
  );
}
