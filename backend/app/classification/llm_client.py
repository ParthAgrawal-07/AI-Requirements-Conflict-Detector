"""The one place that talks to the LLM provider (Keval — US-05, US-60, NFR-38; ADR-31).

Everything that needs a model — the classifier, the brief drafter, clarification questions and
suggestions — goes through :class:`LLMClient`, so timeouts, retries, the budget and output
validation are handled once:

* **Transport** (:class:`LLMTransport`) sends ``(system, user)`` and returns the reply text:
  :class:`GeminiTransport` (primary) and :class:`GroqTransport` (backup) through their official
  SDKs, :class:`FallbackTransport` to switch between them; tests use :class:`FakeTransport`. No
  other provider is supported (ADR-31).
* **Timeout and transport retries** (429, 5xx, network) are the SDKs', configured from settings
  (``LLM_TIMEOUT_SECONDS``, ``LLM_MAX_RETRIES``) for both providers.
* **JSON mode**: :meth:`LLMClient.complete_json` asks the provider for a JSON reply
  (``send_json``: Gemini's ``application/json`` response type, Groq's ``json_object`` format), so
  a reply is at least well-formed JSON and re-asks are spent on content, not syntax.
* **Budget**: every call first asks the :class:`~app.classification.budget.BudgetGuard`.
* **Validation**: :meth:`LLMClient.complete_json` parses the reply into a Pydantic model (the
  same model whose JSON Schema the prompt embeds). An invalid reply is re-asked with the
  validation error; after the last retry it raises :class:`LLMOutputError` — nothing unvalidated
  is ever stored (FR-15).
* **Refusals** (a safety block) raise :class:`LLMRefusedError` and are not retried. An empty or
  cut-off reply is an output problem (:class:`LLMOutputError`), not a refusal.

Requirement text reaches the model only inside the delimited data sections built by
``app.classification.prompting``; this module never builds prompts itself.
"""

import json
import logging
import re
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Protocol, TypeVar, runtime_checkable

from opentelemetry.trace import SpanKind
from pydantic import BaseModel, ValidationError

from app.classification.ai_policy import PROVIDERS, AIPolicy, PolicySource, load_policy
from app.classification.budget import BudgetExceededError, BudgetGuard, UnlimitedBudget
from app.classification.redaction import Redactor
from app.core.config import Effort, get_settings
from app.core.tracing import span

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

# A pair verdict is a few hundred tokens; a one-vs-many reply carries up to
# ``LLM_PAIR_GROUP_SIZE`` (10) of them. A cap, not a cost: unused tokens are not billed, and with
# a prompt it stays under Groq's free 8,000 tokens per minute.
MAX_OUTPUT_TOKENS = 4096
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)

# Gemini 2.5 models think before answering, and thinking tokens count against
# ``max_output_tokens``: under a shared 2,048-token cap a long think left no room for the answer,
# which came back empty and was recorded as a refusal. Thinking now has its own budget (from
# ``LLM_EFFORT``) on top of the answer's tokens.
THINKING_BUDGET: dict[Effort, int] = {
    "low": 1024,
    "medium": 4096,
    "high": 8192,
    "xhigh": 16384,
    "max": 24576,
}
# Other Gemini models have no settable budget but may still think: leave them room as well.
DEFAULT_THINKING_HEADROOM = 8192
# 429 is not retried in the SDK: on the free tier it is usually the *daily* quota ("retry in
# 60,686 s"), and backing off only delays the fall-over to Groq that ADR-31 prescribes for a rate
# limit. Server errors are often momentary, so those are retried first.
RETRY_STATUS_CODES = [500, 502, 503, 504]
GEMINI_API_VERSION = "v1beta"
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"  # llama-3.3-70b-versatile was retired from Groq
_GEMINI_BLOCKED = {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"}


class LLMError(Exception):
    """Base class: the AI layer failed, but the caller's session must carry on (FR-15)."""


class LLMUnavailableError(LLMError):
    """No usable provider (not configured, or it kept failing after the SDK's retries)."""


class LLMPausedError(LLMUnavailableError):
    """The provider did not answer the last calls, so it was not asked (ADR-60). An outage like any
    other to the caller, except that nothing was sent."""


class LLMRateLimitedError(LLMUnavailableError):
    """The provider answers, but not us, for now: a rate limit or a used-up quota.
    ``retry_after`` is how many seconds it asks to wait, when it says so."""

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class LLMRefusedError(LLMError):
    """The model declined the request (a safety block)."""


class ExternalAIDisabledError(LLMRefusedError):
    """The project does not allow this text to go to a provider (ADR-42). Nothing was sent, and
    trying again changes nothing."""


class AIKeyError(LLMRefusedError):
    """The person's own key is missing or Groq does not take it (ADR-57). A refusal, not an outage:
    trying again changes nothing until its owner acts. ``state`` is an ``ai_keys.State`` value."""

    def __init__(self, state: str) -> None:
        super().__init__(f"The Groq key cannot be used: {state}")
        self.state = state


class LLMOutputError(LLMError):
    """The reply was empty, cut off, or did not validate against the schema after re-asks."""


class LLMTransport(Protocol):
    def send(self, system: str, user: str) -> str:
        """Return the model's text reply. Raise :class:`LLMError` subclasses on failure."""
        ...


@runtime_checkable
class JSONTransport(Protocol):
    def send_json(self, system: str, user: str) -> str:
        """Like ``send``, but the provider is told to answer with a JSON object."""
        ...


def model_label(transport: object) -> str:
    """``"<provider>/<model>"`` of the transport that answered last — stored with every AI result
    (ADR-31: record the provider and model)."""
    return str(getattr(transport, "label", type(transport).__name__))


def _send(transport: LLMTransport, system: str, user: str, *, json_output: bool) -> str:
    """JSON mode where the transport supports it; test fakes only implement ``send``."""
    if json_output and isinstance(transport, JSONTransport):
        return transport.send_json(system, user)
    return transport.send(system, user)


def _reason(value: object) -> str:
    """``FinishReason.MAX_TOKENS`` or ``"MAX_TOKENS"`` → ``"MAX_TOKENS"``."""
    return str(getattr(value, "name", value) or "").rsplit(".", 1)[-1].upper()


class GeminiTransport:
    """Google Gemini through the official ``google-genai`` SDK (ADR-31 primary)."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gemini-2.5-flash",
        timeout_seconds: float = 60.0,
        max_retries: int = 2,
        effort: Effort = "low",
    ) -> None:
        from google import genai
        from google.genai import types

        self._types = types
        # v1beta: on API version v1, which the SDK may pick, system instructions, thinking
        # settings and JSON mode are all refused with 400 INVALID_ARGUMENT — every call failed.
        # The SDK's own timeout (milliseconds) and retries on 429/5xx: without them a hung call
        # held a worker indefinitely and a single 503 went straight to the backup provider.
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                api_version=GEMINI_API_VERSION,
                timeout=int(timeout_seconds * 1000),
                retry_options=types.HttpRetryOptions(
                    attempts=max_retries + 1, http_status_codes=RETRY_STATUS_CODES
                ),
            ),
        )
        self._model = model
        self._thinking_budget = THINKING_BUDGET[effort] if model.startswith("gemini-2.5") else None
        self.label = f"gemini/{model}"

    def send(self, system: str, user: str) -> str:
        return self._generate(system, user, json_output=False)

    def send_json(self, system: str, user: str) -> str:
        return self._generate(system, user, json_output=True)

    def _config(self, system: str, *, json_output: bool) -> Any:
        types = self._types
        budget = self._thinking_budget
        return types.GenerateContentConfig(
            system_instruction=system,
            max_output_tokens=MAX_OUTPUT_TOKENS
            + (budget if budget is not None else DEFAULT_THINKING_HEADROOM),
            thinking_config=(
                types.ThinkingConfig(thinking_budget=budget) if budget is not None else None
            ),
            response_mime_type="application/json" if json_output else None,
        )

    def _generate(self, system: str, user: str, *, json_output: bool) -> str:
        from google.genai import errors

        try:
            response = self._client.models.generate_content(
                model=self._model,
                contents=user,
                config=self._config(system, json_output=json_output),
            )
        except errors.ClientError as exc:
            if getattr(exc, "code", None) == 429 or "RESOURCE_EXHAUSTED" in str(exc):
                raise LLMRateLimitedError("Gemini rate limit exceeded") from exc
            raise LLMError(f"Gemini client error {getattr(exc, 'code', '')}".rstrip()) from exc
        except errors.ServerError as exc:
            raise LLMUnavailableError("Gemini server is unavailable") from exc
        except Exception as exc:  # timeouts and network errors surface as httpx exceptions
            raise LLMUnavailableError(f"Gemini transport error: {type(exc).__name__}") from exc

        feedback = getattr(response, "prompt_feedback", None)
        if feedback is not None and getattr(feedback, "block_reason", None):
            raise LLMRefusedError(f"Gemini blocked the prompt: {_reason(feedback.block_reason)}")
        finish = ""
        candidates = getattr(response, "candidates", None) or []
        if candidates:
            finish = _reason(getattr(candidates[0], "finish_reason", None))
            if finish in _GEMINI_BLOCKED:
                raise LLMRefusedError(f"Gemini declined to answer: {finish}")
        text = response.text
        if not text:
            # Not a refusal: the model ran out of tokens or said nothing. The pair is retried
            # later as a failed one; recording it as "refused" was wrong.
            raise LLMOutputError(f"Gemini returned no text (finish reason {finish or 'none'})")
        return str(text)


# Groq's codes for an account it will not serve: the spend limit is reached (documented), or the
# organization is restricted (seen, not documented).
_GROQ_BLOCKED = {"blocked_api_access", "organization_restricted"}


def groq_error(exc: Any) -> LLMError:
    """What a ``groq.APIStatusError`` means for us. Groq's own message is never passed on."""
    status = exc.status_code
    if status == 429:
        return LLMRateLimitedError("Groq rate limit exceeded", retry_after=_retry_after(exc))
    if status == 401:
        return AIKeyError("rejected")
    body = exc.body if isinstance(exc.body, dict) else {}
    detail = body.get("error", body)
    if isinstance(detail, dict) and detail.get("code") in _GROQ_BLOCKED:
        return AIKeyError("blocked")
    if status in (403, 404):  # the organization or project may not use the model, or it is gone
        return AIKeyError("no_model")
    if 400 <= status < 500 and status not in (408, 409, 498):  # 498: Groq has no capacity left
        return LLMError("Groq rejected the request as invalid")
    return LLMUnavailableError("Groq is unavailable")


def _retry_after(exc: Any) -> float | None:
    try:
        return float(exc.response.headers["retry-after"])
    except (AttributeError, KeyError, ValueError):
        return None


class GroqTransport:
    """Groq through the official ``groq`` SDK."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = DEFAULT_GROQ_MODEL,
        timeout_seconds: float = 60.0,
        max_retries: int = 2,
    ) -> None:
        import groq

        self._groq = groq
        self._client = groq.Groq(
            api_key=api_key,
            timeout=timeout_seconds,
            max_retries=max_retries,
        )
        self._model = model
        self.label = f"groq/{model}"

    def send(self, system: str, user: str) -> str:
        return self._complete(system, user, json_output=False)

    def send_json(self, system: str, user: str) -> str:
        return self._complete(system, user, json_output=True)

    def _complete(self, system: str, user: str, *, json_output: bool) -> str:
        errors = self._groq
        extra: dict[str, Any] = {"response_format": {"type": "json_object"}} if json_output else {}
        try:
            with span("ai groq", SpanKind.CLIENT, gen_ai__request__model=self._model):
                response = self._client.chat.completions.create(
                    model=self._model,
                    max_tokens=MAX_OUTPUT_TOKENS,
                    messages=[
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    **extra,
                )
        except errors.APIStatusError as exc:
            raise groq_error(exc) from exc
        except (errors.APIConnectionError, errors.APITimeoutError) as exc:
            raise LLMUnavailableError("Groq is unavailable") from exc

        choice = response.choices[0]
        if getattr(choice, "finish_reason", None) == "refusal":
            raise LLMRefusedError("Groq declined to answer")
        if not choice.message.content:
            raise LLMOutputError(f"Groq returned no text (finish reason {choice.finish_reason})")
        return str(choice.message.content)


class FallbackTransport:
    """Tries the primary transport and switches to backup only on LLMUnavailableError (ADR-31 §2)."""

    def __init__(self, primary: LLMTransport, backup: LLMTransport | None = None) -> None:
        self.primary = primary
        self.backup = backup
        # Which provider answered is kept per thread: the client is shared by the API's request
        # threads, and one request's fall-over must not relabel another's answer (ADR-31).
        self._last = threading.local()

    @property
    def label(self) -> str:
        return str(getattr(self._last, "label", model_label(self.primary)))

    def send(self, system: str, user: str) -> str:
        return self._route(system, user, json_output=False)

    def send_json(self, system: str, user: str) -> str:
        return self._route(system, user, json_output=True)

    def _route(self, system: str, user: str, *, json_output: bool) -> str:
        try:
            reply = _send(self.primary, system, user, json_output=json_output)
            self._last.label = model_label(self.primary)
            return reply
        except LLMUnavailableError as exc:
            if self.backup is None:
                raise
            logger.warning("Primary LLM unavailable (%s), falling back to backup transport", exc)
            reply = _send(self.backup, system, user, json_output=json_output)
            self._last.label = model_label(self.backup)
            return reply


@dataclass
class FakeTransport:
    """Scripted replies for tests: returns ``replies`` in order and records every prompt."""

    replies: list[str]
    calls: list[tuple[str, str]] = field(default_factory=list)
    label: str = "fake/test"

    def send(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        if not self.replies:
            raise LLMUnavailableError("FakeTransport has no more replies")
        return self.replies.pop(0)


UsageSink = Callable[[uuid.UUID | None, str, str, int, int, int | None], None]


def estimate(text: str) -> int:
    """About four characters per token; the transports return text only."""
    return max(1, len(text) // 4) if text else 0


# How each call went, for the system status page (ADR-40): the model and the error, if any.
HealthSink = Callable[[str, Exception | None], None]


def report_health(model: str, error: Exception | None) -> None:
    """A refusal or an unusable reply still is a provider that works; being unreachable is not. A
    rate limit and a refused key are one person's (ADR-57): they say nothing about the provider and
    stand on that person's key. The error's message is never stored."""
    from app.services.system_status import Component, State, report

    if isinstance(error, LLMRateLimitedError | AIKeyError):
        return
    if error is None or isinstance(error, LLMRefusedError | LLMOutputError):
        report(Component.AI, State.OPERATIONAL, model)
    elif isinstance(error, LLMUnavailableError):
        report(Component.AI, State.UNAVAILABLE, "The AI provider does not answer.")
    else:
        report(Component.AI, State.UNAVAILABLE, "The AI provider rejects the request.")


def _allowed(transport: LLMTransport, policy: AIPolicy) -> LLMTransport | None:
    """The part of ``transport`` the project allows: all of it, one provider, or nothing."""
    if not policy.external:
        return None

    def fine(candidate: LLMTransport | None) -> bool:
        # A transport of ours is labelled "<provider>/<model>"; tests' fakes name no provider.
        provider = model_label(candidate).split("/", 1)[0]
        return candidate is not None and (provider not in PROVIDERS or provider in policy.providers)

    if isinstance(transport, FallbackTransport):
        if fine(transport.primary) and (transport.backup is None or fine(transport.backup)):
            return transport
        return next((part for part in (transport.primary, transport.backup) if fine(part)), None)
    return transport if fine(transport) else None


class LLMClient:
    def __init__(
        self,
        transport: LLMTransport,
        budget: BudgetGuard | None = None,
        usage: UsageSink | None = None,
        health: HealthSink | None = None,
        policy: PolicySource | None = None,
    ) -> None:
        self._transport = transport
        self._budget = budget or UnlimitedBudget()
        self._usage = usage
        self._health = health
        self._policy = policy
        # Per thread, like FallbackTransport's label: a project's policy can pick the provider.
        self._used = threading.local()
        self.calls = 0  # requests sent, for analysis-run accounting (llm_calls)

    @property
    def model(self) -> str:
        """``"<provider>/<model>"`` that answered this thread's last call (e.g.
        ``gemini/gemini-2.5-flash``, or ``groq/…`` after a fall-over)."""
        return model_label(getattr(self._used, "transport", self._transport))

    def complete_text(self, system: str, user: str, *, project_id: uuid.UUID | None = None) -> str:
        """A plain-text reply (the brief drafter validates its own JSON)."""
        return self._call(system, user, project_id=project_id, json_output=False)

    def _note(
        self,
        project_id: uuid.UUID | None,
        status: str,
        tokens_in: int,
        tokens_out: int,
        started: float | None = None,
    ) -> None:
        if self._usage is not None:
            took = None if started is None else round((time.monotonic() - started) * 1000)
            self._usage(project_id, self.model, status, tokens_in, tokens_out, took)

    def complete_json(
        self,
        system: str,
        user: str,
        output: type[T],
        *,
        project_id: uuid.UUID | None = None,
        retries: int = 1,
    ) -> T:
        """A reply validated into ``output``. An invalid reply is re-asked with the validation
        error, up to ``retries`` times (the classifier uses 3, US-05); after that
        :class:`LLMOutputError`."""
        prompt = user
        while True:
            reply = self._call(system, prompt, project_id=project_id, json_output=True)
            try:
                return _parse(reply, output)
            except (ValueError, ValidationError) as error:
                if retries <= 0:
                    raise LLMOutputError(f"Invalid model output: {_short(error)}") from error
                retries -= 1
                logger.info("LLM reply did not validate (%s); asking again", type(error).__name__)
                prompt = (
                    f"{user}\n\nYour previous reply was not valid: {_short(error)}\n"
                    "Reply again with only the JSON object that matches the schema."
                )

    def as_draft_llm(self, project_id: uuid.UUID | None = None) -> Callable[[str, str], str]:
        """The ``(system, user) -> text`` callable ``app.context.drafter.BriefDrafter`` takes."""
        return lambda system, user: self.complete_text(system, user, project_id=project_id)

    def _call(
        self, system: str, user: str, *, project_id: uuid.UUID | None, json_output: bool
    ) -> str:
        policy = self._policy(project_id) if self._policy is not None else None
        transport = self._transport if policy is None else _allowed(self._transport, policy)
        if transport is None:
            raise ExternalAIDisabledError("External AI is switched off for this project")
        self._used.transport = transport
        redactor = Redactor(policy.terms) if policy is not None and policy.redact else None
        if redactor is not None:
            system, user = redactor.hide(system), redactor.hide(user)
        try:
            self._budget.reserve(project_id)
        except BudgetExceededError:
            self._note(project_id, "blocked", 0, 0)
            raise
        self.calls += 1
        tokens_in = estimate(system + user) if self._usage is not None else 0
        started = time.monotonic()
        try:
            reply = _send(transport, system, user, json_output=json_output)
        except (LLMRateLimitedError, LLMPausedError, AIKeyError):
            # The provider did no work, so it counts towards nothing. It stands on the key, or for
            # a pause on the breaker.
            self._budget.release(project_id)
            raise
        except Exception as exc:
            self._note(project_id, "failed", tokens_in, 0, started)
            if self._health is not None:
                self._health(self.model, exc)
            raise
        if self._health is not None:
            self._health(self.model, None)
        if self._usage is not None:
            self._note(project_id, "ok", tokens_in, estimate(reply), started)
        return reply if redactor is None else redactor.restore(reply, in_json=json_output)


def _parse(reply: str, output: type[T]) -> T:
    text = _FENCE.sub("", reply.strip()).strip()
    data: Any = json.loads(text)
    return output.model_validate(data)


def _short(error: Exception) -> str:
    return str(error).splitlines()[0][:300] if str(error) else type(error).__name__


def get_llm_client(user_id: uuid.UUID | None, project_id: uuid.UUID) -> LLMClient | None:
    """The AI for work ``user_id`` started in the project, on that person's own Groq key (ADR-57).
    ``None`` when they have no key that works: rules only, and ``ai_keys.state_for`` says why.

    There is no other key to fall back on. The key is opened for each call (``OwnKeyTransport``),
    so removing it stops work that is already running."""
    from app.classification.budget import get_budget_guard
    from app.classification.own_key import OwnKeyTransport
    from app.core.database import session_scope
    from app.services import ai_keys
    from app.services.llm_usage import record

    if user_id is None:
        return None
    with session_scope() as db:
        if ai_keys.state_for(db, user_id, project_id) not in ai_keys.USABLE:
            return None
    transport = OwnKeyTransport(user_id)
    return LLMClient(transport, get_budget_guard(), record, report_health, load_policy)


@lru_cache
def get_benchmark_client() -> LLMClient | None:
    """The client of the benchmark (``eval/``), on the keys of the environment; ``None`` without
    one. Never for a person's work: that runs on their own key, see :func:`get_llm_client`."""
    settings = get_settings()

    gemini_key = settings.gemini_api_key or settings.llm_api_key
    gemini_key_val = gemini_key.get_secret_value() if gemini_key else ""

    groq_key = settings.groq_api_key or (
        settings.llm_api_key if settings.llm_provider == "groq" else None
    )
    groq_key_val = groq_key.get_secret_value() if groq_key else ""

    def groq() -> GroqTransport:
        return GroqTransport(
            api_key=groq_key_val,
            model=settings.groq_model,
            timeout_seconds=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
        )

    primary: LLMTransport | None = None
    backup: LLMTransport | None = None
    if settings.llm_provider == "gemini":
        if gemini_key_val:
            primary = GeminiTransport(
                api_key=gemini_key_val,
                model=settings.gemini_model,
                timeout_seconds=settings.llm_timeout_seconds,
                max_retries=settings.llm_max_retries,
                effort=settings.llm_effort,
            )
            if groq_key_val and settings.llm_fallback_provider == "groq":
                backup = groq()
        elif groq_key_val:
            primary = groq()  # ADR-31 §3: no Gemini key, a Groq key: Groq is the only provider
    elif groq_key_val:  # llm_provider == "groq"
        primary = groq()

    if primary is None:
        return None

    transport: LLMTransport = FallbackTransport(primary, backup) if backup is not None else primary
    from app.classification.budget import get_budget_guard
    from app.services.llm_usage import record

    return LLMClient(transport, get_budget_guard(), record, report_health, load_policy)
