"""Scan, quota, upload rate and retention of uploaded files (Parth — NFR-14, ADR-42)."""

import io
import os
import socket
import threading
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import PayloadTooLargeError
from app.models import Document, DocumentStatus, Project, User, Workspace
from app.services import malware
from app.services.documents import create_document_from_upload, expire_files, storage_used
from app.services.malware import MalwareFoundError, ScannerUnavailableError
from app.services.storage import LocalFileStorage
from tests.factories import make_docx

MakeDoc = Callable[..., Document]


class FakeClamd:
    """Speaks just enough of clamd's INSTREAM protocol to answer one connection after another."""

    def __init__(self, verdict: bytes) -> None:
        self.verdict, self.received = verdict, b""
        self._server = socket.create_server(("127.0.0.1", 0))
        self.port = self._server.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                connection, _ = self._server.accept()
            except OSError:
                return
            with connection, connection.makefile("rb") as stream:
                assert stream.read(10) == b"zINSTREAM\0"
                while size := int.from_bytes(stream.read(4), "big"):
                    self.received += stream.read(size)
                connection.sendall(self.verdict + b"\0")

    def close(self) -> None:
        self._server.close()


@pytest.fixture
def clamd(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[bytes], FakeClamd]]:
    started: list[FakeClamd] = []

    def start(verdict: bytes) -> FakeClamd:
        started.append(FakeClamd(verdict))
        monkeypatch.setattr(get_settings(), "clamav_host", "127.0.0.1")
        monkeypatch.setattr(get_settings(), "clamav_port", started[-1].port)
        return started[-1]

    yield start
    for server in started:
        server.close()


@pytest.mark.unit
class TestScan:
    @pytest.fixture
    def file(self, tmp_path: Path) -> Path:
        path = tmp_path / "f"
        path.write_bytes(os.urandom(200_000))
        return path

    def test_off_by_default(self, file: Path) -> None:
        malware.scan(file)

    def test_the_whole_file_is_sent_and_a_clean_one_passes(
        self, file: Path, clamd: Callable[[bytes], FakeClamd]
    ) -> None:
        server = clamd(b"stream: OK")
        malware.scan(file)
        assert server.received == file.read_bytes()

    def test_an_infected_file_is_refused(
        self, file: Path, clamd: Callable[[bytes], FakeClamd]
    ) -> None:
        clamd(b"stream: Win.Test.EICAR_HDB-1 FOUND")
        with pytest.raises(MalwareFoundError) as caught:
            malware.scan(file)
        assert "EICAR" not in caught.value.message

    def test_no_verdict_is_not_a_pass(
        self, file: Path, clamd: Callable[[bytes], FakeClamd]
    ) -> None:
        clamd(b"INSTREAM size limit exceeded. ERROR")
        with pytest.raises(ScannerUnavailableError):
            malware.scan(file)

    def test_a_scanner_that_is_gone_stops_uploads(
        self, file: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(get_settings(), "clamav_host", "127.0.0.1")
        monkeypatch.setattr(get_settings(), "clamav_port", 1)
        with pytest.raises(ScannerUnavailableError):
            malware.scan(file)


def upload(db: Session, user: User, project: Project, storage: LocalFileStorage) -> Document:
    data = make_docx("REQ-001: The system shall log every login.")
    document, _ = create_document_from_upload(
        db,
        user=user,
        project=project,
        filename="a.docx",
        source=io.BytesIO(data),
        storage=storage,
        max_upload_size_mb=5,
    )
    return document


class TestUpload:
    def test_an_infected_upload_leaves_nothing_behind(
        self,
        db_session: Session,
        user: User,
        project: Project,
        storage: LocalFileStorage,
        clamd: Callable[[bytes], FakeClamd],
    ) -> None:
        clamd(b"stream: X FOUND")
        with pytest.raises(MalwareFoundError):
            upload(db_session, user, project, storage)
        assert storage_used(db_session, project.workspace_id) == 0
        assert [path for path in storage.root.rglob("*") if path.is_file()] == []

    def test_the_quota_counts_only_files_that_are_still_there(
        self,
        db_session: Session,
        workspace: Workspace,
        user: User,
        project: Project,
        storage: LocalFileStorage,
        make_stored_document: MakeDoc,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(get_settings(), "workspace_storage_quota_mb", 1)
        old = make_stored_document(b"x", status=DocumentStatus.DONE)
        old.size_bytes = 1024 * 1024
        db_session.commit()
        with pytest.raises(PayloadTooLargeError) as caught:
            upload(db_session, user, project, storage)
        assert caught.value.code == "storage_quota_exceeded"
        old.archived_at = datetime.now(UTC)
        db_session.commit()
        document = upload(db_session, user, project, storage)
        assert storage_used(db_session, workspace.id) == document.size_bytes


class TestRetention:
    @pytest.fixture
    def old(self, db_session: Session, make_stored_document: MakeDoc) -> Document:
        document = make_stored_document(b"x", status=DocumentStatus.DONE)
        document.uploaded_at = datetime.now(UTC) - timedelta(days=31)
        db_session.commit()
        return document

    def test_files_are_kept_unless_the_project_says_otherwise(
        self, db_session: Session, storage: LocalFileStorage, old: Document
    ) -> None:
        assert expire_files(db_session, storage) == 0
        assert storage.exists(old.storage_path)

    def test_an_old_file_goes_and_the_document_stays(
        self, db_session: Session, storage: LocalFileStorage, project: Project, old: Document
    ) -> None:
        project.document_retention_days = 30
        db_session.commit()
        assert expire_files(db_session, storage) == 1
        assert not storage.exists(old.storage_path)
        assert old.file_removed_at is not None
        assert old.archived_at is None
        assert expire_files(db_session, storage) == 0

    def test_not_before_its_time_and_never_while_it_is_processed(
        self, db_session: Session, storage: LocalFileStorage, project: Project, old: Document
    ) -> None:
        project.document_retention_days = 32
        db_session.commit()
        assert expire_files(db_session, storage) == 0
        project.document_retention_days = 30
        old.status = DocumentStatus.QUEUED
        db_session.commit()
        assert expire_files(db_session, storage) == 0

    def test_a_file_that_could_not_be_removed_is_tried_again(
        self,
        db_session: Session,
        storage: LocalFileStorage,
        project: Project,
        old: Document,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        project.document_retention_days = 30
        db_session.commit()
        monkeypatch.setattr(storage, "delete", lambda _key: None)
        assert expire_files(db_session, storage) == 0
        assert old.file_removed_at is None
