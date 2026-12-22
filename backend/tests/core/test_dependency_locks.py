"""The lockfiles, the PyTorch pin and the audit gate (Parth — NFR-23)."""

import importlib.util
import re
from datetime import date
from pathlib import Path
from types import ModuleType

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

pytestmark = pytest.mark.unit

BACKEND = Path(__file__).resolve().parents[2]
PYTHON_311 = {"python_version": "3.11", "python_full_version": "3.11.9"}


def _load_audit() -> ModuleType:
    path = BACKEND / "scripts" / "audit_dependencies.py"
    spec = importlib.util.spec_from_file_location("audit_dependencies", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[spec.name] = module  # dataclasses look their module up while it loads
    spec.loader.exec_module(module)
    return module


audit = _load_audit()


def _declared(name: str) -> list[Requirement]:
    lines = (BACKEND / name).read_text().splitlines()
    entries = [line.split("#", 1)[0].strip() for line in lines]
    return [Requirement(entry) for entry in entries if entry and not entry.startswith("-")]


def _locked(name: str) -> dict[str, str]:
    """Package -> version, for the lines that apply to the image's Python 3.11 on Linux."""
    pins: dict[str, str] = {}
    for line in (BACKEND / name).read_text().splitlines():
        if not re.match(r"^[a-z0-9]", line, flags=re.IGNORECASE):
            continue
        requirement = Requirement(line.rstrip("\\ "))
        if requirement.marker is None or requirement.marker.evaluate(PYTHON_311):
            pins[canonicalize_name(requirement.name)] = next(iter(requirement.specifier)).version
    return pins


@pytest.mark.parametrize(
    ("declared", "lock"),
    [
        ("requirements.txt", "requirements.lock"),
        ("requirements.txt", "requirements-dev.lock"),
        ("requirements-dev.txt", "requirements-dev.lock"),
    ],
)
def test_every_declared_package_is_locked_within_its_range(declared: str, lock: str) -> None:
    """Someone edited requirements*.txt without running scripts/lock_requirements.sh."""
    pins = _locked(lock)
    for requirement in _declared(declared):
        version = pins.get(canonicalize_name(requirement.name))
        assert version is not None, f"{requirement.name} is not in {lock}"
        assert requirement.specifier.contains(version, prereleases=True), (
            f"{lock} has {requirement.name} {version}, {declared} asks for {requirement.specifier}"
        )


def test_both_lockfiles_agree_so_ci_tests_what_production_runs() -> None:
    runtime, dev = _locked("requirements.lock"), _locked("requirements-dev.lock")
    assert {name: dev.get(name) for name in runtime} == runtime


def test_the_gpu_build_never_reaches_a_lockfile() -> None:
    for name in ("requirements.lock", "requirements-dev.lock"):
        assert not [p for p in _locked(name) if p.startswith(("nvidia", "cuda", "torch"))]
    assert "torch==" in (BACKEND / "requirements-torch.txt").read_text()


class TestAuditGate:
    report = {
        "dependencies": [
            {"name": "good", "version": "1.0", "vulns": []},
            {
                "name": "bad",
                "version": "2.0",
                "vulns": [{"id": "PYSEC-1", "aliases": ["CVE-1"], "fix_versions": ["2.1"]}],
            },
        ]
    }

    def test_an_unlisted_advisory_blocks(self) -> None:
        found = audit.advisories(self.report)
        assert [a.package for a in audit.blocking(found, [], date(2026, 12, 22))] == ["bad"]

    @pytest.mark.parametrize("named", ["PYSEC-1", "CVE-1"])
    def test_an_exception_holds_until_its_review_date_only(self, named: str) -> None:
        waivers = audit.parse_exceptions(
            ["# comment", "", f"{named} 2026-12-31 not reachable: we never call it"]
        )
        found = audit.advisories(self.report)
        assert audit.blocking(found, waivers, date(2026, 12, 31)) == []
        assert len(audit.blocking(found, waivers, date(2027, 1, 1))) == 1

    @pytest.mark.parametrize("line", ["CVE-1", "CVE-1 2026-12-31", "CVE-1 soon because"])
    def test_an_exception_needs_a_date_and_a_reason(self, line: str) -> None:
        with pytest.raises(ValueError):
            audit.parse_exceptions([line])

    def test_the_committed_exceptions_file_parses(self) -> None:
        audit.parse_exceptions((BACKEND / "audit-exceptions.txt").read_text().splitlines())

    @pytest.mark.parametrize(("vulnerable", "code"), [(True, 1), (False, 0)])
    def test_exit_code(self, monkeypatch: pytest.MonkeyPatch, vulnerable: bool, code: int) -> None:
        report = self.report if vulnerable else {"dependencies": self.report["dependencies"][:1]}
        monkeypatch.setattr(audit, "run_audit", lambda: report)
        assert audit.main(today=date(2026, 12, 22)) == code

    def test_no_report_is_not_a_pass(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def broken() -> None:
            raise SystemExit("pip-audit gave no report")

        monkeypatch.setattr(audit, "run_audit", broken)
        assert audit.main(today=date(2026, 12, 22)) == 2
