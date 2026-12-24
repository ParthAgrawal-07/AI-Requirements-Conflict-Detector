"""Confidential details stay here when text goes to an AI provider (Parth — NFR-14, ADR-42).

:class:`Redactor` replaces e-mail addresses, phone and card numbers, bank accounts, access keys and
the project's own confidential terms with placeholders before a prompt is sent, and puts the
originals back into the reply. The provider sees ``[EMAIL_1]``, people see the address, and quoted
evidence still matches the requirement it was taken from.

This lowers what leaves the system; it does not make text anonymous. A name written in a sentence is
only replaced when it is one of the project's terms. A project that must not send anything switches
external AI off (:mod:`app.classification.ai_policy`).
"""

import json
import re
from collections.abc import Callable, Iterable

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
SECRET = re.compile(
    r"\b(?:sk-[\w-]{16,}|gsk_\w{16,}|AIza[\w-]{30,}|gh[pousr]_\w{20,}|github_pat_\w{20,}"
    r"|xox[abprs]-[\w-]{10,}|(?:AKIA|ASIA)[A-Z0-9]{16}|eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,})"
)
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b")
CARD = re.compile(r"\b\d(?:[ -]?\d){12,18}\b")
# With a country code, or grouped the way people write numbers down. A bare run of digits is not a
# phone number: requirements are full of them ("at least 1000000000 records").
PHONE = re.compile(
    r"(?<![\w.])(?:\+\d{1,3}[ .-]?(?:\(\d{1,4}\)[ .-]?)?\d(?:[ .-]?\d){6,11}"
    r"|\(\d{3}\) ?\d{3}[ .-]\d{4}|\d{3}[.-]\d{3}[.-]\d{4})(?![\w-])"
)
MAX_TERMS = 50


def _luhn(text: str) -> bool:
    digits = [int(character) for character in text if character.isdigit()]
    doubled = [d if i % 2 == 0 else sum(divmod(2 * d, 10)) for i, d in enumerate(digits[::-1])]
    return sum(doubled) % 10 == 0 and len(set(digits)) > 1


def _iban(text: str) -> bool:
    compact = text.replace(" ", "")
    return (
        15 <= len(compact) <= 34
        and int("".join(str(int(c, 36)) for c in compact[4:] + compact[:4])) % 97 == 1
    )


Check = Callable[[str], bool]
RULES: tuple[tuple[str, re.Pattern[str], Check | None], ...] = (
    ("SECRET", SECRET, None),
    ("EMAIL", EMAIL, None),
    ("IBAN", IBAN, _iban),
    ("CARD", CARD, _luhn),
    ("PHONE", PHONE, None),
)


class Redactor:
    """One per call: the same detail gets the same placeholder throughout the prompt."""

    def __init__(self, terms: Iterable[str] = ()) -> None:
        self._originals: dict[str, str] = {}  # placeholder -> text
        self._placeholders: dict[str, str] = {}  # text -> placeholder
        self._counts: dict[str, int] = {}
        # Longest first, so "Project Falcon X" is not cut short by "Falcon".
        ordered = sorted({term.strip() for term in terms if term.strip()}, key=len, reverse=True)
        self._terms = (
            re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, ordered))})(?!\w)", re.IGNORECASE)
            if ordered
            else None
        )

    def hide(self, text: str) -> str:
        if self._terms is not None:
            text = self._terms.sub(lambda match: self._replace("TERM", match[0]), text)
        for kind, pattern, check in RULES:

            def swap(match: re.Match[str], kind: str = kind, check: Check | None = check) -> str:
                found = match[0]
                return self._replace(kind, found) if check is None or check(found) else found

            text = pattern.sub(swap, text)
        return text

    def _replace(self, kind: str, found: str) -> str:
        if found not in self._placeholders:
            self._counts[kind] = self._counts.get(kind, 0) + 1
            placeholder = f"[{kind}_{self._counts[kind]}]"
            self._placeholders[found] = placeholder
            self._originals[placeholder] = found
        return self._placeholders[found]

    def restore(self, reply: str, *, in_json: bool) -> str:
        for placeholder, original in self._originals.items():
            value = json.dumps(original, ensure_ascii=False)[1:-1] if in_json else original
            reply = reply.replace(placeholder, value)
        return reply

    @property
    def replaced(self) -> int:
        return len(self._originals)
