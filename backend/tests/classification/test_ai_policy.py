"""What leaves the system for an AI provider (Parth — NFR-14, ADR-42)."""

import json
import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.classification.ai_policy import AIPolicy, external_ai_allowed, policy_of
from app.classification.budget import CountingBudget
from app.classification.llm_client import (
    ExternalAIDisabledError,
    FallbackTransport,
    LLMClient,
    LLMUnavailableError,
)
from app.classification.redaction import Redactor
from app.models import Project

PROJECT = uuid.uuid4()


@pytest.mark.unit
class TestRedactor:
    @pytest.mark.parametrize(
        ("text", "hidden"),
        [
            ("Mail ana.shah+srs@example.co.in today", "Mail [EMAIL_1] today"),
            ("Call +91 98250 12345 or (415) 555-0134", "Call [PHONE_1] or [PHONE_2]"),
            ("Card 4111 1111 1111 1111 is refused", "Card [CARD_1] is refused"),
            ("Pay to DE89 3704 0044 0532 0130 00 only", "Pay to [IBAN_1] only"),
            ("key AKIA" + "IOSFODNN7EXAMPLE leaked", "key [SECRET_1] leaked"),
        ],
    )
    def test_hides_and_restores(self, text: str, hidden: str) -> None:
        redactor = Redactor()
        assert redactor.hide(text) == hidden
        assert redactor.restore(hidden, in_json=False) == text

    @pytest.mark.parametrize(
        "text",
        [
            "The system shall store at least 1000000000 records for 10 years.",
            "REQ-2024-0012-0034: respond within 200-300 ms on port 8080 (v1.2.3.4).",
            "Order numbers have 16 digits, for example 1234 5678 9012 3456.",
            "The service listens on 192.168.10.20 from 2026-12-22 10:15:00.",
            "Accounts are locked after 5 failed logins in 15 minutes.",
        ],
    )
    def test_leaves_requirements_alone(self, text: str) -> None:
        assert Redactor().hide(text) == text

    def test_the_same_detail_gets_the_same_placeholder(self) -> None:
        redactor = Redactor()
        assert redactor.hide("a@x.io b@x.io a@x.io") == "[EMAIL_1] [EMAIL_2] [EMAIL_1]"
        assert redactor.hide("again a@x.io") == "again [EMAIL_1]"
        assert redactor.replaced == 2

    def test_project_terms_whole_words_any_case_longest_first(self) -> None:
        redactor = Redactor(["Falcon", "Project Falcon", " "])
        assert (
            redactor.hide("Project Falcon, FALCON and falconry")
            == "[TERM_1], [TERM_2] and falconry"
        )

    def test_a_restored_value_keeps_json_valid(self) -> None:
        redactor = Redactor(['ACME "North"'])
        reply = json.dumps({"why": redactor.hide('ACME "North" wants it')})
        assert json.loads(redactor.restore(reply, in_json=True)) == {"why": 'ACME "North" wants it'}


class Provider:
    def __init__(self, label: str, reply: str = "{}", down: bool = False) -> None:
        self.label, self.reply, self.down = label, reply, down
        self.seen: list[str] = []

    def send(self, system: str, user: str) -> str:
        self.seen.append(f"{system}|{user}")
        if self.down:
            raise LLMUnavailableError("down")
        return self.reply


def client(transport: Any, policy: AIPolicy, **options: Any) -> LLMClient:
    return LLMClient(transport, policy=lambda _project: policy, **options)


@pytest.mark.unit
class TestClient:
    def test_local_only_sends_nothing_and_costs_nothing(self) -> None:
        provider, budget = Provider("gemini/x"), CountingBudget(1)
        with pytest.raises(ExternalAIDisabledError):
            client(provider, AIPolicy(external=False), budget=budget).complete_text(
                "s", "u", project_id=PROJECT
            )
        assert provider.seen == []
        assert budget.remaining(PROJECT) == 1

    def test_the_provider_never_sees_what_was_hidden_and_people_get_it_back(self) -> None:
        provider = Provider("gemini/x", reply="Ask [EMAIL_1]")
        found = client(provider, AIPolicy(terms=("Falcon",))).complete_text(
            "Falcon rules", "Falcon: ana@example.com", project_id=PROJECT
        )
        assert provider.seen == ["[TERM_1] rules|[TERM_1]: [EMAIL_1]"]
        assert found == "Ask ana@example.com"

    def test_redaction_can_be_switched_off(self) -> None:
        provider = Provider("gemini/x")
        client(provider, AIPolicy(redact=False)).complete_text("s", "a@x.io", project_id=PROJECT)
        assert provider.seen == ["s|a@x.io"]

    @pytest.mark.parametrize(
        ("allowed", "asked", "model"),
        [
            ({"gemini", "groq"}, "gemini", "gemini/x"),
            ({"gemini"}, "gemini", "gemini/x"),
            ({"groq"}, "groq", "groq/y"),
        ],
    )
    def test_only_allowed_providers_are_asked(
        self, allowed: set[str], asked: str, model: str
    ) -> None:
        providers = {"gemini": Provider("gemini/x"), "groq": Provider("groq/y")}
        used = client(
            FallbackTransport(providers["gemini"], providers["groq"]),
            AIPolicy(providers=frozenset(allowed)),
        )
        used.complete_text("s", "u", project_id=PROJECT)
        assert {name for name, provider in providers.items() if provider.seen} == {asked}
        assert used.model == model

    def test_no_fall_over_to_a_provider_that_is_not_allowed(self) -> None:
        gemini, groq = Provider("gemini/x", down=True), Provider("groq/y")
        with pytest.raises(LLMUnavailableError):
            client(
                FallbackTransport(gemini, groq), AIPolicy(providers=frozenset({"gemini"}))
            ).complete_text("s", "u", project_id=PROJECT)
        assert groq.seen == []

    def test_no_allowed_provider_is_local_only(self) -> None:
        with pytest.raises(ExternalAIDisabledError):
            client(Provider("groq/y"), AIPolicy(providers=frozenset({"gemini"}))).complete_text(
                "s", "u", project_id=PROJECT
            )

    def test_a_policy_that_cannot_be_read_sends_nothing(self) -> None:
        provider = Provider("gemini/x")

        def broken(_project: uuid.UUID | None) -> AIPolicy:
            raise ConnectionError("database down")

        with pytest.raises(ConnectionError):
            LLMClient(provider, policy=broken).complete_text("s", "u", project_id=PROJECT)
        assert provider.seen == []


def test_the_policy_is_the_projects(db_session: Session, project: Project) -> None:
    assert policy_of(db_session, project.id) == AIPolicy()
    assert external_ai_allowed(db_session, project.id)
    project.ai_providers, project.ai_redacted_terms = ["groq"], ["Falcon"]
    db_session.flush()
    assert policy_of(db_session, project.id) == AIPolicy(
        providers=frozenset({"groq"}), terms=("Falcon",)
    )
    project.ai_external_enabled = False
    db_session.flush()
    assert not external_ai_allowed(db_session, project.id)


@pytest.mark.unit
def test_the_production_client_applies_the_stored_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.classification import ai_policy, llm_client
    from app.core.config import get_settings

    monkeypatch.setattr(
        llm_client, "GeminiTransport", lambda **_: SimpleNamespace(label="gemini/x", send=None)
    )
    from pydantic import SecretStr

    monkeypatch.setattr(get_settings(), "gemini_api_key", SecretStr("k"))
    monkeypatch.setattr(get_settings(), "groq_api_key", None)
    llm_client.get_benchmark_client.cache_clear()
    try:
        made = llm_client.get_benchmark_client()
        assert made is not None
        assert made._policy is ai_policy.load_policy
    finally:
        llm_client.get_benchmark_client.cache_clear()
