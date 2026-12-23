"""Measured reliability beside the model's own score (US-07, FR-13, NFR-21, ADR-43)."""

import importlib
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

from app.classification import reliability
from app.classification.prompting import GROUP_PROMPT_LABEL, SINGLE_PROMPT_VERSION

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


def test_a_conflict_a_rule_check_agrees_with_is_counted_apart() -> None:
    """ADR-44: with a rule's agreement 13 of 13 were right, without it 11 of 19."""
    alone = reliability.measured(GROQ, GROUP_PROMPT_LABEL, "Conflicting")
    agreed = reliability.measured(GROQ, GROUP_PROMPT_LABEL, "Conflicting", rule_agrees=True)
    assert alone is not None and agreed is not None
    assert agreed.share > alone.share
    # only conflicts are split: a rule says nothing about a duplicate
    assert reliability.measured(
        GROQ, GROUP_PROMPT_LABEL, "Duplicate", rule_agrees=True
    ) == reliability.measured(GROQ, GROUP_PROMPT_LABEL, "Duplicate")


def test_a_perfect_small_sample_is_not_certain() -> None:
    low, high = reliability.wilson_interval(4, 4)
    assert 0.4 < low < 0.6
    assert high == 1.0
    assert reliability.wilson_interval(0, 0) == (0.0, 1.0)


@pytest.fixture(scope="module")
def calibration() -> Iterator[ModuleType]:
    if not EVAL.exists():
        pytest.skip("eval/ is not mounted")
    before = set(sys.modules)
    sys.path.insert(0, str(EVAL))
    try:
        yield importlib.import_module("calibration")
    finally:
        sys.path.remove(str(EVAL))
        for name in set(sys.modules) - before:
            if str(getattr(sys.modules[name], "__file__", "")).startswith(str(EVAL)):
                del sys.modules[name]


def test_the_table_is_what_the_recorded_runs_say(calibration: ModuleType) -> None:
    """The counts shown to people come from the recordings and labels, not from hand edits."""
    outcomes = calibration.pair_outcomes() + calibration.single_outcomes()
    committed = json.loads(reliability.TABLE_PATH.read_text(encoding="utf-8"))
    assert calibration.table(outcomes, calibration.rule_outcomes()) == committed
    measures = calibration.measure(outcomes)
    report = json.loads((EVAL / "reports" / "calibration.json").read_text(encoding="utf-8"))
    assert {k: report[k] for k in measures} == measures


def test_accuracy_did_not_get_worse(calibration: ModuleType) -> None:
    """The regression gate (US-05, NFR-21). Today's prompts, parsing, Dependent gate and rule checks
    answer benchmark v2 from the recorded replies; no category may lose a right finding or gain a
    wrong one. It also fails when a prompt's wording changed: that needs a new live run
    (.github/workflows/ai-benchmark.yml). After a real improvement run
    ``python eval/calibration.py --write`` and commit the new baseline."""
    baseline = json.loads((EVAL / "baseline.json").read_text(encoding="utf-8"))
    now = calibration.quality()
    worse = [
        f"{category} ({split}): {name} {before[name]} -> {now[category][split][name]}"
        for category, splits in baseline.items()
        for split, before in splits.items()
        for name, sign in (("right", 1), ("wrong", -1), ("missed", -1))
        if sign * now[category][split][name] < sign * before[name]
    ]
    assert not worse
