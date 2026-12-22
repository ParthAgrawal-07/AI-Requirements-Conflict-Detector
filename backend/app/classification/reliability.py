"""How often findings like this one were right when measured (US-07, FR-13, NFR-21, ADR-43).

A model's own ``confidence`` is not a chance of being right: on benchmark v2 it averaged 95% while
75% of the findings were right (96% on the right ones, 93% on the wrong ones). So it is shown as the
model's own score, and beside it goes what was measured: of the findings in this category, from this
model and these prompts, how many the labels agreed with (eval/reports/calibration.md).

The counts live in ``reliability.json``, written by ``eval/calibration.py`` from recorded runs. A
finding from a model or prompt version that nobody measured has no figure: the numbers of one model
say nothing about another.
"""

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

TABLE_PATH = Path(__file__).with_name("reliability.json")
_Z = 1.96  # 95%


@dataclass(frozen=True)
class Reliability:
    """``right`` of ``findings`` measured findings were right; the range is the 95% interval, so a
    category measured a few times is visibly uncertain."""

    right: int
    findings: int
    dataset: str

    @property
    def percent(self) -> int:
        return round(100 * self.right / self.findings)

    @property
    def range_percent(self) -> tuple[int, int]:
        low, high = wilson_interval(self.right, self.findings)
        return round(100 * low), round(100 * high)


def wilson_interval(right: int, total: int) -> tuple[float, float]:
    """The 95% Wilson score interval of a share, which stays sensible for small counts."""
    if total <= 0:
        return 0.0, 1.0
    share, z2 = right / total, _Z**2
    centre = (share + z2 / (2 * total)) / (1 + z2 / total)
    half = _Z / (1 + z2 / total) * (share * (1 - share) / total + z2 / (4 * total**2)) ** 0.5
    return max(0.0, centre - half), min(1.0, centre + half)


@lru_cache(maxsize=1)
def _table() -> dict[tuple[str, str, str], Reliability]:
    data = json.loads(TABLE_PATH.read_text(encoding="utf-8"))
    return {
        (entry["llm_model"], entry["prompt_version"], entry["category"]): Reliability(
            entry["right"], entry["findings"], data["dataset"]
        )
        for entry in data["entries"]
        if entry["findings"]
    }


def measured(
    llm_model: str | None, prompt_version: str | None, category: str
) -> Reliability | None:
    """What was measured for this model, prompt version and category, or ``None``."""
    if llm_model is None or prompt_version is None:
        return None
    return _table().get((llm_model, prompt_version, category))
