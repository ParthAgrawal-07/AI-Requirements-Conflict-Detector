import { Link, useParams } from "react-router-dom";
import { Icon } from "../../components/Icon";
import { useAuth } from "../../app/auth";
import { usePermissions } from "../../app/usePermissions";

/** "New project" / "New workspace" on the workspace page (US-24), shown only to those allowed. */
export function WorkspaceActions() {
  const { workspaceId = "" } = useParams();
  const { user } = useAuth();
  const { can } = usePermissions({ workspaceId });
  return (
    <div className="page-actions">
      {user?.platform_role === "platform_admin" && (
        <Link className="btn" to="/workspaces/new">
          New workspace
        </Link>
      )}
      {can("project.manage") && (
        <Link className="btn btn-primary" to={`/w/${workspaceId}/projects/new`}>
          <Icon name="plus" /> New project
        </Link>
      )}
    </div>
  );
}
