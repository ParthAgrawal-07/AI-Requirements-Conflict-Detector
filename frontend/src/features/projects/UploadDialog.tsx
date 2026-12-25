import { useState } from "react";
import type { FormEvent } from "react";
import { ApiError } from "../../api/client";
import type { DocumentRead, ImportMode } from "../../api/types";
import { usePermissions } from "../../app/usePermissions";
import { Button } from "../../components/Button";
import { Drawer } from "../../components/Drawer";
import { Icon } from "../../components/Icon";
import { useToast } from "../../components/Toast";
import { AiKeyNotice } from "../auth/AiKeyNotice";
import { useUploadDocument } from "./api";

const ACCEPT = ".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document";

export interface UploadDialogProps {
  projectId: string;
  open: boolean;
  onClose: () => void;
}

/** Upload an SRS (US-01). Baseline import is offered only to members with baseline.manage;
 *  the server checks it again. Progress then shows in DocumentProgressList. */
export function UploadDialog({ projectId, open, onClose }: UploadDialogProps) {
  const { can } = usePermissions({ projectId });
  const upload = useUploadDocument(projectId);
  const notify = useToast();
  const [file, setFile] = useState<File | null>(null);
  const canPropose = can("doc.upload");
  const canBaseline = can("baseline.manage");
  const [choice, setChoice] = useState<ImportMode | null>(null);
  const importMode = choice ?? (canPropose ? "proposals" : "baseline");
  const allowed = importMode === "baseline" ? canBaseline : canPropose;
  const [group, setGroup] = useState("");
  const [error, setError] = useState<string | null>(null);

  const close = () => {
    setFile(null);
    setError(null);
    setChoice(null);
    setGroup("");
    onClose();
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!file) {
      setError("Choose a PDF or Word file first.");
      return;
    }
    if (!allowed || upload.isPending) return;
    if (file.size === 0) {
      setError("This file is empty. Choose a PDF or Word file with content.");
      return;
    }
    setError(null);
    try {
      const document = await upload.mutateAsync({ file, importMode, stakeholderGroup: group });
      notify(
        document.duplicate_of
          ? `${document.filename} uploaded. The same file was uploaded before.`
          : `${document.filename} uploaded. Extracting requirements…`,
        "success",
      );
      close();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Upload failed. Try again.");
    }
  };

  return (
    <Drawer
      open={open}
      title="Upload SRS"
      onClose={close}
      footer={
        <>
          <Button onClick={close}>Cancel</Button>
          <Button variant="primary" type="submit" form="upload-form" disabled={!allowed} loading={upload.isPending}>
            Upload
          </Button>
        </>
      }
    >
      <AiKeyNotice>Until then you can still upload: the requirements are extracted, and checked without AI.</AiKeyNotice>
      <form id="upload-form" onSubmit={submit}>
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
        <div className="field">
          <label htmlFor="upload-file">Document</label>
          <input
            id="upload-file"
            type="file"
            accept={ACCEPT}
            aria-describedby="upload-hint"
            disabled={upload.isPending}
            onChange={(event) => {
              setFile(event.target.files?.[0] ?? null);
              setError(null);
            }}
          />
          <span id="upload-hint" className="field-hint">PDF or Word (.docx), up to 25 MB.</span>
        </div>
        <fieldset className="field plain-fieldset" disabled={upload.isPending}>
          <legend>Import as</legend>
          <div className="choice-group">
            {canPropose && (
              <label className="choice">
                <input
                  type="radio"
                  name="import-mode"
                  value="proposals"
                  checked={importMode === "proposals"}
                  onChange={() => setChoice("proposals")}
                />
                <span>Proposals — requirements start as Proposed and are reviewed</span>
              </label>
            )}
            {canBaseline && (
              <label className="choice">
                <input
                  type="radio"
                  name="import-mode"
                  value="baseline"
                  checked={importMode === "baseline"}
                  onChange={() => setChoice("baseline")}
                />
                <span>Baseline — requirements are already agreed (Approved)</span>
              </label>
            )}
          </div>
        </fieldset>
        <div className="field">
          <label htmlFor="upload-group">Stakeholder group (optional)</label>
          <input
            id="upload-group"
            className="input"
            maxLength={120}
            disabled={upload.isPending}
            value={group}
            onChange={(event) => setGroup(event.target.value)}
          />
        </div>
      </form>
    </Drawer>
  );
}

const STATUS_LABEL: Record<DocumentRead["status"], string> = {
  queued: "Queued",
  processing: "Processing",
  done: "Complete",
  failed: "Failed",
};

/** Live progress of the project's uploads (US-03): status, percentage, and the failed stage. */
export function DocumentProgressList({
  documents,
  onRemove,
  onRetry,
}: {
  documents: DocumentRead[];
  /** Given to people who may remove an SRS; offered once it has finished processing. */
  onRemove?: (document: DocumentRead) => void;
  /** Given to people who may upload; offered once processing has failed. */
  onRetry?: (document: DocumentRead) => void;
}) {
  if (documents.length === 0) return null;
  return (
    <ul className="doc-list">
      {documents.map((doc) => (
        <li key={doc.document_id} className="doc-row" data-status={doc.status}>
          <span className="doc-icon">
            <Icon name="file" />
          </span>
          <div>
            <strong className="doc-name">{doc.filename}</strong>
            {(doc.status === "queued" || doc.status === "processing") && (
              <div
                className="progress"
                role="progressbar"
                aria-label={`${doc.filename} progress`}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={doc.progress_percent}
              >
                <span style={{ width: `${doc.progress_percent}%` }} />
              </div>
            )}
            {doc.status === "failed" && doc.error_message && (
              <p className="field-error">{doc.error_message}</p>
            )}
          </div>
          <span className="doc-status">
            {STATUS_LABEL[doc.status]}
            {doc.status === "done" ? `, ${doc.requirement_count} requirements` : ""}
            {onRetry && doc.status === "failed" && (
              <>
                {" "}
                <Button size="sm" aria-label={`Try ${doc.filename} again`} onClick={() => onRetry(doc)}>
                  Try again
                </Button>
              </>
            )}
            {onRemove && (doc.status === "done" || doc.status === "failed") && (
              <>
                {" "}
                <Button size="sm" variant="danger" onClick={() => onRemove(doc)}>
                  Remove
                </Button>
              </>
            )}
          </span>
        </li>
      ))}
    </ul>
  );
}
