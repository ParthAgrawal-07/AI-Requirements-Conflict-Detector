import { useEffect, useRef, useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useLocation } from "react-router-dom";
import { ApiError, apiFetch } from "../../api/client";
import { Button } from "../../components/Button";
import { LoadError } from "../../components/LoadError";
import { useToast } from "../../components/Toast";
import { Field } from "./Field";
import { clock, GROQ_KEY, useGroqKey, type GroqKey } from "./groqKey";

const PATH = "/me/groq-key";
const day = (iso: string) => new Date(iso).toLocaleDateString();
const problem = (error: Error) =>
  error instanceof ApiError
    ? (error.fieldErrors.key?.replace("Value error, ", "") ?? error.message)
    : "That did not work. Try again.";

/** Your own Groq key in the account (ADR-57): add, test, replace and remove it. */
export function GroqKeyCard() {
  const key = useGroqKey();
  const queryClient = useQueryClient();
  const notify = useToast();
  const [step, setStep] = useState<"overview" | "enter" | "remove">("overview");
  const title = useRef<HTMLHeadingElement>(null);
  const linkedHere = useLocation().hash === "#groq-key";
  const loaded = key.data !== undefined;
  useEffect(() => {
    if (linkedHere && loaded) title.current?.focus(); // focusing scrolls to it as well
  }, [linkedHere, loaded]);

  const show = (now: GroqKey) => {
    queryClient.setQueryData(GROQ_KEY, now);
    setStep("overview");
  };
  const test = useMutation({
    mutationFn: () => apiFetch<GroqKey>(`${PATH}/test`, { method: "POST" }),
    onSuccess: (now) => {
      show(now);
      if (now.state === "ready") notify("Your Groq key works", "success");
    },
  });
  const remove = useMutation({
    mutationFn: () => apiFetch<void>(PATH, { method: "DELETE" }),
    onSuccess: () => {
      notify("Your Groq key is removed", "success");
      setStep("overview");
      return queryClient.invalidateQueries({ queryKey: GROQ_KEY });
    },
  });
  const failed = test.error ?? remove.error;
  const data = key.data;

  return (
    <section id="groq-key" aria-labelledby="groq-key-title" className="card groq-key">
      <h2 id="groq-key-title" ref={title} tabIndex={-1}>Groq key for AI features</h2>
      {key.isError && <LoadError query={key} className="form-error">Could not load this setting.</LoadError>}
      {data && step === "enter" && (
        <KeyForm replacing={data.state !== "missing"} onCancel={() => setStep("overview")}
          onSaved={(now) => {
            test.reset();
            show(now);
            notify("Your Groq key works and is saved", "success");
          }} />
      )}
      {data && step === "remove" && (
        <>
          <p>AI features stop for the work you start, also for work that is still running. What the AI has found so far stays.</p>
          <div className="button-row">
            <Button variant="danger" loading={remove.isPending} onClick={() => remove.mutate()}>Remove key</Button>
            <Button variant="ghost" onClick={() => setStep("overview")}>Cancel</Button>
          </div>
        </>
      )}
      {data && step === "overview" && data.state === "missing" && (
        <>
          <p>
            AI features are off for you. They run on your own Groq account: finding conflicts in what you upload or
            change, suggestions, questions, wording and summaries. Everything else works without a key.
          </p>
          <Button onClick={() => setStep("enter")}>Add your Groq key</Button>
        </>
      )}
      {data && step === "overview" && data.state !== "missing" && (
        <>
          <p className={data.state === "ready" ? undefined : "form-error"}>
            {data.message}
            {data.limited_until && ` Groq takes calls again at ${clock(data.limited_until)}.`}
          </p>
          <p className="muted">
            {data.added_at && `Added ${day(data.added_at)}. `}
            {data.last_used_at ? `Last used ${day(data.last_used_at)}.` : "Not used yet."}
          </p>
          <div className="button-row">
            {data.state !== "unreadable" && (
              <Button loading={test.isPending} onClick={() => test.mutate()}>Test key</Button>
            )}
            <Button onClick={() => setStep("enter")}>Replace</Button>
            <Button variant="ghost" onClick={() => setStep("remove")}>Remove</Button>
          </div>
        </>
      )}
      {failed && step !== "enter" && <p className="form-error" role="alert">{problem(failed)}</p>}
    </section>
  );
}

function KeyForm({ replacing, onSaved, onCancel }: { replacing: boolean; onSaved: (now: GroqKey) => void; onCancel: () => void }) {
  const [value, setValue] = useState("");
  const save = useMutation({
    mutationFn: (key: string) => apiFetch<GroqKey>(PATH, { method: "PUT", json: { key } }),
    gcTime: 0, // the key does not stay behind in the page's memory
    onSuccess: onSaved,
  });
  return (
    <form
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        save.mutate(value.trim());
      }}
    >
      <p>
        Create a key at{" "}
        <a href="https://console.groq.com/keys" target="_blank" rel="noreferrer">console.groq.com/keys</a> and paste it
        here. {replacing && "The key you have now is used until the new one is saved."}
      </p>
      {save.isError && <p className="form-error" role="alert">{problem(save.error)}</p>}
      <Field id="groq-key-value" label="Groq key" hint="Checked with Groq, then stored encrypted. Nobody can see it again, you included.">
        <input id="groq-key-value" className="input" type="password" autoComplete="off" spellCheck={false} autoFocus required
          minLength={20} maxLength={200} value={value} onChange={(event) => setValue(event.target.value)} />
      </Field>
      <p className="muted">
        The requirement text the AI works on is then sent to Groq from your account. Groq limits how much an account may
        use per minute and per day, so a long document can take a while or run out for the day.
      </p>
      <div className="button-row">
        <Button type="submit" variant="primary" loading={save.isPending}>Save key</Button>
        <Button variant="ghost" onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}
