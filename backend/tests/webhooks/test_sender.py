"""Where a message may go, and what arrives there (ADR-53)."""

import base64
import hashlib
import hmac
import ipaddress
import json
import socket
import time
import uuid
from collections.abc import Callable
from threading import Thread
from typing import Any

import pytest

from app.core.config import get_settings
from app.webhooks import secrets, sender
from app.webhooks.sender import AddressError, Message, Result, check_url, is_public, send
from tests.webhooks.conftest import Receiver

BODY = {
    "title": "Riya <b> merged RCR-3 & more [x](http://evil.example)",
    "url": "https://app.example/w/1",
    "project": {"id": "p", "name": "Bank <1>"},
}


def message(url: str | None, kind: str = "json") -> Message:
    return Message(uuid.uuid4(), 1, kind, url, uuid.uuid4(), BODY)


@pytest.mark.parametrize(
    "url",
    [
        "http://hooks.example.com/x",
        "ftp://hooks.example.com/x",
        "https://",
        "https:///path",
        "https://user:secret@hooks.example.com/x",
        "https://hooks.example.com:22/x",
        "https://hooks.example.com:99999/x",
        "https://hooks.example.com/a b",
        "https://hooks.example.com/a\r\nX-Header: 1",
        "https://localhost/x",
        "https://redis:443/x",
        "https://metadata.google.internal/x",
        "https://127.0.0.1/x",
        "https://10.1.2.3/x",
        "https://169.254.169.254/latest/meta-data",
        "https://[::1]/x",
        "https://[::ffff:10.0.0.1]/x",
        "https://hooks.example.com/" + "x" * 2000,
    ],
)
def test_an_address_that_is_not_a_public_https_one_is_refused(url: str) -> None:
    with pytest.raises(AddressError):
        check_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://hooks.slack.com/services/T0/B0/abc",
        "https://hooks.example.com:8443/a?sig=%2F1",
        "https://93.184.216.34/x",
    ],
)
def test_a_public_https_address_is_accepted(url: str) -> None:
    assert check_url(url).geturl() == url


@pytest.mark.parametrize(
    ("address", "public"),
    [
        ("93.184.216.34", True),
        ("2606:4700::1111", True),
        ("192.168.1.1", False),
        ("100.64.0.1", False),
        ("0.0.0.0", False),  # noqa: S104
        ("224.0.0.1", False),
        ("fe80::1", False),
        ("fd00::1", False),
        ("::ffff:127.0.0.1", False),
        ("64:ff9b::7f00:1", False),
        ("64:ff9b::5db8:d822", True),
        ("2002:7f00:1::", False),
    ],
)
def test_which_addresses_are_public(address: str, public: bool) -> None:
    assert is_public(ipaddress.ip_address(address)) is public


def _names(*addresses: str) -> Callable[..., Any]:
    return lambda host, port, **_: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in addresses
    ]


def test_a_public_name_that_leads_inside_is_not_called(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[Any] = []
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: called.append(a))
    for addresses in (["10.0.0.5"], ["93.184.216.34", "10.0.0.5"]):
        monkeypatch.setattr(socket, "getaddrinfo", _names(*addresses))
        result = send(message("https://hooks.example.com/x"))
        assert result == Result(ok=False, error=sender.NOT_ALLOWED)
    assert called == []


def test_the_connection_goes_to_the_address_that_was_checked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called: list[Any] = []

    def connect(address: tuple[str, int], timeout: float) -> Any:
        called.append(address)
        raise ConnectionRefusedError

    monkeypatch.setattr(socket, "getaddrinfo", _names("93.184.216.34"))
    monkeypatch.setattr(socket, "create_connection", connect)

    result = send(message("https://hooks.example.com:8443/x"))

    assert called == [("93.184.216.34", 8443)]
    assert result == Result(ok=False, error=sender.NO_CONNECTION, retry=True)


def test_a_name_nobody_knows_is_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
    def unknown(*_: object, **__: object) -> Any:
        raise socket.gaierror

    monkeypatch.setattr(socket, "getaddrinfo", unknown)
    assert send(message("https://hooks.example.com/x")) == Result(
        ok=False, error=sender.NOT_FOUND, retry=True
    )


def test_the_receiver_can_check_the_signature(receiver: Receiver) -> None:
    sent = message(receiver.url)

    assert send(sent) == Result(ok=True, status=200)

    path, headers, raw = receiver.got[0]
    assert path == "/hook?key=1"
    assert json.loads(raw) == BODY
    assert headers["webhook-id"] == str(sent.event_id)
    assert abs(int(headers["webhook-timestamp"]) - time.time()) < 5
    key = base64.b64decode(secrets.signing_secret(sent.webhook_id, 1).removeprefix("whsec_"))
    signed = f"{headers['webhook-id']}.{headers['webhook-timestamp']}.".encode() + raw
    expected = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    assert headers["webhook-signature"] == f"v1,{expected}"


def test_each_app_gets_the_form_it_reads(receiver: Receiver) -> None:
    for kind in ("slack", "discord", "teams"):
        assert send(message(receiver.url, kind)).ok
    slack, discord, teams = receiver.bodies

    assert slack == {
        "text": "*Bank &lt;1&gt;*: Riya &lt;b&gt; merged RCR-3 &amp; more [x](http://evil.example)"
        "\n<https://app.example/w/1|Open in CohereSpace>"
    }
    assert discord["allowed_mentions"] == {"parse": []}
    assert discord["content"].startswith("Bank <1>: Riya")
    card = teams["attachments"][0]["content"]
    assert card["body"][1]["text"] == r"Riya <b> merged RCR-3 & more \[x\](http://evil.example)"
    assert card["actions"][0]["url"] == "https://app.example/w/1"


@pytest.mark.parametrize(
    ("status", "headers", "retry", "wait"),
    [
        (302, {"Location": "http://127.0.0.1/"}, False, None),
        (404, {}, False, None),
        (429, {"Retry-After": "90"}, True, 90),
        (503, {"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}, True, None),
    ],
)
def test_what_is_worth_trying_again(
    receiver: Receiver, status: int, headers: dict[str, str], retry: bool, wait: int | None
) -> None:
    receiver.answers = [(status, headers)]

    result = send(message(receiver.url))

    assert (result.ok, result.status) == (False, status)
    assert (result.retry, result.retry_after) == (retry, wait)
    assert len(receiver.got) == 1  # a redirect is not followed


def test_an_answer_that_never_ends_is_cut_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sender, "TOTAL_SECONDS", 0.4)
    monkeypatch.setattr(get_settings(), "webhook_internal_hosts", ["127.0.0.1"])
    server = socket.create_server(("127.0.0.1", 0))

    def drip() -> None:
        connection, _ = server.accept()
        with connection:
            try:
                while True:
                    connection.sendall(b"H")
                    time.sleep(0.05)
            except OSError:
                pass

    Thread(target=drip, daemon=True).start()
    started = time.monotonic()
    result = send(message(f"http://127.0.0.1:{server.getsockname()[1]}/"))
    server.close()

    assert not result.ok and result.retry
    assert time.monotonic() - started < 3


def test_a_stored_address_needs_the_server_key(monkeypatch: pytest.MonkeyPatch) -> None:
    from pydantic import SecretStr

    sealed = secrets.seal("https://hooks.slack.com/services/T0/B0/abc")
    assert "slack" not in sealed
    assert secrets.unseal(sealed) == "https://hooks.slack.com/services/T0/B0/abc"

    monkeypatch.setattr(get_settings(), "join_code_pepper", SecretStr("another" * 6))
    assert secrets.unseal(sealed) is None
    assert send(message(None)).error == sender.UNREADABLE
