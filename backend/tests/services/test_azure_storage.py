"""Uploads in Azure Blob storage (Parth — NFR-09, ADR-41), against the Azurite emulator.

CI starts it; locally: ``docker run -p 10000:10000 -e AZURITE_ACCOUNTS=rcdtest:cmNkLXRlc3Qta2V5
mcr.microsoft.com/azure-storage/azurite azurite-blob --blobHost 0.0.0.0``. Skipped without it.
"""

import io
import os
import socket
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from azure.storage.blob import ContainerClient
from pydantic import SecretStr
from sqlalchemy.orm import Session

from app import cli
from app.core.config import get_settings
from app.models import Document, DocumentStatus
from app.services import storage as storage_module
from app.services.processing import ProcessingOutcome, process_document
from app.services.storage import (
    AzureBlobStorage,
    InvalidStorageKeyError,
    LocalFileStorage,
    StorageUnavailableError,
    get_storage,
)
from tests.factories import make_docx

MakeDoc = Callable[..., Document]

PORT = int(os.environ.get("AZURITE_PORT", "10000"))
KEY = "cmNkLXRlc3Qta2V5"  # the made-up emulator account's


def connection(port: int = PORT) -> str:
    return (
        f"DefaultEndpointsProtocol=http;AccountName=rcdtest;AccountKey={KEY};"
        f"BlobEndpoint=http://127.0.0.1:{port}/rcdtest;"
    )


@pytest.fixture
def container() -> Iterator[ContainerClient]:
    try:
        socket.create_connection(("127.0.0.1", PORT), timeout=1).close()
    except OSError:
        if os.environ.get("CI"):
            raise
        pytest.skip("Azurite is not running")
    client = ContainerClient.from_connection_string(connection(), f"t{uuid.uuid4().hex}")
    client.create_container()
    yield client
    client.delete_container()


@pytest.fixture
def storage(container: ContainerClient, tmp_path: Path) -> AzureBlobStorage:
    return AzureBlobStorage(tmp_path / "staging", container)


def put(storage: LocalFileStorage, key: str, data: bytes) -> None:
    storage.commit(storage.stage(io.BytesIO(data), max_bytes=10_000_000), key)


class TestAzureBlobStorage:
    def test_a_file_goes_there_and_comes_back(self, storage: AzureBlobStorage) -> None:
        data = os.urandom(300_000)
        put(storage, "w/d.pdf", data)
        assert storage.exists("w/d.pdf")
        with storage.local_copy("w/d.pdf") as path:
            assert path.suffix == ".pdf"
            assert path.read_bytes() == data
        assert not path.exists()  # nothing of the document stays on the worker's disk
        assert list((storage.root / ".staging").iterdir()) == []

    def test_deleting_twice_and_reading_a_missing_file(self, storage: AzureBlobStorage) -> None:
        put(storage, "w/d.pdf", b"x")
        storage.delete("w/d.pdf")
        storage.delete("w/d.pdf")
        assert not storage.exists("w/d.pdf")
        with pytest.raises(FileNotFoundError), storage.local_copy("w/d.pdf"):
            pass

    def test_keys_follow_the_rules_of_the_disk(self, storage: AzureBlobStorage) -> None:
        with pytest.raises(InvalidStorageKeyError):
            put(storage, "../other/d.pdf", b"x")

    def test_a_document_is_processed_from_the_container(
        self,
        storage: AzureBlobStorage,
        db_session: Session,
        make_stored_document: MakeDoc,
    ) -> None:
        data = make_docx("REQ-001: The system shall log every login.")
        document: Document = make_stored_document(data)
        put(storage, document.storage_path, data)
        assert process_document(db_session, document.id, storage=storage) is ProcessingOutcome.DONE


class TestOutage:
    @pytest.fixture
    def down(self, tmp_path: Path) -> AzureBlobStorage:
        client = ContainerClient.from_connection_string(
            connection(port=1), "uploads", retry_total=0, connection_timeout=1
        )
        return AzureBlobStorage(tmp_path / "staging", client)

    def test_is_a_503_and_never_an_empty_answer(self, down: AzureBlobStorage) -> None:
        with pytest.raises(StorageUnavailableError):
            put(down, "w/d.pdf", b"x")
        with pytest.raises(StorageUnavailableError):
            down.exists("w/d.pdf")
        with pytest.raises(StorageUnavailableError), down.local_copy("w/d.pdf"):
            pass
        down.delete("w/d.pdf")  # best effort, as on a disk

    def test_processing_may_be_tried_again(
        self, down: AzureBlobStorage, db_session: Session, make_stored_document: MakeDoc
    ) -> None:
        document: Document = make_stored_document(make_docx("REQ-1: x"))
        outcome = process_document(db_session, document.id, storage=down, final_attempt=False)
        assert outcome is ProcessingOutcome.RETRY
        db_session.refresh(document)
        assert document.status is not DocumentStatus.FAILED


class TestSettings:
    @pytest.fixture(autouse=True)
    def fresh(self) -> Iterator[None]:
        storage_module._container.cache_clear()
        yield
        storage_module._container.cache_clear()

    def test_the_setting_picks_the_storage(self, monkeypatch: pytest.MonkeyPatch) -> None:
        assert type(get_storage()) is LocalFileStorage
        monkeypatch.setattr(get_settings(), "upload_storage", "azure")
        monkeypatch.setattr(
            get_settings(), "azure_storage_connection_string", SecretStr(connection())
        )
        assert isinstance(get_storage(), AzureBlobStorage)

    def test_existing_uploads_are_copied_once(
        self,
        container: ContainerClient,
        db_session: Session,
        make_stored_document: MakeDoc,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        tmp_path: Path,
    ) -> None:
        document: Document = make_stored_document(b"%PDF-1.7 content")

        @contextmanager
        def scope() -> Iterator[Session]:
            yield db_session

        monkeypatch.setattr(cli, "session_scope", scope)
        assert cli.main(["copy-uploads"]) == 1  # not switched on yet
        settings = get_settings()
        local = LocalFileStorage(tmp_path / "disk")
        put(local, document.storage_path, b"%PDF-1.7 content")
        monkeypatch.setattr(settings, "upload_dir", local.root)
        monkeypatch.setattr(settings, "upload_storage", "azure")
        monkeypatch.setattr(settings, "azure_storage_connection_string", SecretStr(connection()))
        monkeypatch.setattr(settings, "azure_storage_container", container.container_name)
        assert cli.main(["copy-uploads"]) == 0
        assert cli.main(["copy-uploads"]) == 0
        assert "Copied 1, already there 0" in capsys.readouterr().out
        assert container.get_blob_client(document.storage_path).exists()
        assert local.exists(document.storage_path)  # nothing is deleted
        local.delete(document.storage_path)
        container.delete_blob(document.storage_path)
        assert cli.main(["copy-uploads"]) == 1
        assert f"missing: {document.storage_path}" in capsys.readouterr().out
