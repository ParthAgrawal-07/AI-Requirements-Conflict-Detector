"""Where models come from and what happens without one (Parth — ADR-40)."""

import sys
import types
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from app.core.config import get_settings
from app.embeddings import artifacts
from app.embeddings import model as model_module
from app.embeddings.artifacts import EMBEDDING_MODEL, PINNED_REVISIONS, ModelUnavailableError
from app.embeddings.model import RELOAD_AFTER_SECONDS, SentenceTransformerEmbedder
from app.models.embedding import EMBEDDING_DIM
from app.services.system_status import Component, State

pytestmark = pytest.mark.unit

NLI = "Parth2904/nli-req-deberta-v2"


@pytest.fixture
def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / f"all-MiniLM-L6-v2@{PINNED_REVISIONS[EMBEDDING_MODEL][:12]}"
    folder.mkdir()
    (folder / "config.json").write_text("{}")
    monkeypatch.setattr(get_settings(), "model_dir", tmp_path)
    return folder


@pytest.fixture
def reports(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    seen: list[tuple[Any, ...]] = []
    monkeypatch.setattr(model_module, "report", lambda *args: seen.append(args))
    return seen


class TestSource:
    def test_an_installed_model_is_loaded_from_its_folder_and_never_from_the_network(
        self, installed: Path
    ) -> None:
        source = artifacts.source_of(EMBEDDING_MODEL)
        assert source.name_or_path == str(installed)
        assert source.load_options() == {"revision": None, "local_files_only": True}
        assert artifacts.is_present(EMBEDDING_MODEL)

    def test_without_an_installed_copy_exactly_the_pinned_revision_is_downloaded(self) -> None:
        source = artifacts.source_of(EMBEDDING_MODEL)
        assert source.name_or_path == EMBEDDING_MODEL
        assert source.load_options() == {
            "revision": PINNED_REVISIONS[EMBEDDING_MODEL],
            "local_files_only": False,
        }

    def test_another_revision_in_the_folder_does_not_count(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "all-MiniLM-L6-v2@000000000000").mkdir()
        (tmp_path / "all-MiniLM-L6-v2@000000000000" / "config.json").write_text("{}")
        monkeypatch.setattr(get_settings(), "model_dir", tmp_path)
        assert artifacts.installed_path(EMBEDDING_MODEL) is None

    def test_offline_never_downloads(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(get_settings(), "models_offline", True)
        assert artifacts.source_of(EMBEDDING_MODEL).local_only

    def test_an_unpinned_model_of_the_evaluation_still_loads_by_name(self) -> None:
        assert artifacts.source_of("BAAI/bge-small-en-v1.5").revision is None

    def test_pins_are_commits_and_the_dimensions_match_the_column(self) -> None:
        assert all(len(revision) == 40 for revision in PINNED_REVISIONS.values())
        assert artifacts.EMBEDDING_DIMENSIONS == EMBEDDING_DIM


class TestFailedLoad:
    @pytest.fixture
    def loads(self, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
        attempts: list[str] = []
        module = types.ModuleType("sentence_transformers")

        def factory(name: str, **_: Any) -> object:
            attempts.append(name)
            raise OSError("no such file: /secret/path")

        module.SentenceTransformer = factory  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "sentence_transformers", module)
        yield attempts

    def test_is_reported_without_its_message_and_not_repeated_at_once(
        self,
        loads: list[str],
        reports: list[tuple[Any, ...]],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        clock = [1000.0]
        monkeypatch.setattr(model_module.time, "monotonic", lambda: clock[0])
        embedder = SentenceTransformerEmbedder()
        for _ in range(3):
            with pytest.raises(ModelUnavailableError) as caught:
                embedder.embed(["a"])
        assert len(loads) == 1
        assert caught.value.status_code == 503
        assert caught.value.code == "model_unavailable"
        assert reports == [
            (Component.EMBEDDINGS, State.UNAVAILABLE, "The model did not load (OSError).")
        ]
        clock[0] += RELOAD_AFTER_SECONDS
        with pytest.raises(ModelUnavailableError):
            embedder.embed(["a"])
        assert len(loads) == 2


class TestCheckVectors:
    GOOD = ([1.0, 0.0], [0.8, 0.6], [0.0, 1.0])

    def test_accepts_a_model_that_tells_sentences_apart(self) -> None:
        artifacts.check_vectors(self.GOOD, 2)

    @pytest.mark.parametrize(
        ("vectors", "dimensions", "problem"),
        [
            (GOOD, 3, "dimensions"),
            (([2.0, 0.0], [0.8, 0.6], [0.0, 1.0]), 2, "normalized"),
            (([1.0, 0.0], [0.0, 1.0], [0.0, 1.0]), 2, "similar"),
        ],
    )
    def test_refuses_a_broken_one(self, vectors: Any, dimensions: int, problem: str) -> None:
        with pytest.raises(ValueError, match=problem):
            artifacts.check_vectors(vectors, dimensions)


class TestCommandLine:
    def _hub(self, monkeypatch: pytest.MonkeyPatch, error: Exception | None = None) -> list[Any]:
        calls: list[Any] = []

        def download(name: str, **options: Any) -> None:
            calls.append((name, options))
            if error is not None:
                raise error

        monkeypatch.setattr("huggingface_hub.snapshot_download", download)
        return calls

    def _library(self, monkeypatch: pytest.MonkeyPatch, rows: list[list[float]]) -> None:
        module = types.ModuleType("sentence_transformers")
        fake = types.SimpleNamespace(encode=lambda *_, **__: rows)
        module.SentenceTransformer = lambda *_, **__: fake  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "sentence_transformers", module)

    def test_install_downloads_the_pin_and_checks_the_vectors(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls = self._hub(monkeypatch)
        rest = [0.0] * (EMBEDDING_DIM - 2)
        self._library(monkeypatch, [[1.0, 0.0, *rest], [0.8, 0.6, *rest], [0.0, 1.0, *rest]])
        assert artifacts.main(["install", str(tmp_path)]) == 0
        ((name, options),) = calls
        assert name == EMBEDDING_MODEL
        assert options["revision"] == PINNED_REVISIONS[EMBEDDING_MODEL]
        assert options["local_dir"].parent == tmp_path

    def test_install_fails_the_build_when_the_model_is_wrong(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._hub(monkeypatch)
        self._library(monkeypatch, [[1.0], [1.0], [1.0]])
        with pytest.raises(ValueError, match="dimensions"):
            artifacts.main(["install", str(tmp_path)])

    def test_prefetch_does_nothing_without_an_optional_model(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls = self._hub(monkeypatch)
        monkeypatch.setattr(get_settings(), "nli_model", "")
        assert artifacts.main(["prefetch"]) == 0
        assert calls == []

    @pytest.mark.parametrize("error", [None, OSError("hub down")])
    def test_prefetch_never_stops_a_deploy(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        error: Exception | None,
    ) -> None:
        calls = self._hub(monkeypatch, error)
        monkeypatch.setattr(get_settings(), "nli_model", NLI)
        assert artifacts.main(["prefetch"]) == 0
        assert calls[0][1]["revision"] == PINNED_REVISIONS[NLI]
        assert ("WARNING" in capsys.readouterr().out) is (error is not None)
