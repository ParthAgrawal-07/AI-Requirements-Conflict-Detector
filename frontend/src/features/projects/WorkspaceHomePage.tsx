import { useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { EmptyState } from "../../components/EmptyState";
import { Icon } from "../../components/Icon";
import { Button } from "../../components/Button";
import { Badge } from "../../components/Badge";
import { Loading } from "../../components/Loading";
import { usePermissions } from "../../app/usePermissions";
import { DeleteWorkspace } from "../setup/DeleteForGood";
import { useWorkspaceDashboard, type WorkspaceRow } from "../dashboard/api";
import { SampleProjectButton } from "../setup/SampleProject";
import { useProjects, useWorkspaces } from "./api";

const FILTER_FROM = 10;

/** A workspace's projects. "New project" and the setup wizard come from features/setup. */
export function WorkspaceHomePage({ actions }: { actions?: ReactNode }) {
  const { workspaceId = "" } = useParams();
  const workspaces = useWorkspaces();
  const projects = useProjects(workspaceId);
  const { can } = usePermissions({ workspaceId });
  const [find, setFind] = useState("");
  const needle = find.trim().toLowerCase();
  const matches = (projects.data?.items ?? []).filter((project) =>
    `${project.name} ${project.description ?? ""}`.toLowerCase().includes(needle),
  );
  const workspace = workspaces.data?.find((item) => item.id === workspaceId);
  const count = projects.data?.total;
  // Headline numbers per project; the list still works (without them) if this fails.
  const dashboard = useWorkspaceDashboard(workspaceId);
  const stats = new Map((dashboard.data?.projects ?? []).map((row) => [row.project_id, row]));

  return (
    <div className="page workspace-home">
      <div className="page-header home-head">
        <div>
          <h1>{workspace?.name ?? "Workspace"}</h1>
          <p className="page-sub">
            {count !== undefined && `${count} ${count === 1 ? "project" : "projects"}`}
            {workspace && `, you are ${workspace.role.name}`}
          </p>
        </div>
        {actions}
      </div>
      <div className="project-list-header">
        <h2 className="section-title">Projects</h2>
        {projects.data && projects.data.items.length > FILTER_FROM && (
          <label className="search">
            <Icon name="search" />
            <input
              className="input"
              type="search"
              aria-label="Find a project"
              placeholder="Find a project…"
              value={find}
              onChange={(event) => setFind(event.target.value)}
            />
          </label>
        )}
      </div>
      {projects.isLoading && <Loading label="Loading projects…" />}
      {projects.isError && (
        <div className="placeholder" role="alert">
          <p className="placeholder-title">Could not load projects</p>
          <Button onClick={() => void projects.refetch()}>Try again</Button>
        </div>
      )}
      {projects.data?.items.length === 0 && (
        <EmptyState icon="projects" title="No projects yet" action={<SampleProjectButton workspaceId={workspaceId} />}>
          Projects you create or are added to appear here.
        </EmptyState>
      )}
      {projects.data && projects.data.items.length > 0 && matches.length === 0 && (
        <p className="muted">No project matches “{find.trim()}”.</p>
      )}
      {matches.length > 0 && (
        <ul className="project-list">
          {matches.map((project) => (
            <li key={project.id} className="project-row">
              <span className="project-glyph" aria-hidden="true">
                {project.name.trim().charAt(0).toUpperCase()}
              </span>
              <div className="project-main">
                <Link className="project-link" to={`/w/${workspaceId}/p/${project.id}`}>
                  {project.name}
                </Link>
                {project.description && <p className="project-desc">{project.description}</p>}
              </div>
              <ProjectStats row={stats.get(project.id)} />
              {project.status === "setup" ? (
                <Badge tone="proposed">Setup</Badge>
              ) : (
                <Badge tone="approved">Active</Badge>
              )}
              <Icon name="next" />
            </li>
          ))}
        </ul>
      )}
      {can("workspace.manage") && (
        <section aria-label="Delete the workspace" className="workspace-delete">
          <DeleteWorkspace workspaceId={workspaceId} />
        </section>
      )}
    </div>
  );
}

function ProjectStats({ row }: { row?: WorkspaceRow }) {
  if (!row) return null;
  return (
    <dl className="project-stats">
      <div>
        <dt>Requirements</dt>
        <dd>{row.requirements}</dd>
      </div>
      <div data-tone={row.open_findings > 0 ? "conflict" : undefined}>
        <dt>Open findings</dt>
        <dd>{row.open_findings}</dd>
      </div>
      <div>
        <dt>Open issues</dt>
        <dd>{row.open_issues}</dd>
      </div>
    </dl>
  );
}
