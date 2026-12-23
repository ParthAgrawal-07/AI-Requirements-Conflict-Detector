"""More requests than database connections wait in line instead of locking the API up (NFR-02)."""

import asyncio
import time

import httpx
import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core import database


@pytest.fixture
def tiny_pool(db_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    engine = create_engine(db_engine.url, pool_size=2, max_overflow=0, pool_timeout=3)
    monkeypatch.setattr(database, "get_sessionmaker", lambda: sessionmaker(bind=engine))
    monkeypatch.setattr(database, "REQUEST_SLOTS", 2)
    app = FastAPI()

    def signed_in(db: Session = Depends(database.get_db)) -> None:
        db.execute(text("SELECT 1"))  # takes the connection before the handler gets a thread

    @app.get("/", dependencies=[Depends(signed_in)])
    def read(db: Session = Depends(database.get_db)) -> int:
        return int(db.execute(text("SELECT 1 FROM pg_sleep(0.01)")).scalar_one())

    @app.get("/broken", dependencies=[Depends(signed_in)])
    def broken() -> None:
        raise RuntimeError("the slot must come back")

    return app


def test_a_crowd_is_served_through_two_connections(tiny_pool: FastAPI) -> None:
    async def crowd() -> list[int]:
        transport = httpx.ASGITransport(app=tiny_pool, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
            paths = ["/broken" if i % 10 == 0 else "/" for i in range(150)]
            answers = await asyncio.gather(*(client.get(p, timeout=60) for p in paths))
        return [a.status_code for a in answers]

    started = time.perf_counter()
    codes = asyncio.run(crowd())

    assert codes.count(200) == 135 and codes.count(500) == 15
    assert time.perf_counter() - started < 15
