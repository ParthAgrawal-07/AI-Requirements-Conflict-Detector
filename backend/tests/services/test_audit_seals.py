"""Seals over the audit trail (Parth — FR-36, NFR-13, ADR-70)."""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app import cli
from app.core import tasks
from app.core.config import get_settings
from app.models import AuditAction, AuditLog, User, Workspace
from app.services import audit_seals, system_status
from app.services.system_status import Component, State

NOW = datetime(2027, 1, 20, 12, 0, tzinfo=UTC)
Write = Callable[..., AuditLog]


@pytest.fixture
def write(
    db_session: Session,
    make_workspace: Callable[..., Workspace],
    make_user: Callable[..., User],
) -> Write:
    workspace, actor = make_workspace("Audited"), make_user()
    # What the fixtures wrote carries today's date, not that of the test.
    _without_guard(db_session, "DELETE FROM audit_log")

    def add(ago: timedelta, **details: object) -> AuditLog:
        row = AuditLog(
            workspace_id=workspace.id,
            actor_id=actor.id,
            action=AuditAction.WORKSPACE_CREATED,
            details=details or None,
            at=NOW - ago,
        )
        db_session.add(row)
        db_session.commit()
        return row

    return add


def _without_guard(db: Session, statement: str, **values: object) -> None:
    """What somebody with the database password can do, whatever the triggers say."""
    db.execute(text("ALTER TABLE audit_log DISABLE TRIGGER USER"))
    db.execute(text("ALTER TABLE audit_seals DISABLE TRIGGER USER"))
    db.execute(text(statement), values)
    db.execute(text("ALTER TABLE audit_log ENABLE TRIGGER USER"))
    db.execute(text("ALTER TABLE audit_seals ENABLE TRIGGER USER"))
    db.commit()
    db.expire_all()


@pytest.fixture
def sealed(db_session: Session, write: Write) -> list[AuditLog]:
    """Three seals: two entries, one, one. The last entry is too new for a seal."""
    rows = [
        write(timedelta(hours=9), role="Owner", n=1.5),
        write(timedelta(hours=8)),
        write(timedelta(hours=5, minutes=30), text="Grüße “ok”"),
        write(timedelta(hours=3)),
        write(timedelta(minutes=10)),
    ]
    for ago in (6, 4, 0):
        assert audit_seals.seal(db_session, NOW - timedelta(hours=ago)) is not None
    return rows


def test_an_untouched_trail_fits_its_seals(db_session: Session, sealed: list[AuditLog]) -> None:
    result = audit_seals.check(db_session)
    assert (result.seals, result.entries, result.broken) == (3, 4, ())
    assert result.until == NOW - audit_seals.SETTLE


def test_nothing_new_makes_no_seal(db_session: Session, sealed: list[AuditLog]) -> None:
    assert audit_seals.seal(db_session, NOW) is None  # the same hour again
    assert audit_seals.seal(db_session, NOW + timedelta(minutes=5)) is None  # no entry
    assert audit_seals.seal(db_session, NOW + timedelta(hours=2)) is not None  # the newest one
    assert audit_seals.check(db_session).entries == 5


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_log SET action = 'something.else' WHERE id = :id",
        'UPDATE audit_log SET details = \'{"text": "other"}\' WHERE id = :id',
        "UPDATE audit_log SET at = at + interval '1 second' WHERE id = :id",
        "DELETE FROM audit_log WHERE id = :id",
        "INSERT INTO audit_log (id, workspace_id, actor_id, action, at) "
        "SELECT gen_random_uuid(), workspace_id, actor_id, action, at FROM audit_log WHERE id = :id",
    ],
)
def test_a_changed_entry_breaks_the_seal_over_it_and_no_other(
    db_session: Session, sealed: list[AuditLog], statement: str
) -> None:
    _without_guard(db_session, statement, id=sealed[2].id)
    assert audit_seals.check(db_session).broken == (2,)


def test_a_seal_cannot_be_made_to_fit_or_left_out(
    db_session: Session, sealed: list[AuditLog], caplog: pytest.LogCaptureFixture
) -> None:
    _without_guard(db_session, "UPDATE audit_seals SET entries = 7 WHERE number = 1")
    assert audit_seals.check(db_session).broken == (1,)
    _without_guard(db_session, "DELETE FROM audit_seals WHERE number = 2")
    with caplog.at_level(logging.ERROR):
        assert audit_seals.check(db_session).broken == (1, 3)
    assert "do not fit" in caplog.text


def test_the_database_refuses_to_change_a_seal(db_session: Session, sealed: list[AuditLog]) -> None:
    for statement in (
        "UPDATE audit_seals SET digest = 'x'",
        "DELETE FROM audit_seals",
        "TRUNCATE audit_seals",
    ):
        with pytest.raises(DBAPIError, match="append-only"), db_session.begin_nested():
            db_session.execute(text(statement))


def test_a_new_pepper_says_so_and_the_chain_goes_on(
    db_session: Session,
    sealed: list[AuditLog],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(get_settings(), "join_code_pepper", SecretStr("another-pepper-" * 4))
    assert audit_seals.seal(db_session, NOW + timedelta(hours=2)) is not None
    result = audit_seals.check(db_session)
    assert (result.entries, result.broken, result.unreadable) == (1, (), (1, 2, 3))
    monkeypatch.setattr(cli, "session_scope", _scope(db_session))
    assert cli.main(["check-audit"]) == 0
    assert "not checked: seals [1, 2, 3]" in capsys.readouterr().out


def _scope(db: Session) -> Callable[[], object]:
    @contextmanager
    def scope() -> Iterator[Session]:
        yield db

    return scope


def test_the_command_line_tells_a_changed_trail(
    db_session: Session,
    sealed: list[AuditLog],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "session_scope", _scope(db_session))
    assert cli.main(["check-audit"]) == 0
    assert "4 entries under 3 seals" in capsys.readouterr().out
    _without_guard(db_session, "DELETE FROM audit_log WHERE id = :id", id=sealed[0].id)
    assert cli.main(["check-audit"]) == 1
    assert "seals [1]" in capsys.readouterr().err


def test_the_worker_seals_and_the_status_page_shows_the_check(
    db_session: Session, sealed: list[AuditLog], monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[State] = []
    monkeypatch.setattr(tasks, "session_scope", _scope(db_session))
    monkeypatch.setattr(audit_seals, "report", lambda part, state, _: said.append(state) or part)
    # The test's last entry lies in the future of a real clock, or long past: both are fine here.
    assert tasks.seal_audit_trail_task() in (None, 4)
    assert tasks.check_audit_trail_task() == 0
    _without_guard(db_session, "DELETE FROM audit_log WHERE id = :id", id=sealed[0].id)
    assert tasks.check_audit_trail_task() == 1
    monkeypatch.setattr(get_settings(), "join_code_pepper", SecretStr("another-pepper-" * 4))
    audit_seals.check_and_report(db_session)
    assert said == [State.OPERATIONAL, State.UNAVAILABLE, State.UNKNOWN]


@pytest.mark.unit
def test_the_status_page_waits_for_the_first_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system_status, "_read_all", lambda: None)
    assert system_status.audit_status().state is State.UNKNOWN
    body = {"state": "operational", "detail": "fine", "at": NOW.isoformat()}
    monkeypatch.setattr(system_status, "_read_all", lambda: {"audit_trail": body})
    assert system_status.audit_status() == system_status.ComponentStatus(
        Component.AUDIT_TRAIL, State.OPERATIONAL, "fine", NOW
    )
