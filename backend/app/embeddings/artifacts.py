"""Where a model's files come from (Parth; the models are Heet's — ADR-33, ADR-38, ADR-40).

A model is a name **and a revision**. Production images carry the embedding model in ``MODEL_DIR``
(the Dockerfile runs ``python -m app.embeddings.artifacts install``), so the first customer's request never
waits for a download, and an outage of the model hub cannot stop an installed release.

Order: the files in ``MODEL_DIR``; then the Hugging Face cache; then, unless ``MODELS_OFFLINE`` is
set, a download of exactly the pinned revision.
"""

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.core.errors import ServiceUnavailableError

# The weights every stored vector was made with: only the model card changed in the commits since
# (all-MiniLM-L6-v2, 1 Jun 2026). Changing the weights means re-embedding by ``model_version``
# (docs/engineering/devops-guide.md, "AI models").
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
EMBEDDING_DIMENSIONS = 384
PINNED_REVISIONS: dict[str, str] = {
    EMBEDDING_MODEL: "1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
    "Parth2904/nli-req-deberta-v2": "0308eaf4b14dda80d129f9dd67c4c2e628e0d23d",
}
# The PyTorch weights and the tokenizer; not the TensorFlow, ONNX, OpenVINO and Rust copies.
FILES = ["*.json", "*.txt", "*.model", "model.safetensors"]
UNUSED = ["onnx/*", "openvino/*", "data_config.json"]


class ModelUnavailableError(ServiceUnavailableError):
    """The model's files are missing or do not load. What needs no model keeps working."""

    def __init__(self) -> None:
        super().__init__(
            "The similarity model is not available right now, so similar requirements cannot be "
            "found. Everything else keeps working; analysis continues once it is back.",
            code="model_unavailable",
        )


@dataclass(frozen=True)
class ModelSource:
    name_or_path: str
    revision: str | None
    local_only: bool

    def load_options(self) -> dict[str, Any]:
        """Keyword arguments for ``SentenceTransformer`` / ``CrossEncoder``."""
        return {"revision": self.revision, "local_files_only": self.local_only}


def _folder(name: str, root: Path) -> Path:
    return root / f"{name.rsplit('/', 1)[-1]}@{PINNED_REVISIONS[name][:12]}"


def installed_path(name: str) -> Path | None:
    """The model's folder in ``MODEL_DIR``, if this pinned revision was installed there."""
    root = get_settings().model_dir
    if root is None or name not in PINNED_REVISIONS:
        return None
    path = _folder(name, root)
    return path if (path / "config.json").is_file() else None


def source_of(name: str) -> ModelSource:
    installed = installed_path(name)
    if installed is not None:
        return ModelSource(str(installed), None, local_only=True)
    return ModelSource(name, PINNED_REVISIONS.get(name), local_only=get_settings().models_offline)


def is_present(name: str) -> bool:
    """Whether the model can be loaded without a download. Looks at file names, not weights."""
    if installed_path(name) is not None or Path(name).is_dir():
        return True
    from huggingface_hub import try_to_load_from_cache

    cached = try_to_load_from_cache(name, "config.json", revision=PINNED_REVISIONS.get(name))
    return isinstance(cached, str)


def install(name: str, root: Path) -> Path:
    """Download the pinned revision into ``root`` (at image build, or on a host with hub access)."""
    from huggingface_hub import snapshot_download

    folder = _folder(name, root)
    snapshot_download(
        name,
        revision=PINNED_REVISIONS[name],
        local_dir=folder,
        allow_patterns=FILES,
        ignore_patterns=UNUSED,
    )
    return folder


def check_vectors(vectors: Sequence[Sequence[float]], dimensions: int) -> None:
    """A model that loads and gives wrong vectors is worse than none: raise ``ValueError``.

    ``vectors`` are of a sentence, one that means the same and one that does not."""
    if any(len(vector) != dimensions for vector in vectors):
        raise ValueError(f"expected {dimensions} dimensions, got {[len(v) for v in vectors]}")
    sentence, similar, other = vectors

    def dot(a: Sequence[float], b: Sequence[float]) -> float:
        return sum(x * y for x, y in zip(a, b, strict=True))

    if abs(dot(sentence, sentence) - 1) > 0.01:
        raise ValueError("the vectors are not normalized")
    if dot(sentence, similar) <= dot(sentence, other) + 0.2:
        raise ValueError("the model does not tell similar sentences from different ones")


# ── command line: python -m app.embeddings.artifacts ─────────────────────────
PROBE = [
    "The system shall log out inactive users after 15 minutes.",
    "Users who are idle for fifteen minutes must be signed out.",
    "Invoices are exported as PDF files.",
]


def main(argv: Sequence[str] | None = None) -> int:
    """``install DIR`` puts the embedding model into DIR and proves that it works offline (image
    build; any problem fails the build). ``prefetch`` caches the optional ``NLI_MODEL`` before the
    worker starts; it only orders pairs (ADR-38), so a failure is a warning."""
    parser = argparse.ArgumentParser(prog="python -m app.embeddings.artifacts")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("install").add_argument("directory", type=Path)
    commands.add_parser("prefetch")
    args = parser.parse_args(argv)
    if args.command == "install":
        _install_embedder(args.directory)
    else:
        _prefetch_nli()
    return 0


def _install_embedder(root: Path) -> None:
    from sentence_transformers import SentenceTransformer

    folder = install(EMBEDDING_MODEL, root)
    model = SentenceTransformer(str(folder), device="cpu", local_files_only=True)
    vectors = model.encode(PROBE, normalize_embeddings=True, show_progress_bar=False)
    check_vectors([[float(x) for x in row] for row in vectors], EMBEDDING_DIMENSIONS)
    print(f"Installed {EMBEDDING_MODEL} in {folder}")


def _prefetch_nli() -> None:
    name = get_settings().nli_model
    if not name or is_present(name):
        print("Nothing to download")
        return
    from huggingface_hub import snapshot_download

    try:
        snapshot_download(name, revision=PINNED_REVISIONS.get(name), ignore_patterns=UNUSED)
    except Exception as exc:  # the hub is unreachable, the name is wrong, the disk is full ...
        print(f"WARNING: {name} was not downloaded ({type(exc).__name__}); pairs keep their order")
    else:
        print(f"Downloaded {name}")


if __name__ == "__main__":
    raise SystemExit(main())
