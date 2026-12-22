"""How often a finding is right, against how sure the model says it is (NFR-21, US-07, FR-13).

The model gives almost every finding 0.92-0.98, right or wrong, so its number cannot be shown as a
chance of being right. This script measures the gap on benchmark v2, tests the obvious repair (the
share of right findings per category, fitted on ``dev`` and read on ``heldout``), and writes the
counts the app shows beside a finding (``app/classification/reliability.json``).

Free and offline: it reads the recorded replies of the prompts the app uses now (group v3 with its
Dependent gate, single v3; Groq ``openai/gpt-oss-120b``). No embedding model is needed. A recording
is keyed by a hash of its prompt, so each group's focus requirement is found by rebuilding the
prompt for every requirement until the hash matches. The Dependent gate needs similarities, which
are read off the committed run (``group_v3_dev.json``, ``group_v3_heldout.json``): a Dependent
verdict that run does not count was gated. The totals must equal that run's, or the script stops.
Nine pairs of that run were alone in their group and were asked with the old pair prompt v2 (the
runner's default); the app now asks such a pair with v6, which has no recording. They are left out
of the measures, and the app says "not measured" for a v6 finding.

Usage (from the repository root)::

    python eval/calibration.py                 # print the numbers
    python eval/calibration.py --write         # and update the app's table and the report's JSON
"""

import argparse
import json
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import run_benchmark as rb
from pair_prompt_eval import _style_corpus, unlabelled_split
from single_prompt_eval import items as single_items

from app.classification.prompting import (
    build_group_messages,
    build_pair_messages,
    build_single_messages,
)
from app.classification.reliability import TABLE_PATH, wilson_interval
from app.classification.schemas import RequirementInput

REPORTS = rb.ROOT / "eval" / "reports"
MODEL = "groq/openai/gpt-oss-120b"
GROUP_PROMPT, SINGLE_PROMPT = "group-v3", "v3"
CATEGORIES = ("Conflicting", "Duplicate", "Dependent", "Ambiguous", "Incomplete")
DATASET = "benchmark v2 (planted SRS and posts)"


@dataclass(frozen=True)
class Outcome:
    """One finding the app would have shown, and whether the label agrees with its category."""

    subject: str
    split: str
    prompt: str
    category: str
    score: float  # what the model said
    right: bool


def _recorded(name: str) -> dict[str, str]:
    replies: dict[str, str] = json.loads((REPORTS / name).read_text(encoding="utf-8"))
    return replies


def _pair_verdicts(texts: dict[str, str], brief: dict[str, Any]) -> dict[tuple[str, str], Any]:
    """Every recorded pair verdict with the prompt that gave it, keyed by the sorted pair."""
    verdicts: dict[tuple[str, str], Any] = {}

    def requirement(rid: str) -> RequirementInput:
        return RequirementInput(id=rid, text=texts[rid])

    replies = _recorded("group_v3_pack.json")
    alone: dict[str, tuple[str, str]] = {}  # prompt hash -> (focus, other) for groups of one
    for a in texts:
        for b in texts:
            if a != b:
                pack = rb.render_pack(brief, f"{texts[a]}\n{texts[b]}").text
                system, user = build_pair_messages(
                    requirement(a), requirement(b), context_pack=pack, version="v2"
                )
                alone[rb.prompt_key(system, user)] = (a, b)
    for key, raw in replies.items():
        reply = json.loads(raw)
        if "results" not in reply:
            verdicts[rb.key(*alone[key])] = {**reply, "prompt": "v2"}
            continue
        others = [r["id"] for r in reply["results"]]
        for focus in texts:
            pack = rb.render_pack(brief, "\n".join([texts[focus], *(texts[o] for o in others)]))
            system, user = build_group_messages(
                requirement(focus),
                [requirement(o) for o in others],
                context_pack=pack.text,
                version="v3",
            )
            if rb.prompt_key(system, user) == key:
                break
        else:
            raise SystemExit("A recorded group matches no prompt: did the group prompt change?")
        for result in reply["results"]:
            verdicts[rb.key(focus, result["id"])] = {**result, "prompt": GROUP_PROMPT}
    return verdicts


def pair_outcomes() -> list[Outcome]:
    brief = json.loads((rb.BENCHMARK / "brief.json").read_text(encoding="utf-8"))
    corpora = [_style_corpus(style) for style in ("document", "post")]
    texts = corpora[1].text  # the post corpus holds the SRS requirements too
    labels = {rb.key(lb.r1, lb.r2): lb for data in corpora for lb in data.labels if lb.r2}
    runs = [json.loads((REPORTS / f"group_v3_{s}.json").read_text()) for s in ("dev", "heldout")]
    errors = {tuple(e["pair"].split("/")): e["predicted"] for run in runs for e in run["errors"]}

    outcomes: list[Outcome] = []
    for pair, verdict in sorted(_pair_verdicts(texts, brief).items()):
        predicted, label = verdict["category"], labels.get(pair)
        truth = label.category if label else "None"
        if predicted == "Dependent":
            counted = pair not in errors if truth == "Dependent" else errors.get(pair) == predicted
            if not counted:
                continue  # gated: too dissimilar for a Dependent verdict to stand (ADR-35)
        if predicted != "None":
            split = label.split if label else unlabelled_split(*pair)
            outcomes.append(
                Outcome("/".join(pair), split, verdict["prompt"], predicted, verdict["confidence"],
                        predicted == truth)
            )  # fmt: skip
    for run in runs:
        for category in CATEGORIES[:3]:
            mine = [o for o in outcomes if (o.split, o.category) == (run["split"], category)]
            tp = sum(o.right for o in mine)
            scores = run["scores"][category]
            if (tp, len(mine) - tp) != (scores["tp"], scores["fp"]):
                raise SystemExit(f"{run['split']} {category} does not match the recorded run")
    return [o for o in outcomes if o.prompt == GROUP_PROMPT]


def single_outcomes() -> list[Outcome]:
    brief = json.loads((rb.BENCHMARK / "brief.json").read_text(encoding="utf-8"))
    replies = _recorded("single_v3_pack.json")
    outcomes: list[Outcome] = []
    for rid, text, truth, split in single_items():
        system, user = build_single_messages(
            RequirementInput(id=rid, text=text),
            context_pack=rb.render_pack(brief, text).text,
            version="v3",
        )
        verdict = json.loads(replies[rb.prompt_key(system, user)])
        predicted = verdict["category"]
        if predicted != "None":
            outcomes.append(
                Outcome(rid, split, SINGLE_PROMPT, predicted, verdict["confidence"],
                        predicted == truth)
            )  # fmt: skip
    return outcomes


# -- measures ----------------------------------------------------------------------------------
def brier(outcomes: list[Outcome], chance: dict[str, float] | None = None) -> float:
    """Mean squared distance between the stated chance and what happened (0 is perfect)."""
    return sum(((chance[o.category] if chance else o.score) - o.right) ** 2 for o in outcomes) / len(
        outcomes
    )


def calibration_error(outcomes: list[Outcome], chance: dict[str, float] | None = None) -> float:
    """Expected calibration error over ten equal bins of the stated chance."""
    bins: dict[int, list[tuple[float, bool]]] = defaultdict(list)
    for o in outcomes:
        stated = chance[o.category] if chance else o.score
        bins[min(9, int(stated * 10))].append((stated, o.right))
    return sum(
        abs(sum(s for s, _ in rows) - sum(right for _, right in rows)) for rows in bins.values()
    ) / len(outcomes)


def separation(outcomes: list[Outcome]) -> float | None:
    """Chance that a right finding got a higher score than a wrong one (0.5: no information)."""
    right = [o.score for o in outcomes if o.right]
    wrong = [o.score for o in outcomes if not o.right]
    if not right or not wrong:
        return None
    wins = sum((r > w) + 0.5 * (r == w) for r in right for w in wrong)
    return wins / (len(right) * len(wrong))


def share_right(outcomes: list[Outcome]) -> dict[str, float]:
    """Per category, the share of right findings with one right and one wrong added (Laplace), so a
    category seen a few times is never stated as certain."""
    result = {}
    for category in CATEGORIES:
        mine = [o.right for o in outcomes if o.category == category]
        result[category] = (sum(mine) + 1) / (len(mine) + 2)
    return result


def mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 3) if values else None


def measure(outcomes: list[Outcome]) -> dict[str, Any]:
    dev = [o for o in outcomes if o.split == "dev"]
    heldout = [o for o in outcomes if o.split == "heldout"]
    fitted = share_right(dev)
    overall = dict.fromkeys(CATEGORIES, (sum(o.right for o in dev) + 1) / (len(dev) + 2))
    auc = separation(outcomes)
    return {
        "findings": len(outcomes),
        "right": sum(o.right for o in outcomes),
        "mean_score_right": mean([o.score for o in outcomes if o.right]),
        "mean_score_wrong": mean([o.score for o in outcomes if not o.right]),
        "scores_of_0.90_or_more": sum(o.score >= 0.9 for o in outcomes),
        "score_separates_right_from_wrong_auc": round(auc, 3) if auc is not None else None,
        "heldout": {
            "findings": len(heldout),
            "right": sum(o.right for o in heldout),
            "model_score": {
                "mean": mean([o.score for o in heldout]),
                "brier": round(brier(heldout), 3),
                "calibration_error": round(calibration_error(heldout), 3),
            },
            "one_share_right_fitted_on_dev": {
                "brier": round(brier(heldout, overall), 3),
                "calibration_error": round(calibration_error(heldout, overall), 3),
            },
            "share_right_per_category_fitted_on_dev": {
                "mean": mean([fitted[o.category] for o in heldout]),
                "brier": round(brier(heldout, fitted), 3),
                "calibration_error": round(calibration_error(heldout, fitted), 3),
                "chance": {c: round(v, 3) for c, v in fitted.items()},
            },
        },
        "by_category": {
            category: {
                split: f"{sum(o.right for o in mine)}/{len(mine)}"
                for split, mine in (
                    ("dev", [o for o in dev if o.category == category]),
                    ("heldout", [o for o in heldout if o.category == category]),
                )
            }
            for category in CATEGORIES
        },
    }


def table(outcomes: list[Outcome]) -> dict[str, Any]:
    """The counts the app shows: both splits, by category, for this model and these prompts."""
    entries = []
    for category in CATEGORIES:
        mine = [o.right for o in outcomes if o.category == category]
        prompt = GROUP_PROMPT if category in CATEGORIES[:3] else SINGLE_PROMPT
        entries.append(
            {"llm_model": MODEL, "prompt_version": prompt, "category": category,
             "right": sum(mine), "findings": len(mine)}
        )  # fmt: skip
    return {"dataset": DATASET, "made_by": "eval/calibration.py", "entries": entries}


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--write", action="store_true", help="update the app's table and the JSON")
    args = parser.parse_args()
    outcomes = pair_outcomes() + single_outcomes()
    result, counts = measure(outcomes), table(outcomes)
    for entry in counts["entries"]:
        low, high = wilson_interval(entry["right"], entry["findings"])
        print(f"{entry['category']:<12} {entry['right']}/{entry['findings']}  {low:.0%}-{high:.0%}")
    print(json.dumps(result, indent=2))
    if args.write:
        TABLE_PATH.write_text(json.dumps(counts, indent=2) + "\n", encoding="utf-8")
        path: Path = REPORTS / "calibration.json"
        path.write_text(
            json.dumps({**result, "outcomes": [asdict(o) for o in outcomes]}, indent=1) + "\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
