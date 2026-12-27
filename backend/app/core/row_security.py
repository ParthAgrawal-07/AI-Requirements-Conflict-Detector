"""PostgreSQL's own wall between workspaces (Parth — US-27, NFR-11, NFR-27, ADR-66).

Every query already names its workspace or project, and every route checks the membership first.
This is the second lock: a query that forgets to ask still gets no foreign row.

``get_current_user`` calls :func:`restrict` as soon as it knows who is asking. From then on every
transaction of that session runs as the database role ``coherespace_member``, for whom the policies
of migration 0026 count, with the person's id in ``app.user_id``. Both are ``SET LOCAL``: they end
with the transaction, so a pooled connection never carries them to the next request.

Not restricted: sign-in and sign-up (nobody is known yet), background work and the CLI (they act for
the app), and the few steps that must look past the caller's own workspaces, which say so with
:func:`unrestricted`.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import event, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, SessionTransaction

from app.core.config import get_settings

ROLE = "coherespace_member"
_KEY = "row_security_user"
_ENTER = text("SELECT set_config('role', :role, true), set_config('app.user_id', :user_id, true)")
LEAVE = text("SELECT set_config('role', 'none', true), set_config('app.user_id', '', true)")


def restrict(db: Session, user_id: uuid.UUID) -> None:
    """From now on ``db`` sees what ``user_id`` may see, in this and every later transaction."""
    if not get_settings().db_row_security:
        return
    db.info[_KEY] = user_id
    if db.in_transaction():
        _enter(db, user_id)


def is_restricted(db: Session) -> bool:
    return _KEY in db.info


def lift(db: Session) -> None:
    """Make ``db`` see everything again."""
    if db.info.pop(_KEY, None) is not None and db.in_transaction():
        db.execute(LEAVE)


@contextmanager
def unrestricted(db: Session) -> Iterator[None]:
    """For a step that has to look past the caller's workspaces: joining one, creating one, leaving
    one. The caller checks by itself what the person may do."""
    user_id: uuid.UUID | None = db.info.get(_KEY)
    if user_id is None:
        yield
        return
    lift(db)
    try:
        yield
    except BaseException:
        db.info[_KEY] = user_id
        # After a failed statement nothing can run until the rollback, and what begins after that
        # is restricted again.
        if db.in_transaction():
            try:
                _enter(db, user_id)
            except DBAPIError:
                db.rollback()
        raise
    restrict(db, user_id)


def _enter(db: Session | Connection, user_id: uuid.UUID) -> None:
    db.execute(_ENTER, {"role": ROLE, "user_id": str(user_id)})


@event.listens_for(Session, "after_begin")
def _each_transaction(
    session: Session, transaction: SessionTransaction, connection: Connection
) -> None:
    user_id = session.info.get(_KEY)
    # A savepoint inherits the role of its transaction.
    if user_id is not None and not transaction.nested:
        _enter(connection, user_id)
