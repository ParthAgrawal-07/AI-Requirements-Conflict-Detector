"""Posting one message to an address somebody typed (ADR-53).

The server must not become a way into the private network (server-side request forgery), so:

* only ``https`` on the usual ports, and no user name or password in the address;
* the name is resolved **here**, every address it has must be a public one, and the connection goes
  to exactly the address that was checked, so a name cannot change its mind in between;
* redirects are not followed;
* what the receiver answers is never read or shown, only its status number.

``WEBHOOK_INTERNAL_HOSTS`` names the hosts an operator trusts all the same, for example a chat
server in the same network.
"""

import contextlib
import http.client
import ipaddress
import json
import logging
import re
import socket
import ssl
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import SplitResult, urlsplit

from app.core.config import get_settings
from app.models.webhook import DISCORD, SLACK, TEAMS
from app.webhooks import secrets

logger = logging.getLogger(__name__)

MAX_URL = 2000
PORTS = (443, 8443)
STEP_SECONDS = 5.0  # connecting, and each wait for the receiver
TOTAL_SECONDS = 12.0  # everything after the name is resolved
NAT64 = ipaddress.ip_network("64:ff9b::/96")

NOT_ALLOWED = "This address is not allowed. It must be a public https address."
NOT_FOUND = "The address could not be found."
NO_CONNECTION = "The other app could not be reached."
NO_ANSWER = "The other app did not answer in time."
BAD_CERTIFICATE = "The other app's security certificate is not valid."
MOVED = "The other app redirected the message. Enter its final address."
UNREADABLE = "The address can no longer be read. Enter it again."


class AddressError(ValueError):
    """The address is refused; the message says why, in words for the person who typed it."""


@dataclass(frozen=True)
class Message:
    """Everything needed to send, so sending needs no database."""

    webhook_id: uuid.UUID
    secret_version: int
    kind: str
    url: str | None
    event_id: uuid.UUID
    body: dict[str, Any]


@dataclass(frozen=True)
class Result:
    ok: bool
    status: int | None = None
    error: str | None = None
    retry: bool = False  # it may work later
    retry_after: int | None = None  # seconds the receiver asked for


# ── the address ──────────────────────────────────────────────────────────────
def _internal(host: str) -> bool:
    return host in get_settings().webhook_internal_hosts


def check_url(url: str) -> SplitResult:
    """Refuse what is wrong on its face. Where the name leads is checked at every sending."""
    if len(url) > MAX_URL or not re.fullmatch(r"https?://[\x21-\x7e]+", url, re.IGNORECASE):
        raise AddressError("Enter the whole address, starting with https://")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise AddressError("This is not a complete web address") from None
    host = parts.hostname or ""
    if not host:
        raise AddressError("This is not a complete web address")
    if parts.username is not None or parts.password is not None:
        raise AddressError("The address must not contain a user name or a password")
    if _internal(host):
        return parts
    if parts.scheme.lower() != "https":
        raise AddressError("The address must start with https://")
    if port not in (None, *PORTS):
        raise AddressError("Only the ports 443 and 8443 can be used")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        if "." not in host or host.endswith((".local", ".internal", ".localhost")):
            raise AddressError(NOT_ALLOWED) from None
    else:
        if not is_public(literal):
            raise AddressError(NOT_ALLOWED)
    return parts


def is_public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(address, ipaddress.IPv6Address):
        inner = address.ipv4_mapped or address.sixtofour
        if inner is None and address in NAT64:
            inner = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
        if inner is not None:
            return is_public(inner)
    return address.is_global and not address.is_multicast and not address.is_reserved


def resolve(host: str, port: int) -> str:
    """One address of ``host`` to connect to. Raises :class:`AddressError` when any is private."""
    found = [str(info[4][0]) for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    if not found:
        raise OSError("no address")
    if not _internal(host) and not all(
        is_public(ipaddress.ip_address(address.partition("%")[0])) for address in found
    ):
        raise AddressError(NOT_ALLOWED)
    return found[0]


# ── what each app understands ────────────────────────────────────────────────
def _payload(message: Message) -> dict[str, Any]:
    body = message.body
    title, project = str(body["title"]), str(body["project"]["name"])
    url = body.get("url")
    if message.kind == SLACK:  # also Mattermost and Rocket.Chat
        link = f"\n<{url}|Open in CohereSpace>" if url else ""
        return {"text": f"*{_slack(project)}*: {_slack(title)}{link}"}
    if message.kind == DISCORD:
        link = f"\n{url}" if url else ""
        # No name in a title may turn into a mention of everybody in the channel.
        return {"content": f"{project}: {title}{link}"[:2000], "allowed_mentions": {"parse": []}}
    if message.kind == TEAMS:
        card: dict[str, Any] = {
            "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
            "type": "AdaptiveCard",
            "version": "1.4",
            "body": [
                {"type": "TextBlock", "text": _plain(project), "weight": "Bolder", "wrap": True},
                {"type": "TextBlock", "text": _plain(title), "wrap": True},
            ],
        }
        if url:
            card["actions"] = [
                {"type": "Action.OpenUrl", "title": "Open in CohereSpace", "url": url}
            ]
        content_type = "application/vnd.microsoft.card.adaptive"
        return {
            "type": "message",
            "attachments": [{"contentType": content_type, "contentUrl": None, "content": card}],
        }
    return body


def _slack(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _plain(text: str) -> str:
    """Adaptive cards read Markdown: a name must not become a link."""
    return re.sub(r"([\\\[\]*_`])", r"\\\1", text)


# ── the request ──────────────────────────────────────────────────────────────
class _Pinned(http.client.HTTPConnection):
    """Connects to the address that was checked, and shows the name in TLS and ``Host``."""

    def __init__(self, host: str, port: int, address: str, *, tls: bool) -> None:
        super().__init__(host, port, timeout=STEP_SECONDS)
        self.default_port = 443 if tls else 80
        self._address, self._tls = address, tls

    def connect(self) -> None:
        self.sock = socket.create_connection((self._address, self.port), STEP_SECONDS)
        if self._tls:
            context = ssl.create_default_context()
            self.sock = context.wrap_socket(self.sock, server_hostname=self.host)

    def abort(self) -> None:
        """End it from another thread: a receiver that answers one byte at a time never times
        out by itself."""
        sock = self.sock
        if sock is not None:
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)


def send(message: Message) -> Result:
    """Post it once. Never raises."""
    if message.url is None:
        return Result(ok=False, error=UNREADABLE)
    try:
        parts = check_url(message.url)
        tls = parts.scheme.lower() == "https"
        host, port = parts.hostname or "", parts.port or (443 if tls else 80)
        address = resolve(host, port)
    except AddressError as error:
        return Result(ok=False, error=str(error))
    except (OSError, UnicodeError):
        return Result(ok=False, error=NOT_FOUND, retry=True)

    data = json.dumps(_payload(message), ensure_ascii=False, separators=(",", ":")).encode()
    timestamp = int(time.time())
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "User-Agent": "CohereSpace-Webhooks/1",
        "webhook-id": str(message.event_id),
        "webhook-timestamp": str(timestamp),
        "webhook-signature": secrets.sign(
            message.webhook_id, message.secret_version, str(message.event_id), timestamp, data
        ),
    }
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    connection = _Pinned(host, port, address, tls=tls)
    deadline = threading.Timer(TOTAL_SECONDS, connection.abort)
    deadline.daemon = True
    deadline.start()
    try:
        connection.request("POST", target, body=data, headers=headers)
        response = connection.getresponse()
        return _judge(response.status, response.getheader("Retry-After"))
    except ssl.SSLCertVerificationError:
        return Result(ok=False, error=BAD_CERTIFICATE, retry=True)
    except TimeoutError:
        return Result(ok=False, error=NO_ANSWER, retry=True)
    except (OSError, http.client.HTTPException, ValueError):
        return Result(ok=False, error=NO_CONNECTION, retry=True)
    finally:
        deadline.cancel()
        connection.close()


def _judge(status: int, retry_after: str | None) -> Result:
    if 200 <= status < 300:
        return Result(ok=True, status=status)
    if 300 <= status < 400:
        return Result(ok=False, status=status, error=MOVED)
    later = status in (408, 425, 429) or status >= 500
    wait = (
        int(retry_after)
        if retry_after and retry_after.isascii() and retry_after.isdigit()
        else None
    )
    return Result(
        ok=False,
        status=status,
        error=f"The other app refused the message (status {status}).",
        retry=later,
        retry_after=wait if later else None,
    )
