import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ApiError } from "../../api/client";
import { usePermissions } from "../../app/usePermissions";
import { BeforeAfter } from "../../components/BeforeAfter";
import { Badge } from "../../components/Badge";
import { Button } from "../../components/Button";
import { Icon } from "../../components/Icon";
import { useToast } from "../../components/Toast";
import { AiKeyNotice } from "../auth/AiKeyNotice";
import { useFinding } from "./api";
import {
  REJECTIONS,
  TBD,
  useRegenerate,
  useSuggestion,
  useSuggestionFeedback,
  type FeedbackAction,
  type Prefill,
} from "./suggestions";

const LETTERS = ["A", "B", "C"];

/** The text with every ``[TBD — confirm]`` highlighted: a value a person must supply. */
function WithPlaceholders({ text }: { text: string }) {
  const parts = text.split(TBD);
  return (
    <>
      {parts.map((part, index) => (
        <span key={index}>
          {part}
          {index < parts.length - 1 && <mark className="tbd">{TBD}</mark>}
        </span>
      ))}
    </>
  );
}

/** The text with the values a person typed in place of its placeholders, first to last. */
function fillIn(text: string, values: string[]): string {
  return text
    .split(TBD)
    .reduce((filled, part, index) => filled + (values[index - 1]?.trim() || TBD) + part);
}

function Heading() {
  return (
    <h3 className="icon-line">
      Suggested solutions <Badge tone="ai">AI</Badge>
    </h3>
  );
}

/** The panel, unless AI suggestions are switched off here (ADR-67). */
export function SuggestionPanel({ findingId }: { findingId: string }) {
  const { projectId = "" } = useParams();
  const { isOn, answered } = usePermissions({ projectId });
  if (!answered) return <p className="muted small">Loading suggestions…</p>;
  return isOn("ai_suggestions") ? <Suggestions findingId={findingId} /> : null;
}

/** Suggested solutions (US-45, interface design §8a): up to three AI options with their
 *  trade-off and AI score; people accept, edit, reject with a reason, defer, mark a preference
 *  or regenerate. Accepting opens a pre-filled change — it never changes a requirement itself. */
function Suggestions({ findingId }: { findingId: string }) {
  const { workspaceId = "", projectId = "" } = useParams();
  const navigate = useNavigate();
  const notify = useToast();
  const { can } = usePermissions({ projectId });
  const suggestion = useSuggestion(findingId);
  const finding = useFinding(findingId);
  const feedback = useSuggestionFeedback(findingId);
  const regenerate = useRegenerate(findingId);
  const [selected, setSelected] = useState(0);
  const [editing, setEditing] = useState<string | null>(null);
  const [values, setValues] = useState<string[]>([]); // for the selected option's placeholders
  const [instruction, setInstruction] = useState("");
  const base = `/w/${workspaceId}/p/${projectId}`;
  const data = suggestion.data;

  if (!data) return suggestion.isLoading ? <p className="muted small">Loading suggestions…</p> : null;
  if (data.status === "pending" || data.status === "waiting_budget") {
    return (
      <section className="suggestion-panel" aria-label="Suggested solutions">
        <Heading />
        <p className="muted small" aria-live="polite">
          {data.status === "pending" ? "Generating suggestions…" : "Waiting for this month's AI budget."}
        </p>
      </section>
    );
  }
  if (data.status === "failed" && data.error?.startsWith("ai_key_")) {
    return (
      <section className="suggestion-panel" aria-label="Suggested solutions">
        <h3>Suggested solutions <Badge tone="ai">AI</Badge></h3>
        <p className="muted small">The suggestions did not run: there was a problem with the Groq key they ran on.</p>
        <AiKeyNotice />
      </section>
    );
  }
  if (data.status === "failed") {
    return (
      <section className="suggestion-panel" aria-label="Suggested solutions">
        <Heading />
        <p className="muted small">The AI could not suggest a resolution that keeps to the rules.</p>
      </section>
    );
  }

  const option = data.options[selected];
  const letter = LETTERS[selected];
  // One field for each placeholder, when the AI said what every one of them stands for.
  const slots = option && option.text.split(TBD).length - 1 === option.tbd_slots.length ? option.tbd_slots : [];
  const wording = option ? fillIn(option.text, values) : "";
  const missing = slots.filter((_, index) => !values[index]?.trim()).length;
  const current = finding.data?.requirements.find((r) => r.id === option?.target_requirement_id)?.body;
  const mayRespond = can("req.comment");
  const mayAccept = can("rcr.open") || can("req.propose");

  const open = (prefill: Prefill) => {
    if (prefill.kind === "post") {
      navigate(`${base}/requirements/new`, { state: { prefill } });
    } else {
      const resolves = prefill.issue_number ? `&resolves=${prefill.issue_number}` : "";
      navigate(`${base}/changes/new?requirement=${prefill.requirement_id}${resolves}`, { state: { prefill } });
    }
  };

  const respond = (action: FeedbackAction, extra: { final_text?: string } = {}) =>
    feedback.mutate(
      {
        suggestionId: data.id,
        action,
        option_index: action === "deferred" ? undefined : selected,
        ...extra,
      },
      {
        onSuccess: (result) => {
          if (result.prefill) open(result.prefill);
          else notify(action === "prefer" ? `Option ${LETTERS[selected]} marked as your preference` : "Recorded", "success");
        },
        onError: (error) => notify(error instanceof ApiError ? error.message : "Could not record it", "error"),
      },
    );

  return (
    <section className="suggestion-panel" aria-label="Suggested solutions">
      <Heading />
      {data.instruction && <p className="muted small">Regenerated with: “{data.instruction}”</p>}
      <p className="muted small">
        Pick one to see what it would change. Suggestions can be wrong, and nothing changes until people approve it.
      </p>
      <fieldset className="suggestion-options">
        <legend className="sr-only">Options</legend>
        {data.options.map((item, index) => {
          const backers = data.preferences.filter((p) => p.option_index === index);
          return (
            <label key={index} className="suggestion-option">
              <input type="radio" name={`option-${data.id}`} checked={selected === index} onChange={() => {
                setSelected(index);
                setEditing(null);
                setValues([]);
              }} />
              <strong>{LETTERS[index]}</strong>
              <span className="suggestion-text">
                <span>
                  <WithPlaceholders text={item.text} />
                </span>
                <span className="small muted">
                  <strong>Downside:</strong> {item.trade_off}
                </span>
                <span className="small muted">
                  {item.target ? `Rewrites ${item.target}` : "Records a link, changes no text"} · AI score{" "}
                  {Math.round(item.confidence * 100)}%
                </span>
                {backers.length > 0 && (
                  <span className="small preference-marks">
                    <Icon name="check" size={13} />
                    Preferred by {backers.map((p) => p.full_name).join(", ")}
                  </span>
                )}
              </span>
            </label>
          );
        })}
      </fieldset>

      {option && current && editing === null && (
        <BeforeAfter
          before={current}
          after={wording}
          beforeTitle={`${option.target ?? "The requirement"} now`}
          afterTitle={`With option ${letter}`}
          label={`What option ${letter} changes`}
          decorate={(text) => <WithPlaceholders text={text} />}
        />
      )}

      {editing !== null && (
        <label className="form-stack">
          Your wording
          <textarea rows={3} value={editing} onChange={(event) => setEditing(event.target.value)} />
        </label>
      )}

      {option && option.tbd_slots.length > 0 && editing === null && (
        mayRespond && mayAccept && slots.length > 0 ? (
          <fieldset className="suggestion-blanks">
            <legend>The AI left {slots.length === 1 ? "one value" : `${slots.length} values`} for you to decide</legend>
            {slots.map((slot, index) => (
              <label key={index}>
                {slot[0].toUpperCase() + slot.slice(1)}
                <input
                  value={values[index] ?? ""}
                  maxLength={120}
                  onChange={(event) => setValues(slots.map((_, i) => (i === index ? event.target.value : (values[i] ?? ""))))}
                />
              </label>
            ))}
          </fieldset>
        ) : (
          <p className="small">Still to decide: {option.tbd_slots.join(", ")}.</p>
        )
      )}

      {mayRespond && option && (
        <div className="suggestion-actions">
          {editing !== null ? (
            <div className="button-row">
              <Button
                variant="primary"
                disabled={!editing.trim()}
                loading={feedback.isPending}
                onClick={() => respond("accepted_edited", { final_text: editing })}
              >
                Use my wording
              </Button>
              <Button variant="ghost" onClick={() => setEditing(null)}>
                Cancel
              </Button>
            </div>
          ) : (
            <div className="button-row">
              {mayAccept && option.target_requirement_id && (
                <>
                  <Button
                    variant="primary"
                    loading={feedback.isPending}
                    onClick={() =>
                      wording === option.text ? respond("accepted") : respond("accepted_edited", { final_text: wording })
                    }
                  >
                    Use option {letter}
                  </Button>
                  <Button onClick={() => setEditing(wording)}>Edit the wording</Button>
                </>
              )}
              <Button variant="ghost" onClick={() => respond("prefer")}>
                I prefer {letter}
              </Button>
              <Button variant="ghost" onClick={() => respond("deferred")}>
                Decide later
              </Button>
            </div>
          )}
          {mayAccept && option.target_requirement_id && (
            <p className="muted small">
              {editing === null && missing > 0
                ? "Using it opens a change request. You can fill in the open value there too."
                : "Using it opens a change request that others review."}
            </p>
          )}
          <details className="suggestion-more">
            <summary>None of these fits</summary>
            <div className="reject-reasons" role="group" aria-label={`Reject option ${letter}`}>
              <span className="small">What is wrong with {letter}?</span>
              {REJECTIONS.map((reason) => (
                <Button key={reason.action} size="sm" onClick={() => respond(reason.action)}>
                  {reason.label}
                </Button>
              ))}
            </div>
            <form
              className="inline-form"
              onSubmit={(event) => {
                event.preventDefault();
                if (instruction.trim().length >= 3) regenerate.mutate(instruction.trim());
              }}
            >
              <label>
                Tell the AI what to keep in mind
                <input value={instruction} onChange={(event) => setInstruction(event.target.value)}
                       placeholder="keep 30 minutes for the web app" maxLength={500} />
              </label>
              <Button type="submit" loading={regenerate.isPending}>
                Suggest again
              </Button>
            </form>
          </details>
        </div>
      )}
      {data.my_outcome && <p className="muted small">Your response: {data.my_outcome.replace(/_/g, " ")}.</p>}
    </section>
  );
}
