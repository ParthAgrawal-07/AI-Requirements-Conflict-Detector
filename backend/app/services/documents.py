"""Document service (Role 5 — US-01 upload, US-03 status).

Routes stay thin; this module owns the transaction and the ordering rules. Documents belong to a
project (ADR-14); every query filters by ``project_id`` as well as being reached through
``require_permission`` (FR-38): a document in another project or workspace is indistinguishable
from one that doesn't exist. Requirement listing (US-04) lives here too.

Upload ordering, with cleanup until the upload is accepted:

1. stage the stream to a temp file (size-limited, hashed)      → discard on failure
2. validate the content, scan it for malware, check the quota    → discard on failure
3. insert the ``documents`` row, its processing job and the audit record (flush, no commit)
4. move the temp file to its final key
5. commit: the upload is accepted                                → delete file on failure
6. hand the job to the worker. If the queue is down the job stays pending and is sent as soon as
   it is back (``app.services.jobs``, ADR-39): an accepted upload is never lost or refused twice
"""

import logging
import uuid
from datetime import UTC, datetime
from typing import Any, BinaryIO

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError, PayloadTooLargeError
from app.models import (
    AuditAction,
    AuditLog,
    BackgroundJob,
    Document,
    DocumentStatus,
    ImportMode,
    Project,
    Requirement,
    User,
)
from app.services import jobs, malware
from app.services.storage import LocalFileStorage, StagedFile, UploadTooLargeError
from app.services.upload_validation import sanitize_filename, validate_upload
from app.webhooks import events as outside

logger = logging.getLogger(__name__)


def too_large_message(max_upload_size_mb: int) -> str:
    return f"File is too large. The maximum upload size is {max_upload_size_mb} MB."


def storage_key(document: Document, extension: str) -> str:
    return f"{document.workspace_id}/{document.id}{extension}"


def dispatch_processing(document_id: uuid.UUID) -> str:
    """Queue the extraction job and return the Celery task id.

    Imported lazily so importing this module (and the API routes) never requires a broker.
    Tests replace this function; nothing here should be called at import time.
    """
    from app.core.tasks import process_document_task

    return str(process_document_task.delay(str(document_id)).id)


def create_document_from_upload(
    db: Session,
    *,
    user: User,
    project: Project,
    filename: str | None,
    source: BinaryIO,
    storage: LocalFileStorage,
    max_upload_size_mb: int,
    import_mode: ImportMode = ImportMode.PROPOSALS,
    stakeholder_group: str | None = None,
) -> tuple[Document, uuid.UUID | None]:
    """Accept an upload into ``project``. Returns the document and an earlier identical one, if any.

    The caller has already checked the permission for ``import_mode`` (``baseline.manage`` for a
    baseline import, ``doc.upload`` for proposals). Extraction is allowed while the project is in
    Setup — the initial SRS is uploaded then; only *analysis* is gated (ContextGate).

    Raises ``BadRequestError`` (400), ``PayloadTooLargeError`` (413), or
    a storage or database error; on any error nothing is stored. Once the upload is committed it
    stands, even if the queue or the database fails right after.
    """
    safe_name = sanitize_filename(filename)

    staged = _stage(storage, source, max_upload_size_mb)
    try:
        detected_format = validate_upload(staged.path, safe_name)
        malware.scan(staged.path)
        _check_quota(db, project.workspace_id, staged.size_bytes)
        duplicate_of = find_duplicate(db, project.workspace_id, project.id, staged.sha256)
    except BaseException:
        storage.discard(staged)
        raise

    document = Document(
        workspace_id=project.workspace_id,
        project_id=project.id,
        import_mode=import_mode,
        stakeholder_group=stakeholder_group,
        uploaded_by=user.id,
        filename=safe_name,
        format=detected_format,
        size_bytes=staged.size_bytes,
        sha256=staged.sha256,
        storage_path="",  # needs the generated id; set right after the flush below
        status=DocumentStatus.QUEUED,
    )
    key: str | None = None
    try:
        db.add(document)
        db.flush()  # assigns document.id without ending the transaction
        key = storage_key(document, f".{detected_format.value}")
        document.storage_path = key
        job = jobs.enqueue(
            db,
            task=jobs.PROCESS_DOCUMENT,
            subject_id=document.id,
            project_id=project.id,
            requested_by=user.id,
        )
        _audit(db, AuditAction.DOCUMENT_UPLOADED, user, document, import_mode=import_mode.value)
        storage.commit(staged, key)
        db.commit()
    except BaseException:
        db.rollback()
        storage.discard(staged)
        if key is not None:
            storage.delete(key)
        raise

    _hand_over(db, document, job)
    return document, duplicate_of


def _check_quota(db: Session, workspace_id: uuid.UUID, size_bytes: int) -> None:
    """Refuse a file the workspace has no room for (ADR-42). Uploads of one workspace take turns
    here until they commit, so two at once cannot both take the last free megabyte."""
    db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"uploads:{workspace_id}"))))
    quota = get_settings().workspace_storage_quota_mb * 1024 * 1024
    if storage_used(db, workspace_id) + size_bytes > quota:
        raise PayloadTooLargeError(
            f"This workspace has used its {quota // (1024 * 1024)} MB of storage. "
            "Remove documents that are no longer needed, or ask an administrator for more.",
            code="storage_quota_exceeded",
        )


def storage_used(db: Session, workspace_id: uuid.UUID) -> int:
    """Bytes of the workspace's files that are still stored."""
    used = db.scalar(
        select(func.coalesce(func.sum(Document.size_bytes), 0)).where(
            Document.workspace_id == workspace_id,
            Document.archived_at.is_(None),
            Document.file_removed_at.is_(None),
        )
    )
    return int(used or 0)


def expire_files(db: Session, storage: LocalFileStorage, *, limit: int = 500) -> int:
    """Remove stored files past their project's retention period (NFR-14, ADR-42).

    Only the file goes: the document stays listed, and its requirements, findings and history stay
    (ADR-06). A file that could not be removed is tried again in the next round. The policy change
    is audited with the project's settings; ``file_removed_at`` says when it took effect."""
    due = db.scalars(
        select(Document)
        .join(Project, Project.id == Document.project_id)
        .where(
            Document.file_removed_at.is_(None),
            Document.archived_at.is_(None),
            Document.status.in_((DocumentStatus.DONE, DocumentStatus.FAILED)),
            Document.uploaded_at
            < func.now() - func.make_interval(0, 0, 0, Project.document_retention_days),
        )
        .order_by(Document.uploaded_at)
        .limit(limit)
        .with_for_update(of=Document, skip_locked=True)
    ).all()
    removed = 0
    for document in due:
        storage.delete(document.storage_path)
        if storage.exists(document.storage_path):
            continue
        document.file_removed_at = datetime.now(UTC)
        removed += 1
    db.commit()
    return removed


def _hand_over(db: Session, document: Document, job: BackgroundJob) -> None:
    """Send an accepted document to the worker now; a failure here only delays it."""

    def dispatch(_task: str, _args: list[str]) -> bool:
        try:
            document.task_id = dispatch_processing(document.id)
        except Exception:
            logger.warning("Queue unavailable: document %s waits", document.id, exc_info=True)
            return False
        return True

    try:
        jobs.deliver(db, job, dispatch=dispatch)
    except Exception:
        db.rollback()
        logger.exception("Could not record the delivery of document %s", document.id)


def retry_document(
    db: Session, *, user: User, project: Project, document: Document, storage: LocalFileStorage
) -> None:
    """Process a failed document again, from the file already stored. Audited."""
    if document.status is not DocumentStatus.FAILED:
        raise ConflictError("Only a failed SRS can be processed again", code="document_not_failed")
    if not storage.exists(document.storage_path):
        raise ConflictError(
            "The stored file is no longer available. Please upload the SRS again.",
            code="stored_file_missing",
        )
    requeue_document(db, document.id)
    job = jobs.enqueue(
        db,
        task=jobs.PROCESS_DOCUMENT,
        subject_id=document.id,
        project_id=project.id,
        requested_by=user.id,
    )
    _audit(db, AuditAction.DOCUMENT_RETRIED, user, document)
    db.commit()
    _hand_over(db, document, job)


def requeue_document(db: Session, document_id: uuid.UUID) -> None:
    """Put a failed document back in the queue, in the caller's transaction."""
    document = db.get(Document, document_id, with_for_update=True, populate_existing=True)
    if document is not None and document.status is DocumentStatus.FAILED:
        document.status = DocumentStatus.QUEUED
        document.progress_percent = 0
        document.error_message = None


def abandon_document(db: Session, document_id: uuid.UUID, reason: str) -> None:
    """Its job gave up: the document has failed, whatever a worker left it as. No commit."""
    document = db.get(Document, document_id, with_for_update=True, populate_existing=True)
    if document is None or document.status in (DocumentStatus.DONE, DocumentStatus.FAILED):
        return
    document.status = DocumentStatus.FAILED
    document.processing_token = document.processing_lease_until = None
    document.progress_percent = 0
    document.error_message = f"[processing] {reason} You can try again."
    outside.document_failed(db, document)


def _audit(
    db: Session, action: AuditAction, user: User, document: Document, **details: str
) -> None:
    """Identifiers only, never a file name or requirement text (CR-04)."""
    db.add(
        AuditLog(
            workspace_id=document.workspace_id,
            actor_id=user.id,
            action=action,
            details={
                "document_id": str(document.id),
                "project_id": str(document.project_id),
                **details,
            },
        )
    )


def _stage(storage: LocalFileStorage, source: BinaryIO, max_upload_size_mb: int) -> StagedFile:
    try:
        return storage.stage(source, max_bytes=max_upload_size_mb * 1024 * 1024)
    except UploadTooLargeError:
        raise PayloadTooLargeError(too_large_message(max_upload_size_mb)) from None


def find_duplicate(
    db: Session, workspace_id: uuid.UUID, project_id: uuid.UUID, sha256: str
) -> uuid.UUID | None:
    """The oldest earlier document in the project with identical content that did not fail.

    ``workspace_id`` is redundant for correctness (a project has one workspace) but lets
    PostgreSQL use ``ix_documents_workspace_id_sha256`` instead of scanning the project.
    """
    return db.scalar(
        select(Document.id)
        .where(
            Document.workspace_id == workspace_id,
            Document.project_id == project_id,
            Document.sha256 == sha256,
            Document.status != DocumentStatus.FAILED,
            Document.archived_at.is_(None),
        )
        .order_by(Document.uploaded_at, Document.id)
        .limit(1)
    )


# ── reads ────────────────────────────────────────────────────────────────────
def _requirement_count() -> Select[Any]:
    return (
        select(func.count(Requirement.id))
        .where(Requirement.document_id == Document.id)
        .correlate(Document)
    )


def get_document(
    db: Session, project_id: uuid.UUID, document_id: uuid.UUID
) -> tuple[Document, int] | None:
    row = db.execute(
        select(Document, _requirement_count().scalar_subquery()).where(
            Document.id == document_id,
            Document.project_id == project_id,
            Document.archived_at.is_(None),
        )
    ).first()
    return None if row is None else (row[0], int(row[1]))


def list_documents(
    db: Session,
    project_id: uuid.UUID,
    *,
    status: DocumentStatus | None,
    limit: int,
    offset: int,
) -> tuple[list[tuple[Document, int]], int]:
    conditions = [Document.project_id == project_id, Document.archived_at.is_(None)]
    if status is not None:
        conditions.append(Document.status == status)

    total = db.scalar(select(func.count(Document.id)).where(*conditions)) or 0
    rows = db.execute(
        select(Document, _requirement_count().scalar_subquery())
        .where(*conditions)
        # id as a tiebreaker keeps pagination stable when timestamps collide
        .order_by(Document.uploaded_at.desc(), Document.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return [(row[0], int(row[1])) for row in rows], total


def archive_document(
    db: Session, *, user: User, project: Project, document: Document, storage: LocalFileStorage
) -> None:
    """Remove an uploaded SRS from the project's list once a newer one replaced it.

    The stored file goes; the requirements it produced, their findings and any baseline stay, so
    nothing a person approved is lost (ADR-06, DR-04). A document still being processed cannot be
    removed. Audited with identifiers only.
    """
    if document.status in (DocumentStatus.QUEUED, DocumentStatus.PROCESSING):
        raise ConflictError("Wait until the SRS has finished processing", code="still_processing")
    document.archived_at = datetime.now(UTC)
    document.archived_by = user.id
    _audit(db, AuditAction.DOCUMENT_ARCHIVED, user, document)
    db.commit()
    storage.delete(document.storage_path)
