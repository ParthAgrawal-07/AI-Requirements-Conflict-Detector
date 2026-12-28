"""scripts/deploy/release.sh with a real git history and a stand-in ``docker`` (Parth — NFR-23).

The stand-in records each compose call and answers the readiness probe from a list of revisions
that "work", so the paths that matter on a bad day (a release that never becomes ready, going back,
going back when there is nothing to go back to) are exercised without a server.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "deploy" / "release.sh"

FAKE_DOCKER = """#!/usr/bin/env bash
echo "$RELEASE_SHA migrate=$RUN_MIGRATIONS_ON_DEPLOY image=${BACKEND_IMAGE:-built} $*" >> "$CALLS"
case "$*" in
    *" build") ! grep -q "$(git rev-parse HEAD)" "$BUILD_FAILS" ;;
    *" ps -q backend") echo "${API_CONTAINERS:-api-1}" ;;
    "exec broken "*) false ;;
    "exec "*) grep -q "$(git rev-parse HEAD)" "$HEALTHY" ;;
    *" stop "*) [ -z "${STOP_FAILS:-}" ] ;;
    *" up "*) ! grep -q "$(git rev-parse HEAD)" "$UP_FAILS" ;;
esac
"""


class Host:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.clone = root / "rcd"
        self.calls_file, self.healthy, self.up_fails, self.build_fails = (
            root / name for name in ("calls", "healthy", "up_fails", "build_fails")
        )
        for file in (self.calls_file, self.healthy, self.up_fails, self.build_fails):
            file.touch()
        binaries = root / "bin"
        binaries.mkdir()
        fake = binaries / "docker"
        fake.write_text(FAKE_DOCKER)
        fake.chmod(0o755)
        df = binaries / "df"
        df.write_text('#!/bin/sh\necho header\necho "/dev/sda1 0 0 $((FREE_GB * 1048576)) 0% /"\n')
        df.chmod(0o755)
        self.env = {
            "FREE_GB": "40",
            **os.environ,
            "PATH": f"{binaries}:{os.environ['PATH']}",
            "RCD_DIR": str(self.clone),
            "RCD_STATE_DIR": str(root / "state"),
            "CALLS": str(self.calls_file),
            "HEALTHY": str(self.healthy),
            "UP_FAILS": str(self.up_fails),
            "BUILD_FAILS": str(self.build_fails),
            "READY_ATTEMPTS": "2",
            "READY_INTERVAL": "0",
            "GIT_CONFIG_GLOBAL": os.devnull,
        }
        origin = root / "origin"
        self.git(root, "init", "--quiet", "--initial-branch=main", str(origin))
        self.shas = [self._commit(origin, number) for number in range(3)]
        self.git(root, "clone", "--quiet", str(origin), str(self.clone))
        self.git(self.clone, "reset", "--quiet", "--hard", self.shas[0])

    def git(self, where: Path, *arguments: str) -> str:
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=0"]
        result = subprocess.run(  # noqa: S603
            ["git", *identity, *arguments],  # noqa: S607
            cwd=where,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()

    def _commit(self, origin: Path, number: int) -> str:
        (origin / "file").write_text(str(number))
        self.git(origin, "add", "file")
        self.git(origin, "commit", "--quiet", "-m", str(number))
        return self.git(origin, "rev-parse", "HEAD")

    def works(self, *shas: str) -> None:
        self.healthy.write_text("\n".join(shas))

    def run(self, *arguments: str, **env: str) -> subprocess.CompletedProcess[str]:
        # Piped over stdin, exactly as the workflow sends it over SSH.
        return subprocess.run(  # noqa: S603
            ["bash", "-s", "--", *arguments],  # noqa: S607
            input=SCRIPT.read_text(),
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    @property
    def running(self) -> str:
        return self.git(self.clone, "rev-parse", "HEAD")

    @property
    def calls(self) -> list[str]:
        return self.calls_file.read_text().splitlines()


@pytest.fixture
def host(tmp_path: Path) -> Host:
    if not SCRIPT.is_file() or shutil.which("git") is None or shutil.which("bash") is None:
        pytest.skip("needs the whole repository, git and bash (not only backend/)")
    return Host(tmp_path)


def test_a_healthy_release_migrates_and_stays(host: Host) -> None:
    host.works(*host.shas)
    result = host.run(host.shas[1])
    assert result.returncode == 0, result.stderr
    assert host.running == host.shas[1]
    up = next(call for call in host.calls if " up " in call)
    assert "migrate=1" in up and "--build" in up and "image=built" in up
    assert any(call.endswith(" build") for call in host.calls[: host.calls.index(up)])


def test_running_jobs_end_before_anything_is_replaced(host: Host) -> None:
    host.works(*host.shas)
    assert host.run(host.shas[1]).returncode == 0
    names = [
        next((w for w in (" build", " stop ", " up ") if w in f"{c} "), "") for c in host.calls
    ]
    order = [name for name in names if name]
    assert order == [" build", " stop ", " up "]  # built first: the queue waits only for the switch
    assert next(c for c in host.calls if " stop " in c).endswith(" stop beat worker")


def test_a_worker_that_cannot_be_stopped_does_not_stop_the_release(host: Host) -> None:
    host.works(*host.shas)
    assert host.run(host.shas[1], STOP_FAILS="1").returncode == 0
    assert host.running == host.shas[1]


def test_a_release_that_cannot_be_built_leaves_the_running_one_alone(host: Host) -> None:
    """A full disk, 24 Dec 2026: the new images did not fit."""
    host.works(*host.shas)
    host.build_fails.write_text(host.shas[1])
    result = host.run(host.shas[1])
    assert result.returncode == 1
    assert "what was running still runs" in result.stderr
    assert host.running == host.shas[0]
    assert not any(" up " in call for call in host.calls)
    host.build_fails.write_text("")
    assert host.run(host.shas[1]).returncode == 0  # and the next try is not taken for an old one


@pytest.mark.parametrize(("free", "clears_cache"), [("40", False), ("3", True)])
def test_room_is_made_before_the_build(host: Host, free: str, clears_cache: bool) -> None:
    host.works(*host.shas)
    result = host.run(host.shas[1], FREE_GB=free)
    assert f"{free} GB free" in result.stdout
    build = next(i for i, call in enumerate(host.calls) if call.endswith(" build"))
    before = host.calls[:build]
    assert any("image prune -af --filter label=com.docker.compose.project=rcd" in c for c in before)
    assert any("builder prune -af" in call for call in before) is clears_cache
    assert not any("volume" in call or "system prune" in call for call in host.calls)


@pytest.mark.parametrize("failure", ["never ready", "containers do not start"])
def test_a_bad_release_goes_back_without_migrating(host: Host, failure: str) -> None:
    host.works(host.shas[0], host.shas[1])
    assert host.run(host.shas[1]).returncode == 0
    if failure == "containers do not start":
        host.works(*host.shas)
        host.up_fails.write_text(host.shas[2])
    result = host.run(host.shas[2])
    assert result.returncode == 1  # the workflow must go red
    assert host.running == host.shas[1]
    last_up = [call for call in host.calls if " up " in call][-1]
    assert last_up.startswith(host.shas[1]) and "migrate=0" in last_up


def test_every_api_container_must_answer(host: Host) -> None:
    host.works(*host.shas)
    (host.clone / "docker-compose.prod.yml").write_text("replicas: ${API_REPLICAS:-1}\n")
    (host.clone / ".env").write_text("API_REPLICAS=2\n")
    assert host.run(host.shas[1], API_CONTAINERS="api-1 api-2").returncode == 0
    assert {c.split()[4] for c in host.calls if " exec " in c} == {"api-1", "api-2"}
    assert host.run(host.shas[2], API_CONTAINERS="api-1").returncode == 1  # one did not start
    assert host.run(host.shas[2], API_CONTAINERS="api-1 broken").returncode == 1


def test_an_older_revision_with_one_container_can_still_come_back(host: Host) -> None:
    host.works(*host.shas)
    (host.clone / ".env").write_text("API_REPLICAS=2\n")
    assert host.run(host.shas[1], API_CONTAINERS="api-1").returncode == 0


def test_registry_images_are_pulled_never_built(host: Host) -> None:
    host.works(*host.shas)
    prefix = "ghcr.io/team/rcd"
    assert host.run(host.shas[1], IMAGE_PREFIX=prefix).returncode == 0
    up = next(call for call in host.calls if " up " in call)
    assert f"image={prefix}/backend:{host.shas[1]}" in up
    assert "--no-build" in up and "docker-compose.registry.yml" in up


def test_rollback_returns_to_the_release_before_and_how_it_was_run(host: Host) -> None:
    host.works(*host.shas)
    assert host.run(host.shas[1]).returncode == 0
    assert host.run(host.shas[2], IMAGE_PREFIX="ghcr.io/team/rcd").returncode == 0
    result = host.run("--rollback")
    assert result.returncode == 0, result.stderr
    assert host.running == host.shas[1]
    last_up = [call for call in host.calls if " up " in call][-1]
    assert "migrate=0" in last_up and "image=built" in last_up


def test_rollback_with_nothing_to_return_to_changes_nothing(host: Host) -> None:
    result = host.run("--rollback")
    assert result.returncode == 1 and "no earlier release" in result.stderr
    assert host.running == host.shas[0] and host.calls == []


def test_an_older_revision_never_replaces_a_newer_one(host: Host) -> None:
    """Two pushes close together: the first deploy may arrive second."""
    host.works(*host.shas)
    assert host.run(host.shas[2]).returncode == 0
    assert host.run(host.shas[1]).returncode == 0
    assert host.running == host.shas[2]


def test_it_explains_itself_without_arguments(host: Host) -> None:
    assert host.run().returncode == 2


@pytest.mark.parametrize(
    ("switch", "layer"),
    [
        ("BACKUPS_ENABLED", "docker-compose.backup.yml"),
        ("MONITORING_ENABLED", "docker-compose.monitoring.yml"),
    ],
)
def test_optional_parts_are_released_only_when_switched_on(
    host: Host, switch: str, layer: str
) -> None:
    host.works(*host.shas)
    (host.clone / ".env").write_text(f"{switch}=true\n")
    host.run(host.shas[1])  # a revision from before it existed
    assert not any(layer in call for call in host.calls)

    (host.clone / layer).touch()
    host.run(host.shas[2])
    assert any(layer in call and " up " in call for call in host.calls)

    (host.clone / ".env").write_text(f"{switch}=false\n")
    host.calls_file.write_text("")
    host.run(host.shas[2])
    assert not any(layer in call for call in host.calls)
