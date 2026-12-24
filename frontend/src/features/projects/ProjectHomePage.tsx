import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError } from "../../api/client";
import { useAuth } from "../../app/auth";
import { useProjectRealtime } from "../../app/socket";
import { usePermissions } from "../../app/usePermissions";
import { Badge } from "../../components/Badge";
import { Button } from "../../components/Button";
import { useToast } from "../../components/Toast";
import { Icon } from "../../components/Icon";
import { useArchiveDocument, useDocuments, useProject, useRetryDocument } from "./api";
import { AiKeyNotice } from "../auth/AiKeyNotice";
import { NeedsAttention } from "../dashboard/NeedsAttention";
import { UsagePanel } from "../usage/UsagePanel";
import { FirstSteps } from "./FirstSteps";
import { ProjectOverview } from "./ProjectOverview";
import { DocumentProgressList, UploadDialog } from "./UploadDialog";

const SHOWN_DOCS = 20;

/** Project home for Sprint 1: the project, its status, and its documents with live progress.
 *  The dashboard cards of the Home board arrive with US-13 (Sprint 5). */
export function ProjectHomePage() {
  const { workspaceId = "", projectId = "" } = useParams();
  useProjectRealtime(projectId);
  const { user } = useAuth();
  const project = useProject(projectId);
  const documents = useDocuments(projectId);
  const { can } = usePermissions({ projectId });
  const [uploading, setUploading] = useState(false);
  const [allDocs, setAllDocs] = useState(false);
  const archive = useArchiveDocument(projectId);
  const retry = useRetryDocument(projectId);
  const toast = useToast();

  if (project.isLoading) return <p className="page-state">Loading project…</p>;
  if (project.isError) {
    const isNotFound = project.error instanceof ApiError && project.error.status === 404;
    if (isNotFound) {
      return <p className="page-state">This project does not exist or you have no access.</p>;
    }
    return (
      <div className="page-state" role="alert">
        <h1>Could not load project</h1>
        <p className="field-error">
          {project.error instanceof Error ? project.error.message : "Failed to load project."}
        </p>
        <Button onClick={() => void project.refetch()}>Try again</Button>
      </div>
    );
  }
  if (!project.data) {
    return <p className="page-state">This project does not exist or you have no access.</p>;
  }
  const canUpload = can("doc.upload") || can("baseline.manage");
  const docs = documents.data?.items ?? [];

  return (
    <div className="page project-home">
      <div className="page-header welcome">
        <div>
          <h1>Hello, <em>{user?.full_name.split(" ")[0]}</em></h1>
          <p className="page-sub">
            {project.data.name}, context v{project.data.context_version}
          </p>
        </div>
        <div className="page-actions">
          {canUpload && (
            <Button onClick={() => setUploading(true)}>
              <Icon name="upload" />
              Upload SRS
            </Button>
          )}
          <Link className="btn btn-primary" to={`/w/${workspaceId}/p/${projectId}/requirements`}>
            View requirements
          </Link>
        </div>
      </div>

      {canUpload && <AiKeyNotice />}

      <ProjectOverview projectId={projectId} base={`/w/${workspaceId}/p/${projectId}`} />

      <div className="project-sections">
        <div className="project-tasks">
          <NeedsAttention projectId={projectId} base={`/w/${workspaceId}/p/${projectId}`} />
          {can("baseline.manage") && documents.data && (
            <FirstSteps
              key={projectId}
              projectId={projectId}
              contextConfirmed={project.data.status !== "setup"}
              hasDocuments={docs.length > 0}
              canInvite={can("joincode.manage")}
              onUpload={() => setUploading(true)}
            />
          )}
          <section className="analysis-summary">
            <h2 className="section-title">Project analysis</h2>
            <div className="status-line">
              {project.data.status === "active" ? (
                <>
                  <Badge tone="approved">Active</Badge>
                  <p>Analysis runs on every new or changed requirement.</p>
                </>
              ) : (
                <>
                  <Badge tone="proposed">Setup</Badge>
                  <p>Analysis waits until the project context is confirmed.</p>
                </>
              )}
            </div>
            <UsagePanel projectId={projectId} />
          </section>
        </div>
        <section aria-label="Documents">
          <h2 className="section-title">
            Documents
            {docs.length > 0 && <span className="count">{documents.data?.total}</span>}
          </h2>
          {documents.isLoading && <p role="status" className="muted">Loading documents…</p>}
          {documents.isError && (
            <div className="placeholder" role="alert">
              <p className="placeholder-title">Could not load documents</p>
              <Button onClick={() => void documents.refetch()}>Try again</Button>
            </div>
          )}
          {documents.data && docs.length === 0 ? (
            <div className="placeholder">
              <p className="placeholder-title">No documents yet</p>
              <p className="muted">
                {canUpload
                  ? "Upload an SRS and its requirements are extracted for review."
                  : "Requirements appear here once someone uploads an SRS."}
              </p>
            </div>
          ) : (
            <DocumentProgressList
              documents={allDocs ? docs : docs.slice(0, SHOWN_DOCS)}
              onRetry={
                canUpload
                  ? (doc) =>
                      retry.mutate(doc.document_id, {
                        onSuccess: () => toast(`${doc.filename} is being processed again.`, "success"),
                        onError: (error) =>
                          toast(error instanceof ApiError ? error.message : "It could not be started again.", "error"),
                      })
                  : undefined
              }
              onRemove={
                can("baseline.manage")
                  ? (doc) => {
                      if (!window.confirm(`Remove ${doc.filename}? Its requirements and baselines stay; only the file goes.`)) return;
                      archive.mutate(doc.document_id, {
                        onSuccess: () => toast(`${doc.filename} removed.`, "success"),
                        onError: (error) => toast(error instanceof ApiError ? error.message : "It could not be removed.", "error"),
                      });
                    }
                  : undefined
              }
            />
          )}
          {!allDocs && docs.length > SHOWN_DOCS && (
            <Button size="sm" onClick={() => setAllDocs(true)}>
              Show all {docs.length} documents
            </Button>
          )}
        </section>
      </div>
      <UploadDialog projectId={projectId} open={uploading} onClose={() => setUploading(false)} />
    </div>
  );
}
