"""What leaves for Sentry says where an error happened, never what it was about (NFR-14, ADR-45)."""

import json
import logging
from collections.abc import Iterator

import pytest
import sentry_sdk
from pydantic import SecretStr
from sentry_sdk.transport import Transport

from app.core import error_reporting
from app.core.config import get_settings
from app.core.logging import request_id_var

SECRET = "The vault code is 4711"  # noqa: S105 — stands for requirement text


class Recorder(Transport):
    sent: list[str] = []

    def capture_envelope(self, envelope: sentry_sdk.envelope.Envelope) -> None:
        self.sent.append(envelope.serialize().decode())


@pytest.fixture
def reporting(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    real = sentry_sdk.init
    monkeypatch.setattr(sentry_sdk, "init", lambda **options: real(transport=Recorder, **options))
    settings = get_settings().model_copy(
        update={"sentry_dsn": SecretStr("https://key@sentry.invalid/1"), "release": "abc123"}
    )
    Recorder.sent = []
    assert error_reporting.configure_error_reporting(settings, service="api")
    yield Recorder.sent
    sentry_sdk.get_client().close()
    sentry_sdk.get_global_scope().set_client(None)


def test_nothing_is_reported_without_an_address() -> None:
    settings = get_settings().model_copy(update={"sentry_dsn": None})
    assert error_reporting.configure_error_reporting(settings, service="api") is False


def test_an_error_leaves_without_its_content(reporting: list[str]) -> None:
    def analyse(requirement: str) -> None:
        logging.getLogger("app.test").warning("Reading %s", requirement)
        raise ValueError(f"cannot read {requirement!r}")

    token = request_id_var.set("req-12345678")
    try:
        try:
            analyse(SECRET)
        except ValueError:
            logging.getLogger("app.test").exception("Analysis of %s failed", SECRET)
        logging.getLogger("app.test").error("Only logged: %s", SECRET)
        sentry_sdk.flush()
    finally:
        request_id_var.reset(token)

    everything = "\n".join(reporting)
    assert SECRET not in everything
    (event,) = [
        json.loads(line)
        for line in everything.splitlines()
        if line.startswith('{"') and '"exception"' in line
    ]
    (error,) = event["exception"]["values"]
    assert (error["type"], error["value"]) == ("ValueError", error_reporting.REMOVED)
    assert error["stacktrace"]["frames"][-1]["function"] == "analyse"
    assert event["tags"] == {"request_id": "req-12345678"}
    assert (event["release"], event["environment"]) == ("abc123", get_settings().environment.value)
    assert not {"request", "user", "breadcrumbs", "extra", "contexts", "logentry"} & set(event)
