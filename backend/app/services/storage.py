"""File storage for uploaded documents (Role 5 — US-01).

``LocalFileStorage`` keeps files on a filesystem path shared by the API and the Celery worker
(the ``uploads`` volume in docker-compose.yml). Everything outside this module talks in
**storage keys** (``"<workspace_id>/<document_id>.pdf"``) rather than absolute paths.

``AzureBlobStorage`` keeps them in a private Azure Blob container instead (``UPLOAD_STORAGE=azure``,
NFR-09, ADR-41): they survive the host, and the container's versioning and soft delete keep what was
removed or replaced for 30 days.

Uploads are written in two phases so a failed request never leaves a half-written file where
the worker could find it:

1. ``stage``  — stream the upload into ``<root>/.staging/`` while hashing it and enforcing the
   size limit *as bytes arrive* (never trusting a client-declared size).
2. ``commit`` — atomically ``os.replace`` the staged file onto its final key, only after the
   content has been validated and the database row exists.
"""

import hashlib
import logging
import os
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO

from app.core.config import get_settings
from app.core.errors import ServiceUnavailableError

if TYPE_CHECKING:
    from azure.storage.blob import ContainerClient

logger = logging.getLogger(__name__)

CHUNK_SIZE = 1024 * 1024
STAGING_DIR = ".staging"


class UploadTooLargeError(Exception):
    """The stream exceeded ``max_bytes``. Raised while reading, so at most one chunk over."""

    def __init__(self, max_bytes: int) -> None:
        super().__init__(f"Upload exceeds {max_bytes} bytes")
        self.max_bytes = max_bytes


class InvalidStorageKeyError(ValueError):
    """A storage key resolved outside the storage root (path traversal attempt or bug)."""


class StorageUnavailableError(ServiceUnavailableError):
    def __init__(self) -> None:
        super().__init__(
            "The file storage does not answer. Please try again in a few minutes.",
            code="storage_unavailable",
        )


@dataclass(frozen=True)
class StagedFile:
    path: Path
    size_bytes: int
    sha256: str


class LocalFileStorage:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    # ── write path ───────────────────────────────────────────────────────────
    def stage(self, source: BinaryIO, *, max_bytes: int) -> StagedFile:
        """Copy ``source`` to a staging file, returning its size and SHA-256.

        Raises :class:`UploadTooLargeError` (and removes the partial file) as soon as more than
        ``max_bytes`` have been read.
        """
        staging = self.root / STAGING_DIR
        staging.mkdir(parents=True, exist_ok=True)
        path = staging / f"{uuid.uuid4().hex}.part"
        digest = hashlib.sha256()
        size = 0
        try:
            with path.open("wb") as target:
                while chunk := source.read(CHUNK_SIZE):
                    size += len(chunk)
                    if size > max_bytes:
                        raise UploadTooLargeError(max_bytes)
                    digest.update(chunk)
                    target.write(chunk)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return StagedFile(path=path, size_bytes=size, sha256=digest.hexdigest())

    def commit(self, staged: StagedFile, key: str) -> None:
        """Atomically move a staged file to its final key."""
        destination = self.resolve(key)
        destination.parent.mkdir(parents=True, exist_ok=True)
        os.replace(staged.path, destination)  # atomic: same filesystem by construction

    def discard(self, staged: StagedFile) -> None:
        staged.path.unlink(missing_ok=True)

    # ── read / delete ────────────────────────────────────────────────────────
    def resolve(self, key: str) -> Path:
        """Absolute path for ``key``, guaranteed to stay inside the storage root."""
        root = self.root.resolve()
        path = (root / key).resolve()
        if not path.is_relative_to(root) or path == root:
            raise InvalidStorageKeyError(f"Storage key escapes the storage root: {key!r}")
        return path

    def exists(self, key: str) -> bool:
        return self.resolve(key).is_file()

    @contextmanager
    def local_copy(self, key: str) -> Iterator[Path]:
        """The file as a path for the parsers. Raises :class:`FileNotFoundError` if it is gone."""
        path = self.resolve(key)
        if not path.is_file():
            raise FileNotFoundError(key)
        yield path

    def delete(self, key: str) -> None:
        try:
            self.resolve(key).unlink(missing_ok=True)
        except OSError:
            # Best effort: a leftover file is harmless, a failed cleanup must not mask the
            # original error that made us clean up.
            logger.warning("Could not delete stored file %s", key, exc_info=True)


class AzureBlobStorage(LocalFileStorage):
    """Uploads in a private Azure Blob container. ``root`` only holds files on their way there."""

    def __init__(self, root: Path, container: "ContainerClient") -> None:
        super().__init__(root)
        self._container = container

    def commit(self, staged: StagedFile, key: str) -> None:
        """Upload a staged file to its final key. The blob appears whole or not at all."""
        self.resolve(key)  # the same rules for keys as on a disk
        try:
            with staged.path.open("rb") as source:
                self._container.upload_blob(
                    key, source, overwrite=True, metadata={"sha256": staged.sha256}
                )
        except Exception as exc:
            logger.exception("Could not store %s", key)
            raise StorageUnavailableError from exc
        staged.path.unlink(missing_ok=True)

    def exists(self, key: str) -> bool:
        try:
            return bool(self._container.get_blob_client(key).exists())
        except Exception as exc:
            logger.exception("Could not look up %s", key)
            raise StorageUnavailableError from exc

    @contextmanager
    def local_copy(self, key: str) -> Iterator[Path]:
        from azure.core.exceptions import ResourceNotFoundError

        with tempfile.TemporaryDirectory(prefix="rcd-") as folder:
            path = Path(folder) / Path(key).name
            try:
                with path.open("wb") as target:
                    self._container.download_blob(key).readinto(target)
            except ResourceNotFoundError as exc:
                raise FileNotFoundError(key) from exc
            except Exception as exc:
                logger.exception("Could not fetch %s", key)
                raise StorageUnavailableError from exc
            yield path

    def delete(self, key: str) -> None:
        from azure.core.exceptions import ResourceNotFoundError

        try:
            self._container.delete_blob(key)
        except ResourceNotFoundError:
            pass
        except Exception:
            logger.warning("Could not delete stored file %s", key, exc_info=True)


@lru_cache
def _container(connection: str, name: str) -> "ContainerClient":
    from azure.storage.blob import ContainerClient

    return ContainerClient.from_connection_string(
        connection, name, connection_timeout=10, read_timeout=60, retry_total=3
    )


def get_storage() -> LocalFileStorage:
    """FastAPI dependency (overridable in tests)."""
    settings = get_settings()
    if settings.upload_storage == "local":
        return LocalFileStorage(settings.upload_dir)
    secret = settings.azure_storage_connection_string
    if secret is None:  # refused when the settings load
        raise RuntimeError("UPLOAD_STORAGE=azure needs AZURE_STORAGE_CONNECTION_STRING")
    container = _container(secret.get_secret_value(), settings.azure_storage_container)
    return AzureBlobStorage(settings.upload_dir, container)
