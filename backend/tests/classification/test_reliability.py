"""Measured reliability beside the model's own score (US-07, FR-13, NFR-21, ADR-43)."""

import importlib
import json
import sys
from pathlib import Path

import pytest

from app.classification import reliability
from app.classification.prompting import GROUP_PROMPT_LABEL, SINGLE_PROMPT_VERSION
from app.schemas.findings import ReliabilityRead

GROQ = "groq/openai/gpt-oss-120b"
EVAL = Path(__file__).parents[3] / "eval"


@pytest.mark.parametrize(
    ("category", "prompt"),
    [
        ("Conflicting", GROUP_PROMPT_LABEL),
        ("Duplicate", GROUP_PROMPT_LABEL),
        ("Dependent", GROUP_PROMPT_LABEL),
        ("Ambiguous", SINGLE_PROMPT_VERSION),
        ("Incomplete", SINGLE_PROMPT_VERSION),
    ],
)
def test_the_prompts_in_use_are_measured(category: str, prompt: str) -> None:
    """Changing a prompt version drops its figure: measure it, then run eval/calibration.py."""
    found = reliability.measured(GROQ, prompt, category)
    assert found is not None
    low, high = found.range_percent
    assert low <= found.percent <= high


@pytest.mark.parametrize(
    ("model", "prompt"),
    [
        ("gemini/gemini-2.5-flash", GROUP_PROMPT_LABEL),
        (GROQ, "group-v1"),
        (None, "v3"),
        (GROQ, None),
    ],
)
def test_another_model_or_prompt_has_no_figure(model: str | None, prompt: str | None) -> None:
    assert reliability.measured(model, prompt, "Conflicting") is None
    assert ReliabilityRead.of(model, prompt, "Conflicting") is None


def test_a_perfect_small_sample_is_not_certain() -> None:
    low, high = reliability.wilson_interval(4, 4)
    assert 0.4 < low < 0.6
    assert high == 1.0
    assert reliability.wilson_interval(0, 0) == (0.0, 1.0)


@pytest.mark.skipif(not EVAL.exists(), reason="eval/ is not mounted")
def test_the_table_is_what_the_recorded_runs_say(monkeypatch: pytest.MonkeyPatch) -> None:
    """The counts shown to people come from the recordings and labels, not from hand edits."""
    monkeypatch.syspath_prepend(str(EVAL))
    before = set(sys.modules)
    try:
        calibration = importlib.import_module("calibration")
        outcomes = calibration.pair_outcomes() + calibration.single_outcomes()
        committed = json.loads(reliability.TABLE_PATH.read_text(encoding="utf-8"))
        assert calibration.table(outcomes) == committed
        measures = calibration.measure(outcomes)
        report = json.loads((EVAL / "reports" / "calibration.json").read_text(encoding="utf-8"))
        assert {k: report[k] for k in measures} == measures
    finally:
        for name in set(sys.modules) - before:
            if str(getattr(sys.modules[name], "__file__", "")).startswith(str(EVAL)):
                del sys.modules[name]
