import { useId, useState, type FormEvent } from "react";
import { ApiError } from "../../api/client";
import { Badge } from "../../components/Badge";
import { Button } from "../../components/Button";
import { LoadError } from "../../components/LoadError";
import { Loading } from "../../components/Loading";
import { useToast } from "../../components/Toast";
import {
  EVENT_GROUPS,
  KINDS,
  USUAL_EVENTS,
  useAddAlert,
  useAlertMessages,
  useAlerts,
  useEditAlert,
  useNewSecret,
  useRemoveAlert,
  useResend,
  useTestAlert,
  type Alert,
  type AlertKind,
  type AlertMessage,
} from "./alerts";

const MESSAGE_STATES = {
  delivered: { tone: "approved", label: "Delivered", icon: "check" },
  pending: { tone: "proposed", label: "On its way", icon: "clock" },
  failed: { tone: "conflict", label: "Not delivered", icon: "warning" },
} as const;

function useProblem() {
  const notify = useToast();
  return (fallback: string) => (error: unknown) =>
    notify(error instanceof ApiError ? error.message : fallback, "error");
}

/** Alerts to other apps (FR-69, ADR-53): what happens here, told in a channel or to another tool. */
export function AlertsTab({ projectId }: { projectId: string }) {
  const alerts = useAlerts(projectId);
  const [adding, setAdding] = useState(false);
  const [secret, setSecret] = useState<{ name: string; value: string } | null>(null);
  return (
    <section aria-label="Alerts to other apps" className="form-stack">
      <p className="muted">
        Tell a Slack, Teams or Discord channel, or another app, when something happens in this project. A message names
        people, IDs and counts. It never contains the text of a requirement, and protected requirements are not named.
      </p>
      {secret && <SecretNote {...secret} onDone={() => setSecret(null)} />}
      {alerts.isPending && <Loading />}
      {alerts.isError && <LoadError query={alerts}>The alerts could not be loaded. Try again in a moment.</LoadError>}
      {alerts.data?.length === 0 && !adding && <p className="muted">No app gets alerts yet.</p>}
      {alerts.data && alerts.data.length > 0 && (
        <ul className="alert-list" aria-label="Apps that get alerts">
          {alerts.data.map((alert) => (
            <AlertRow
              key={alert.id}
              projectId={projectId}
              alert={alert}
              onSecret={(value) => setSecret({ name: alert.name, value })}
            />
          ))}
        </ul>
      )}
      {adding ? (
        <AddAlert
          projectId={projectId}
          onClose={(created) => {
            setAdding(false);
            if (created?.secret) setSecret({ name: created.name, value: created.secret });
          }}
        />
      ) : (
        alerts.data && (
          <div>
            <Button variant="primary" onClick={() => setAdding(true)}>
              Add an app
            </Button>
          </div>
        )
      )}
    </section>
  );
}

function SecretNote({ name, value, onDone }: { name: string; value: string; onDone: () => void }) {
  const notify = useToast();
  const id = useId();
  return (
    <div className="alert-note" role="status">
      <label htmlFor={id}>Signing secret of {name}</label>
      <input id={id} readOnly value={value} className="mono" onFocus={(event) => event.target.select()} />
      <p className="muted small">
        Copy it now, it is not shown again. Your app checks the <code>webhook-signature</code> header with it, as described
        by Standard Webhooks.
      </p>
      <Button
        size="sm"
        onClick={() =>
          navigator.clipboard
            .writeText(value)
            .then(() => notify("Copied", "success"))
            .catch(() => notify("Select the secret and copy it by hand", "error"))
        }
      >
        Copy
      </Button>{" "}
      <Button size="sm" variant="ghost" onClick={onDone}>
        I have copied it
      </Button>
    </div>
  );
}

function EventChoice({ value, onChange }: { value: string[]; onChange: (events: string[]) => void }) {
  return (
    <div className="event-choice">
      {EVENT_GROUPS.map((group) => (
        <fieldset key={group.title} className="plain-fieldset">
          <legend>{group.title}</legend>
          {group.events.map((event) => (
            <label key={event.id} className="checkbox">
              <input
                type="checkbox"
                checked={value.includes(event.id)}
                onChange={(change) =>
                  onChange(change.target.checked ? [...value, event.id] : value.filter((id) => id !== event.id))
                }
              />
              {event.label}
            </label>
          ))}
        </fieldset>
      ))}
      {value.length === 0 && <p role="alert">Choose at least one.</p>}
    </div>
  );
}

function AddAlert({
  projectId,
  onClose,
}: {
  projectId: string;
  onClose: (created?: { name: string; secret: string | null }) => void;
}) {
  const add = useAddAlert(projectId);
  const notify = useToast();
  const problem = useProblem();
  const [kind, setKind] = useState<AlertKind>("slack");
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [events, setEvents] = useState(USUAL_EVENTS);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (events.length === 0) return;
    add.mutate(
      { name, kind, url: url.trim(), events },
      {
        onSuccess: (created) => {
          notify(`${created.name} is set up. Send a test to see it arrive`, "success");
          onClose(created);
        },
        onError: problem("Could not add it"),
      },
    );
  }

  return (
    <form className="form-stack alert-panel" aria-label="Add an app" onSubmit={submit}>
      <label>
        App
        <select value={kind} onChange={(event) => setKind(event.target.value as AlertKind)}>
          {KINDS.map((item) => (
            <option key={item.id} value={item.id}>
              {item.label}
            </option>
          ))}
        </select>
      </label>
      <label>
        Name
        <input
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder="For example #requirements"
          maxLength={80}
          required
        />
      </label>
      <label>
        Address
        <input
          type="url"
          value={url}
          onChange={(event) => setUrl(event.target.value)}
          placeholder="https://"
          maxLength={2000}
          autoComplete="off"
          required
        />
        <span className="muted small">{KINDS.find((item) => item.id === kind)?.where}</span>
      </label>
      <EventChoice value={events} onChange={setEvents} />
      <div>
        <Button type="submit" variant="primary" loading={add.isPending} disabled={events.length === 0}>
          Add
        </Button>{" "}
        <Button onClick={() => onClose()}>Cancel</Button>
      </div>
    </form>
  );
}

function AlertRow({
  projectId,
  alert,
  onSecret,
}: {
  projectId: string;
  alert: Alert;
  onSecret: (secret: string) => void;
}) {
  const notify = useToast();
  const problem = useProblem();
  const edit = useEditAlert(projectId, alert.id);
  const remove = useRemoveAlert(projectId, alert.id);
  const test = useTestAlert(projectId, alert.id);
  const [open, setOpen] = useState<"edit" | "messages" | "remove" | null>(null);
  const toggle = (what: "edit" | "messages" | "remove") => setOpen((now) => (now === what ? null : what));
  const last = alert.last_delivery;

  return (
    <li className="alert-panel">
      <div className="alert-head">
        <h2>{alert.name}</h2>
        <Badge tone={alert.active ? "approved" : "neutral"} icon={alert.active ? "check" : null}>
          {alert.active ? "On" : "Off"}
        </Badge>
        <span className="muted small">
          {KINDS.find((item) => item.id === alert.kind)?.label} at {alert.host} ·{" "}
          {alert.events.length === 1 ? "1 kind of event" : `${alert.events.length} kinds of events`}
        </span>
      </div>
      {alert.paused_reason && <p role="alert">{alert.paused_reason}</p>}
      {last && (
        <p className="small">
          <MessageState message={last} /> {last.error} <span className="muted">{whenOf(last)}</span>
        </p>
      )}
      <div className="alert-actions">
        <Button
          size="sm"
          loading={test.isPending}
          aria-label={`Send a test to ${alert.name}`}
          onClick={() =>
            test.mutate(undefined, {
              onSuccess: (message) =>
                message.status === "delivered"
                  ? notify("The test arrived", "success")
                  : notify(message.error ?? "The test did not arrive", "error"),
              onError: problem("Could not send a test"),
            })
          }
        >
          Send a test
        </Button>
        <Button size="sm" aria-expanded={open === "messages"} onClick={() => toggle("messages")}>
          Messages
        </Button>
        <Button size="sm" aria-expanded={open === "edit"} onClick={() => toggle("edit")}>
          Edit
        </Button>
        <Button
          size="sm"
          loading={edit.isPending && open !== "edit"}
          onClick={() =>
            edit.mutate({ active: !alert.active }, { onError: problem("Could not change it") })
          }
        >
          {alert.active ? "Switch off" : "Switch on"}
        </Button>
        <Button size="sm" variant="ghost" aria-expanded={open === "remove"} onClick={() => toggle("remove")}>
          Remove
        </Button>
      </div>
      {open === "messages" && <Messages projectId={projectId} alert={alert} />}
      {open === "edit" && (
        <EditAlert projectId={projectId} alert={alert} onSecret={onSecret} onClose={() => setOpen(null)} />
      )}
      {open === "remove" && (
        <div className="alert-note">
          <p>{alert.name} will get no more alerts, and its messages are deleted.</p>
          <Button
            size="sm"
            variant="danger"
            loading={remove.isPending}
            onClick={() =>
              remove.mutate(undefined, {
                onSuccess: () => notify(`${alert.name} was removed`, "success"),
                onError: problem("Could not remove it"),
              })
            }
          >
            Remove {alert.name}
          </Button>{" "}
          <Button size="sm" variant="ghost" onClick={() => setOpen(null)}>
            Keep it
          </Button>
        </div>
      )}
    </li>
  );
}

function EditAlert({
  projectId,
  alert,
  onSecret,
  onClose,
}: {
  projectId: string;
  alert: Alert;
  onSecret: (secret: string) => void;
  onClose: () => void;
}) {
  const edit = useEditAlert(projectId, alert.id);
  const secret = useNewSecret(projectId, alert.id);
  const notify = useToast();
  const problem = useProblem();
  const [name, setName] = useState(alert.name);
  const [url, setUrl] = useState("");
  const [events, setEvents] = useState(alert.events);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (events.length === 0) return;
    edit.mutate(
      { name, events, ...(url.trim() ? { url: url.trim() } : {}) },
      {
        onSuccess: () => {
          notify("Saved", "success");
          onClose();
        },
        onError: problem("Could not save"),
      },
    );
  }

  return (
    <form className="form-stack" aria-label={`Edit ${alert.name}`} onSubmit={submit}>
      <label>
        Name
        <input value={name} onChange={(event) => setName(event.target.value)} maxLength={80} required />
      </label>
      <label>
        New address
        <input
          type="url"
          value={url}
          onChange={(event) => setUrl(event.target.value)}
          placeholder={`Leave empty to keep the one at ${alert.host}`}
          maxLength={2000}
          autoComplete="off"
        />
      </label>
      <EventChoice value={events} onChange={setEvents} />
      <div>
        <Button type="submit" variant="primary" loading={edit.isPending} disabled={events.length === 0}>
          Save
        </Button>{" "}
        {alert.kind === "json" && (
          <Button
            loading={secret.isPending}
            onClick={() =>
              secret.mutate(undefined, {
                onSuccess: (result) => onSecret(result.secret),
                onError: problem("Could not replace the secret"),
              })
            }
          >
            Replace the signing secret
          </Button>
        )}
      </div>
    </form>
  );
}

function Messages({ projectId, alert }: { projectId: string; alert: Alert }) {
  const messages = useAlertMessages(alert.id);
  const resend = useResend(projectId, alert.id);
  const problem = useProblem();
  if (messages.isPending) return <Loading />;
  if (messages.isError) return <LoadError query={messages}>The messages could not be loaded.</LoadError>;
  if (messages.data.length === 0) return <p className="muted">Nothing has been sent yet.</p>;
  return (
    <>
      <ul className="status-list" aria-label={`Messages to ${alert.name}`}>
        {messages.data.map((message) => (
          <li key={message.id}>
            <MessageState message={message} />
            <span>{message.title}</span>
            <span className="muted small">
              {message.error} {whenOf(message)}
            </span>
            {message.status !== "pending" && alert.active && (
              <Button
                size="sm"
                variant="ghost"
                loading={resend.isPending && resend.variables === message.id}
                aria-label={`Send again: ${message.title}`}
                onClick={() => resend.mutate(message.id, { onError: problem("Could not send it again") })}
              >
                Send again
              </Button>
            )}
          </li>
        ))}
      </ul>
      <p className="muted small">The latest 50. Messages are kept for 30 days.</p>
    </>
  );
}

function MessageState({ message }: { message: AlertMessage }) {
  const state = MESSAGE_STATES[message.status];
  return (
    <Badge tone={state.tone} icon={state.icon}>
      {message.status === "pending" && message.attempts > 0 ? "Trying again" : state.label}
    </Badge>
  );
}

function whenOf(message: AlertMessage): string {
  if (message.status === "pending" && message.attempts > 0 && message.next_attempt_at) {
    return `Next try ${new Date(message.next_attempt_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}`;
  }
  return new Date(message.finished_at ?? message.created_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}
