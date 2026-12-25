import { useState } from "react";
import type { FormEvent } from "react";
import { ApiError } from "../../api/client";
import { Badge } from "../../components/Badge";
import { Button } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { useToast } from "../../components/Toast";
import { useProjects } from "../projects/api";
import {
  useCreateJoinCode,
  useJoinCodes,
  useRevokeJoinCode,
  useRoles,
  type CreatedJoinCode,
  type JoinCode,
  type JoinCodeInput,
} from "./api";
import { JoinRequestsTab } from "./JoinRequestsTab";

const STATUS_TEXT: Record<JoinCode["status"], string> = {
  active: "",
  revoked: "revoked",
  expired: "expired",
  exhausted: "used up",
};

export function joinLink(code: string, origin: string = window.location.origin): string {
  return `${origin}/join/${encodeURIComponent(code)}`;
}

const dateFormat = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short" });

/** Join codes tab of the Members board (US-25): create, show once, copy, list, revoke; the join
 *  requests panel sits beside it. Codes never offer Owner or Admin (the API refuses them too). */
export function JoinCodesTab({ workspaceId }: { workspaceId: string }) {
  const roles = useRoles(workspaceId);
  const projects = useProjects(workspaceId);
  const codes = useJoinCodes(workspaceId);
  const create = useCreateJoinCode(workspaceId);
  const revoke = useRevokeJoinCode(workspaceId);
  const notify = useToast();

  const grantable = (roles.data ?? []).filter((role) => role.grantable_by_join_code);
  const [form, setForm] = useState({
    projectId: "",
    roleId: "",
    days: 7 as JoinCodeInput["expires_in_days"],
    maxUses: "20",
    approval: false,
  });
  const [created, setCreated] = useState<CreatedJoinCode | null>(null);
  const [error, setError] = useState<string | null>(null);

  const roleId = form.roleId || grantable.find((role) => role.name === "Developer")?.id || "";
  const projectName = (id: string | null) =>
    id ? projects.data?.items.find((project) => project.id === id)?.name ?? "Project" : "Workspace";

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    const maxUses = form.maxUses.trim() ? Number(form.maxUses) : null;
    if (maxUses !== null && (!Number.isInteger(maxUses) || maxUses < 1)) {
      setError("Max uses must be a whole number of at least 1, or empty for no limit.");
      return;
    }
    try {
      setCreated(
        await create.mutateAsync({
          role_id: roleId,
          project_id: form.projectId || null,
          expires_in_days: form.days,
          max_uses: maxUses,
          requires_approval: form.approval,
        }),
      );
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Could not create the code.");
    }
  };

  const copy = async (text: string, what: string) => {
    try {
      await navigator.clipboard.writeText(text);
      notify(`${what} copied.`, "success");
    } catch {
      notify(`Could not copy. Select the ${what.toLowerCase()} and copy it by hand.`, "error");
    }
  };

  return (
    <div className="codes-layout">
      <section className="card new-code-form" aria-labelledby="new-code-title">
        <h2 id="new-code-title">
          New join code
        </h2>
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
        <form onSubmit={submit}>
          <div>
            <div className="field">
              <label htmlFor="code-access">Gives access to</label>
              <select
                id="code-access"
                className="select"
                value={form.projectId}
                onChange={(event) => setForm({ ...form, projectId: event.target.value })}
              >
                <option value="">Whole workspace</option>
                {projects.data?.items.map((project) => (
                  <option key={project.id} value={project.id}>
                    Project: {project.name}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="code-role">Role</label>
              <select
                id="code-role"
                className="select"
                value={roleId}
                onChange={(event) => setForm({ ...form, roleId: event.target.value })}
              >
                {grantable.map((role) => (
                  <option key={role.id} value={role.id}>
                    {role.name}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <p className="field-hint">
            Codes can never give Owner or Admin.
          </p>
          <fieldset className="field plain-fieldset">
            <legend>Expires after</legend>
            <div className="pill-group">
              {([1, 7, 30] as const).map((days) => (
                <label key={days} className="pill">
                  <input
                    type="radio"
                    name="code-days"
                    checked={form.days === days}
                    onChange={() => setForm({ ...form, days })}
                  />{" "}
                  {days} {days === 1 ? "day" : "days"}
                </label>
              ))}
            </div>
          </fieldset>
          <div className="field">
            <label htmlFor="code-max">Max uses</label>
            <input
              id="code-max"
              className="input"
              inputMode="numeric"
              value={form.maxUses}
              onChange={(event) => setForm({ ...form, maxUses: event.target.value })}
            />
            <span className="field-hint">Leave empty for no limit until it expires.</span>
          </div>
          <label className="checkbox field">
            <input
              type="checkbox"
              checked={form.approval}
              onChange={(event) => setForm({ ...form, approval: event.target.checked })}
            />
            Approve each person before they join
          </label>
          <Button type="submit" variant="primary" loading={create.isPending} disabled={!roleId}>
            Create code
          </Button>
        </form>

        {created && (
          <div className="new-code" role="status">
            <div className="mini-title">New code · shown only now</div>
            <p className="mono">
              {created.code}
            </p>
            <div className="button-row">
              <Button size="sm" onClick={() => copy(created.code, "Code")}>
                Copy code
              </Button>
              <Button size="sm" onClick={() => copy(joinLink(created.code), "Link")}>
                Copy link
              </Button>
            </div>
          </div>
        )}
      </section>

      <div className="codes-side">
        <JoinRequestsTab workspaceId={workspaceId} roles={grantable} />
        <section aria-label="Join codes">
          {codes.data && codes.data.length === 0 ? (
            <EmptyState icon="lock" title="No join codes yet.">Create one, then share the code or its link with the person joining.</EmptyState>
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">Code</th>
                    <th scope="col">Access</th>
                    <th scope="col">Role</th>
                    <th scope="col">Used</th>
                    <th scope="col">Expires</th>
                    <th scope="col">
                      <span className="visually-hidden">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {codes.data?.map((code) => (
                    <tr key={code.id}>
                      <td className="mono">…{code.code_hint}</td>
                      <td>{projectName(code.project_id)}</td>
                      <td>
                        {code.role.name}
                        {code.requires_approval && (
                          <>
                            {" "}
                            <Badge tone="info" icon="user">approval</Badge>
                          </>
                        )}
                      </td>
                      <td className="number">
                        {code.uses} / {code.max_uses ?? "∞"}
                      </td>
                      <td>
                        {code.status === "active"
                          ? dateFormat.format(new Date(code.expires_at))
                          : STATUS_TEXT[code.status]}
                      </td>
                      <td>
                        {code.status === "active" && (
                          <Button
                            size="sm"
                            onClick={() => revoke.mutate(code.id)}
                            aria-label={`Revoke code ending ${code.code_hint}`}
                          >
                            Revoke
                          </Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
