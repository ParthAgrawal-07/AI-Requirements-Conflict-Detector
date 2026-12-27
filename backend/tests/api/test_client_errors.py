"""The web app reports its own crashes, without a word of what people wrote (NFR-14, ADR-68)."""

import logging
from typing import Any

import pytest
import sentry_sdk
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.api.client_errors import REPORTS_PER_MINUTE
from app.core import error_reporting
from app.core.config import get_settings

URL = "/api/v1/client-errors"
FRAME = {"file": "/assets/index-Ab_1.js", "function": "draw", "line": 1, "column": 234}
REPORT = {
    "type": "TypeError",
    "kind": "page",
    "page": "/w/:workspaceId/p/:projectId/map",
    "frames": [FRAME, {**FRAME, "function": "", "column": 99}],
}


def test_a_crash_is_one_line_in_the_log(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR):
        assert client.post(URL, json=REPORT).status_code == 204
    assert [record.getMessage() for record in caplog.records] == [
        "Web app: TypeError (page) on /w/:workspaceId/p/:projectId/map"
        " at draw index-Ab_1.js:1:234 < ? index-Ab_1.js:1:99"
    ]


def test_an_id_in_the_page_is_taken_out(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    page = "/w/0b1f5a52-6a52-4a3f-9d0e-0c6a4d3f1a11/members/42"
    client.post(URL, json={**REPORT, "page": page, "frames": []})
    assert "on /w/:id/members/:id at unknown" in caplog.text


@pytest.mark.parametrize(
    "change",
    [
        {"type": "The vault code is 4711"},
        {"type": "TypeError\nforged log line"},
        {"page": "/w/1?q=the vault code"},
        {"page": "https://elsewhere.example/"},
        {"frames": [{**FRAME, "file": "https://elsewhere.example/a.js"}]},
        {"frames": [{**FRAME, "file": "/assets/../../etc/passwd.js"}]},
        {"frames": [{**FRAME, "function": "read the vault"}]},
        {"frames": [FRAME] * 31},
        {"message": "Cannot read 'The vault code is 4711'"},
    ],
)
def test_there_is_no_room_for_text(client: TestClient, change: dict[str, Any]) -> None:
    assert client.post(URL, json={**REPORT, **change}).status_code == 422


def test_a_flood_is_cut_off(client: TestClient) -> None:
    answers = [client.post(URL, json=REPORT).status_code for _ in range(REPORTS_PER_MINUTE + 1)]
    assert answers == [204] * REPORTS_PER_MINUTE + [429]


def test_sentry_gets_it_when_it_is_switched_on(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[Any] = []
    monkeypatch.setattr(sentry_sdk, "capture_event", sent.append)
    client.post(URL, json=REPORT)
    assert sent == []

    settings = get_settings().model_copy(update={"sentry_dsn": SecretStr("https://k@s.invalid/1")})
    monkeypatch.setattr(error_reporting, "get_settings", lambda: settings)
    client.post(URL, json=REPORT)
    event = error_reporting.scrub(sent[0])
    assert (event["platform"], event["transaction"]) == ("javascript", REPORT["page"])
    (error,) = event["exception"]["values"]
    assert (error["type"], error["value"]) == ("TypeError", error_reporting.REMOVED)
    assert [f["colno"] for f in error["stacktrace"]["frames"]] == [99, 234]  # innermost last
