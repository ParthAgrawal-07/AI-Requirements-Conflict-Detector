"""Audit the locked dependencies and fail on any advisory without a current exception (Parth).

Run in CI (backend-ci.yml, ``security-audit``) and by hand::

    python scripts/audit_dependencies.py

Audits ``requirements.lock`` plus the PyTorch pin, i.e. exactly what the production image installs.
An advisory passes only when ``audit-exceptions.txt`` names it with a reason and a review date that
has not passed yet. Exit codes: 0 clean, 1 advisories (or an expired exception), 2 no result.
"""

import json
import subprocess
import sys
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
LOCKFILE = BACKEND / "requirements.lock"
TORCH_PIN = BACKEND / "requirements-torch.txt"
EXCEPTIONS = BACKEND / "audit-exceptions.txt"


@dataclass(frozen=True)
class Waiver:
    advisory: str
    review_by: date
    reason: str


@dataclass(frozen=True)
class Advisory:
    package: str
    version: str
    ids: tuple[str, ...]  # the advisory's own id first, then its aliases (CVE, GHSA)
    fixed_in: tuple[str, ...]


def parse_exceptions(lines: Iterable[str]) -> list[Waiver]:
    """Raises ``ValueError`` on a line without a date or a reason: a waiver must explain itself."""
    waivers = []
    for number, line in enumerate(lines, start=1):
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        parts = entry.split(maxsplit=2)
        if len(parts) < 3:
            raise ValueError(f"line {number}: expected '<id> <YYYY-MM-DD> <reason>'")
        waivers.append(Waiver(parts[0], date.fromisoformat(parts[1]), parts[2]))
    return waivers


def advisories(report: dict[str, Any]) -> list[Advisory]:
    return [
        Advisory(
            package=dependency["name"],
            version=dependency.get("version", "?"),
            ids=(vulnerability["id"], *vulnerability.get("aliases", ())),
            fixed_in=tuple(vulnerability.get("fix_versions", ())),
        )
        for dependency in report["dependencies"]
        for vulnerability in dependency.get("vulns", ())
    ]


def blocking(found: list[Advisory], waivers: list[Waiver], today: date) -> list[Advisory]:
    """The advisories no unexpired waiver covers. A waiver may name any of an advisory's ids."""
    current = {waiver.advisory for waiver in waivers if waiver.review_by >= today}
    return [advisory for advisory in found if current.isdisjoint(advisory.ids)]


def run_audit() -> dict[str, Any]:
    """pip-audit's JSON report for the lockfile and the PyTorch pin."""
    pin = "".join(
        line for line in TORCH_PIN.read_text().splitlines(keepends=True) if line.startswith("torch")
    )
    with tempfile.TemporaryDirectory() as directory:
        torch_file = Path(directory) / "torch.txt"
        torch_file.write_text(pin)
        # Two runs: hashes are required for every line of a file set, and the torch pin has none.
        reports = [
            _pip_audit("-r", str(LOCKFILE), "--require-hashes"),
            _pip_audit("-r", str(torch_file), "--no-deps"),
        ]
    return {"dependencies": [item for report in reports for item in report["dependencies"]]}


def _pip_audit(*arguments: str) -> dict[str, Any]:
    command = [sys.executable, "-m", "pip_audit", "--format=json", "--progress-spinner=off"]
    result = subprocess.run(  # noqa: S603 — fixed command, arguments are our own paths
        [*command, "--disable-pip", *arguments], capture_output=True, text=True, check=False
    )
    try:
        report: dict[str, Any] = json.loads(result.stdout)
    except json.JSONDecodeError:
        raise SystemExit(f"pip-audit gave no report:\n{result.stderr}") from None
    return report


def main(today: date | None = None) -> int:
    today = today or date.today()
    waivers = parse_exceptions(EXCEPTIONS.read_text().splitlines())
    for waiver in waivers:
        if waiver.review_by < today:
            print(f"Expired exception: {waiver.advisory} (review was due {waiver.review_by})")
    try:
        report = run_audit()
    except SystemExit as exc:
        print(exc, file=sys.stderr)
        return 2
    found = advisories(report)
    left = blocking(found, waivers, today)
    for advisory in left:
        fix = ", ".join(advisory.fixed_in) or "no fixed version yet"
        print(f"{advisory.package} {advisory.version}: {advisory.ids[0]} (fixed in: {fix})")
    print(
        f"{len(report['dependencies'])} packages audited: {len(found)} advisories, "
        f"{len(found) - len(left)} excepted, {len(left)} blocking"
    )
    return 1 if left else 0


if __name__ == "__main__":
    raise SystemExit(main())
