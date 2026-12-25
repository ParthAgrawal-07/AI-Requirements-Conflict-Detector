"""A stand-in for Groq's HTTP API, so that tests of people's own keys (ADR-57) go through the real
``groq`` SDK and never reach Groq. Also run by hand: ``python -m tests.groq_stand_in 8099``, with
the app's ``GROQ_BASE_URL=http://localhost:8099``.

What it answers depends on the key: ``stand-in-key-<who>`` works; ``...-rejected-...``,
``...-blocked-...``, ``...-nomodel-...``, ``...-limited-...`` and ``...-down-...`` do what they say.
"""

import json
import sys
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

PREFIX = "stand-in-key-"


def key_of(who: str) -> str:
    return f"{PREFIX}{who}-000000000000"


ANSWERS: dict[str, tuple[int, str, dict[str, str]]] = {
    "rejected": (401, "invalid_api_key", {}),
    "blocked": (400, "blocked_api_access", {}),
    "nomodel": (403, "model_permission_blocked_project", {}),
    "limited": (429, "rate_limit_exceeded", {"retry-after": "7"}),
    "down": (503, "service_unavailable", {}),
}


def none_found(prompt: str) -> str:
    """A reply every prompt of the app accepts far enough: no issue found."""
    return json.dumps({"category": "None", "confidence": 0.9, "rationale": "No issue.",
                       "evidence": [], "results": []})  # fmt: skip


class StandIn(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int = 0, reply: Callable[[str], str] = none_found) -> None:
        super().__init__(("127.0.0.1", port), _Handler)
        self.reply = reply
        self.asked: list[tuple[str, str]] = []  # (key, "check" or "chat"), in order
        self.answers = dict(ANSWERS)  # a test changes how a kind of key is answered

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    def __enter__(self) -> "StandIn":
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self.shutdown()
        self.server_close()


class _Handler(BaseHTTPRequestHandler):
    server: StandIn

    def do_GET(self) -> None:
        if self._refused("check"):
            return
        self._send(200, {"id": self.path.rsplit("/models/", 1)[-1], "object": "model"})

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if self._refused("chat"):
            return
        text = self.server.reply(body["messages"][-1]["content"])
        message = {"role": "assistant", "content": text}
        choice = {"index": 0, "finish_reason": "stop", "message": message}
        self._send(200, {"id": "x", "object": "chat.completion", "created": 0,
                         "model": body["model"], "choices": [choice]})  # fmt: skip

    def _refused(self, what: str) -> bool:
        key = (self.headers["authorization"] or "").removeprefix("Bearer ")
        self.server.asked.append((key, what))
        kind = next((k for k in self.server.answers if f"-{k}-" in key), None)
        if kind is None and key.startswith(PREFIX):
            return False
        status, code, headers = self.server.answers[kind or "rejected"]
        # A provider that repeats the key in its message must not get it into ours.
        self._send(status, {"error": {"message": f"No: {key}", "type": "x", "code": code}}, headers)
        return True

    def _send(self, status: int, body: Any, headers: dict[str, str] | None = None) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_: object) -> None:
        """Quiet."""


if __name__ == "__main__":
    StandIn(int(sys.argv[1])).serve_forever()
