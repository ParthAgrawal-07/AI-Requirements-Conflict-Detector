import { useId, useState, type FormEvent, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch } from "../../api/client";
import { useAuth } from "../../app/auth";
import { Button } from "../../components/Button";
import { Loading } from "../../components/Loading";
import { useToast } from "../../components/Toast";
import { Field } from "../auth/Field";
import { forgetLastProject, useProject, useWorkspaces } from "../projects/api";

// API by Parth (ADR-76): the server asks for the name or the password again, whatever this form does.

interface DeleteFormProps {
  /** What goes, as in "Delete this project". */
  what: string;
  /** The name to type; without one, the form asks for the password. */
  name?: string;
  children: ReactNode;
  send: (typed: string) => Promise<void>;
  onDone: () => void;
}

/** One button first, then what goes for good, and the name or the password to go on. */
function DeleteForm({ what, name, children, send, onDone }: DeleteFormProps) {
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const id = useId();
  const mutation = useMutation({ mutationFn: send, onSuccess: onDone });
  if (!open) return <Button variant="danger" onClick={() => setOpen(true)}>{what}</Button>;
  return (
    <form
      aria-label={what}
      className="form-stack"
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        mutation.mutate(typed);
      }}
    >
      {children}
      {mutation.isError && (
        <p className="form-error" role="alert">
          {mutation.error instanceof ApiError ? mutation.error.message : "That did not work. Try again."}
        </p>
      )}
      <Field id={id} label={name === undefined ? "Your password" : `Type “${name}” to go on`}>
        <input
          id={id}
          className="input"
          type={name === undefined ? "password" : "text"}
          autoComplete={name === undefined ? "current-password" : "off"}
          spellCheck={false}
          autoFocus
          required
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
        />
      </Field>
      <div className="button-row">
        <Button
          type="submit"
          variant="danger"
          loading={mutation.isPending}
          disabled={name === undefined ? typed === "" : typed.trim() !== name.trim()}
        >
          Delete for good
        </Button>
        <Button
          variant="ghost"
          onClick={() => {
            setOpen(false);
            setTyped("");
            mutation.reset();
          }}
        >
          Cancel
        </Button>
      </div>
    </form>
  );
}

/** Project settings, for an Owner of the workspace. */
export function DeleteProject({ workspaceId, projectId }: { workspaceId: string; projectId: string }) {
  const project = useProject(projectId);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const notify = useToast();
  if (!project.data) return <Loading />;
  const { name } = project.data;
  return (
    <section aria-label="Delete the project" className="form-stack">
      <p className="muted">
        For a project nobody needs any more. To keep a copy, download its reports first.
      </p>
      <DeleteForm
        what="Delete this project"
        name={name}
        send={(typed) => apiFetch<void>(`/projects/${projectId}/delete`, { method: "POST", json: { name: typed } })}
        onDone={() => {
          forgetLastProject();
          navigate(`/w/${workspaceId}`, { replace: true });
          void queryClient.invalidateQueries({ queryKey: ["projects", workspaceId] });
          notify(`${name} is deleted`, "success");
        }}
      >
        <p>
          <strong>This cannot be undone.</strong> The requirements, uploaded files, findings, discussions, change
          requests, baselines and documents of this project go for everybody. The audit trail keeps who deleted it.
        </p>
      </DeleteForm>
    </section>
  );
}

/** Under the projects of a workspace, for an Owner. */
export function DeleteWorkspace({ workspaceId }: { workspaceId: string }) {
  const name = useWorkspaces().data?.find((item) => item.id === workspaceId)?.name;
  const { refreshUser } = useAuth();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const notify = useToast();
  if (name === undefined) return <Loading />;
  return (
    <DeleteForm
      what="Delete this workspace"
      name={name}
      send={(typed) => apiFetch<void>(`/workspaces/${workspaceId}/delete`, { method: "POST", json: { name: typed } })}
      onDone={() => {
        forgetLastProject();
        navigate("/account", { replace: true });
        void queryClient.invalidateQueries({ queryKey: ["workspaces"] });
        void refreshUser().catch(() => undefined);
        notify(`${name} is deleted`, "success");
      }}
    >
      <p>
        <strong>This cannot be undone.</strong> Every project in it goes, with all requirements, files and discussions,
        and everybody loses their access. The accounts of its members stay.
      </p>
    </DeleteForm>
  );
}

/** Your account: delete it yourself (NFR-14). */
export function DeleteAccountCard() {
  const { logout } = useAuth();
  const navigate = useNavigate();
  const notify = useToast();
  return (
    <section aria-labelledby="delete-account-title" className="card">
      <h2 id="delete-account-title">Delete your account</h2>
      <p className="muted">
        Your name, e-mail address, password, Groq key and sign-ins are removed, and you leave your workspaces.
      </p>
      <DeleteForm
        what="Delete my account"
        send={(password) => apiFetch<void>("/me/delete-account", { method: "POST", json: { password } })}
        onDone={() => {
          forgetLastProject();
          logout();
          navigate("/login", { replace: true });
          notify("Your account is deleted", "success");
        }}
      >
        <p>
          <strong>This cannot be undone.</strong> What you wrote in a team’s workspace belongs to the team and stays
          there, as the work of “Deleted user”. Where you are the only Owner, first make somebody else Owner or delete
          the workspace.
        </p>
      </DeleteForm>
    </section>
  );
}
