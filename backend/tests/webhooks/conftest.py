"""A small server that plays the other app, and a project that alerts it."""

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Project, User
from app.webhooks import service
from app.webhooks.events import EVENTS


@dataclass
class Receiver:
    url: str
    answers: list[tuple[int, dict[str, str]]] = field(default_factory=list)  # then 200
    got: list[tuple[str, dict[str, str], bytes]] = field(default_factory=list)

    @property
    def bodies(self) -> list[Any]:
        return [json.loads(raw) for _, _, raw in self.got]


@pytest.fixture
def receiver(monkeypatch: pytest.MonkeyPatch) -> Iterator[Receiver]:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            state.got.append((self.path, {k.lower(): v for k, v in self.headers.items()}, raw))
            status, headers = state.answers.pop(0) if state.answers else (200, {})
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state = Receiver(f"http://127.0.0.1:{server.server_port}/hook?key=1")
    monkeypatch.setattr(get_settings(), "webhook_internal_hosts", ["127.0.0.1"])
    Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    yield state
    server.shutdown()
    server.server_close()


@pytest.fixture
def make_webhook(
    db_session: Session, project: Project, user: User, receiver: Receiver
) -> Callable[..., Any]:
    def make(project: Project = project, **fields: Any) -> Any:
        values = {"name": "Team chat", "kind": "json", "url": receiver.url, "wanted": list(EVENTS)}
        return service.create(db_session, project, user, **{**values, **fields})

    return make
