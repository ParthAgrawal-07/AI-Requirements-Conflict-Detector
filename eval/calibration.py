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
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from functools import cache
from pathlib import Path
from typing import Any

import run_benchmark as rb
from pair_prompt_eval import _style_corpus, unlabelled_split
from recall_by_layer import rule_hits
from single_prompt_eval import items as single_items

from app.classification.budget import UnlimitedBudget
from app.classification.classifier import Classifier
from app.classification.llm_client import LLMClient
from app.classification.prompting import build_group_messages, build_pair_messages
from app.classification.reliability import TABLE_PATH, wilson_interval
from app.classification.schemas import RequirementInput

REPORTS = rb.ROOT / "eval" / "reports"
BASELINE = rb.ROOT / "eval" / "baseline.json"
MODEL = "groq/openai/gpt-oss-120b"
GROUP_PROMPT, SINGLE_PROMPT = "group-v3", "v3"
CATEGORIES = ("Conflicting", "Duplicate", "Dependent", "Ambiguous", "Incomplete")
KINDS: tuple[tuple[str, bool | None], ...] = (
    ("Conflicting", True),
    ("Conflicting", False),
    *((category, None) for category in CATEGORIES[1:]),
)
NAMES = {
    True: "Conflicting, a rule check agrees",
    False: "Conflicting, no rule check agrees",
}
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
    rule_agrees: bool | None = None  # Conflicting only: a rule check finds the same conflict


def _recorded(name: str) -> dict[str, str]:
    replies: dict[str, str] = json.loads((REPORTS / name).read_text(encoding="utf-8"))
    return replies


def _classifier(recording: str) -> Classifier:
    """The app's own classifier, answered from a recording: its prompts, parsing and checks run as
    in production. A prompt whose wording changed has no recorded reply and fails."""
    transport = rb.ReplayTransport(_recorded(recording))
    return Classifier(
        LLMClient(transport, UnlimitedBudget()),
        pair_version="v2",  # what the recorded run asked a lone pair with
        single_version=SINGLE_PROMPT,
        retries=0,
    )


def _pair_verdicts(texts: dict[str, str], brief: dict[str, Any]) -> dict[tuple[str, str], Any]:
    """Every recorded pair verdict with the prompt that gave it, keyed by the sorted pair."""
    classifier = _classifier("group_v3_pack.json")

    def requirement(rid: str) -> RequirementInput:
        return RequirementInput(id=rid, text=texts[rid])

    def groups() -> Iterator[tuple[str, list[str]]]:
        replies = _recorded("group_v3_pack.json")
        alone: dict[str, tuple[str, str]] = {}  # prompt hash -> (focus, other), groups of one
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
                yield alone[key][0], [alone[key][1]]
                continue
            others = [r["id"] for r in reply["results"]]
            for focus in texts:
                joined = "\n".join([texts[focus], *(texts[o] for o in others)])
                system, user = build_group_messages(
                    requirement(focus),
                    [requirement(o) for o in others],
                    context_pack=rb.render_pack(brief, joined).text,
                    version=GROUP_PROMPT.removeprefix("group-"),
                )
                if rb.prompt_key(system, user) == key:
                    yield focus, others
                    break
            else:
                raise SystemExit("A recorded group matches no prompt: did its wording change?")

    verdicts: dict[tuple[str, str], Any] = {}
    for focus, others in groups():
        pack = rb.render_pack(brief, "\n".join([texts[focus], *(texts[o] for o in others)]))
        answer = classifier.classify_against(
            requirement(focus), [requirement(o) for o in others], pack=pack
        )
        if answer.unanswered:
            raise SystemExit(f"{focus}: a recorded reply no longer passes the app's checks")
        for index, output in answer.results.items():
            verdicts[rb.key(focus, others[index])] = {
                "category": output.category,
                "confidence": output.confidence,
                "rationale": output.rationale,
                "prompt": GROUP_PROMPT if len(others) > 1 else "v2",
            }
    return verdicts


@cache
def every_pair_outcome() -> list[Outcome]:
    brief = json.loads((rb.BENCHMARK / "brief.json").read_text(encoding="utf-8"))
    corpora = [_style_corpus(style) for style in ("document", "post")]
    texts = corpora[1].text  # the post corpus holds the SRS requirements too
    labels = {rb.key(lb.r1, lb.r2): lb for data in corpora for lb in data.labels if lb.r2}
    runs = [json.loads((REPORTS / f"group_v3_{s}.json").read_text()) for s in ("dev", "heldout")]
    errors = {tuple(e["pair"].split("/")): e["predicted"] for run in runs for e in run["errors"]}

    rules = rule_hits(texts)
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
                        predicted == truth, pair in rules if predicted == "Conflicting" else None)
            )  # fmt: skip
    for run in runs:
        for category in CATEGORIES[:3]:
            mine = [o for o in outcomes if (o.split, o.category) == (run["split"], category)]
            tp = sum(o.right for o in mine)
            scores = run["scores"][category]
            if (tp, len(mine) - tp) != (scores["tp"], scores["fp"]):
                raise SystemExit(f"{run['split']} {category} does not match the recorded run")
    return outcomes


def pair_outcomes() -> list[Outcome]:
    """The outcomes of the prompt in use, without the nine lone pairs asked with prompt v2."""
    return [o for o in every_pair_outcome() if o.prompt == GROUP_PROMPT]


@cache
def single_outcomes() -> list[Outcome]:
    brief = json.loads((rb.BENCHMARK / "brief.json").read_text(encoding="utf-8"))
    classifier = _classifier("single_v3_pack.json")
    outcomes: list[Outcome] = []
    for rid, text, truth, split in single_items():
        output = classifier.classify_single(
            RequirementInput(id=rid, text=text), pack=rb.render_pack(brief, text)
        )
        if output.category != "None":
            outcomes.append(
                Outcome(rid, split, SINGLE_PROMPT, output.category, output.confidence,
                        output.category == truth)
            )  # fmt: skip
    return outcomes


def rule_outcomes() -> list[tuple[str, bool]]:
    """Every rule hit over all pairs of both corpora: its split, and whether the label agrees."""
    corpora = [_style_corpus(style) for style in ("document", "post")]
    labels = {rb.key(lb.r1, lb.r2): lb for data in corpora for lb in data.labels if lb.r2}
    return [
        (labels[p].split if p in labels else unlabelled_split(*p),
         p in labels and labels[p].category == "Conflicting")
        for p in sorted(rule_hits(corpora[1].text))
    ]  # fmt: skip


def quality() -> dict[str, dict[str, dict[str, int]]]:
    """Per category and split: findings that are right, wrong, and labelled issues missed, as a
    reviewer would see them (AI, Dependent gate and rule checks together). The numbers of
    accuracy_hybrid.md section 6, worked out again from the recordings with today's code."""
    corpora = [_style_corpus(style) for style in ("document", "post")]
    labelled = Counter((lb.category, lb.split) for data in corpora for lb in data.labels)
    found = every_pair_outcome() + single_outcomes()
    flagged = {tuple(o.subject.split("/")) for o in found}
    right = Counter((o.category, o.split) for o in found if o.right)
    wrong = Counter((o.category, o.split) for o in found if not o.right)
    labels = {rb.key(lb.r1, lb.r2): lb for data in corpora for lb in data.labels if lb.r2}
    for pair in rule_hits(corpora[1].text):  # a rule finding on a pair the AI did not flag
        if pair not in flagged:
            split = labels[pair].split if pair in labels else unlabelled_split(*pair)
            hit = pair in labels and labels[pair].category == "Conflicting"
            (right if hit else wrong)[("Conflicting", split)] += 1
    return {
        category: {
            split: {
                "right": right[(category, split)],
                "wrong": wrong[(category, split)],
                "missed": labelled[(category, split)] - right[(category, split)],
            }
            for split in ("dev", "heldout")
        }
        for category in CATEGORIES
    }


# -- measures ----------------------------------------------------------------------------------
Kind = tuple[str, bool | None]  # category and, for a conflict, whether a rule check agrees


def kind(o: Outcome) -> Kind:
    return (o.category, o.rule_agrees)


def brier(outcomes: list[Outcome], chance: dict[Kind, float] | None = None) -> float:
    """Mean squared distance between the stated chance and what happened (0 is perfect)."""
    return sum(((chance[kind(o)] if chance else o.score) - o.right) ** 2 for o in outcomes) / len(
        outcomes
    )


def calibration_error(outcomes: list[Outcome], chance: dict[Kind, float] | None = None) -> float:
    """Expected calibration error over ten equal bins of the stated chance."""
    bins: dict[int, list[tuple[float, bool]]] = defaultdict(list)
    for o in outcomes:
        stated = chance[kind(o)] if chance else o.score
        bins[min(9, int(stated * 10))].append((stated, o.right))
    return sum(
        abs(sum(s for s, _ in rows) - sum(right for _, right in rows)) for rows in bins.values()
    ) / len(outcomes)


def separation(outcomes: list[Outcome], chance: dict[Kind, float] | None = None) -> float | None:
    """How often a right finding ranks above a wrong one (0.5: no information). Ranked by the
    score, or by ``chance`` and then the score, as the findings list does."""

    def rank(o: Outcome) -> tuple[float, float]:
        return (chance[kind(o)] if chance else 0.0, o.score)

    right = [rank(o) for o in outcomes if o.right]
    wrong = [rank(o) for o in outcomes if not o.right]
    if not right or not wrong:
        return None
    wins = sum((r > w) + 0.5 * (r == w) for r in right for w in wrong)
    return wins / (len(right) * len(wrong))


def share_right(outcomes: list[Outcome], *, rules: bool) -> dict[Kind, float]:
    """Per category, the share of right findings with one right and one wrong added (Laplace), so a
    category seen a few times is never stated as certain. ``rules``: conflicts a rule check agrees
    with are counted apart from the others."""
    result: dict[Kind, float] = {}
    for category, agrees in KINDS:
        mine = [
            o.right
            for o in outcomes
            if o.category == category and (not rules or o.rule_agrees == agrees)
        ]
        result[(category, agrees)] = (sum(mine) + 1) / (len(mine) + 2)
    return result


def mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 3) if values else None


def measure(outcomes: list[Outcome]) -> dict[str, Any]:
    dev = [o for o in outcomes if o.split == "dev"]
    heldout = [o for o in outcomes if o.split == "heldout"]
    overall = dict.fromkeys(KINDS, (sum(o.right for o in dev) + 1) / (len(dev) + 2))

    def stated(chance: dict[Kind, float] | None) -> dict[str, float | None]:
        ranked = separation(heldout, chance)
        return {
            "brier": round(brier(heldout, chance), 3),
            "calibration_error": round(calibration_error(heldout, chance), 3),
            "right_ranked_above_wrong": round(ranked, 3) if ranked is not None else None,
        }

    ranked = separation(outcomes)
    return {
        "findings": len(outcomes),
        "right": sum(o.right for o in outcomes),
        "mean_score_right": mean([o.score for o in outcomes if o.right]),
        "mean_score_wrong": mean([o.score for o in outcomes if not o.right]),
        "scores_of_0.90_or_more": sum(o.score >= 0.9 for o in outcomes),
        "right_ranked_above_wrong_by_score": round(ranked, 3) if ranked is not None else None,
        "heldout": {
            "findings": len(heldout),
            "right": sum(o.right for o in heldout),
            "fitted_on_dev_unless_model_score": {
                "model_score": stated(None),
                "one_share": stated(overall),
                "share_per_category": stated(share_right(dev, rules=False)),
                "share_per_category_and_rule_agreement": stated(share_right(dev, rules=True)),
            },
        },
        "by_kind": {
            NAMES.get(agrees, category): {
                split: f"{sum(o.right for o in mine)}/{len(mine)}"
                for split, mine in (
                    ("dev", [o for o in dev if kind(o) == (category, agrees)]),
                    ("heldout", [o for o in heldout if kind(o) == (category, agrees)]),
                )
            }
            for category, agrees in KINDS
        },
    }


def table(outcomes: list[Outcome], rules: list[tuple[str, bool]]) -> dict[str, Any]:
    """The counts the app shows: both splits, for this model and these prompts."""
    entries = []
    for category, agrees in KINDS:
        mine = [o.right for o in outcomes if kind(o) == (category, agrees)]
        prompt = GROUP_PROMPT if category in CATEGORIES[:3] else SINGLE_PROMPT
        entries.append(
            {"llm_model": MODEL, "prompt_version": prompt, "category": category,
             "rule_agrees": agrees, "right": sum(mine), "findings": len(mine)}
        )  # fmt: skip
    return {
        "dataset": DATASET,
        "made_by": "eval/calibration.py",
        "entries": entries,
        "rule_checks": {"right": sum(right for _, right in rules), "findings": len(rules)},
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--write", action="store_true", help="update the app's table and the JSON")
    args = parser.parse_args()
    outcomes = pair_outcomes() + single_outcomes()
    result, counts = measure(outcomes), table(outcomes, rule_outcomes())
    for entry in counts["entries"]:
        low, high = wilson_interval(entry["right"], entry["findings"])
        name = NAMES.get(entry["rule_agrees"], entry["category"])
        print(f"{name:<38} {entry['right']}/{entry['findings']}  {low:.0%}-{high:.0%}")
    print(json.dumps(result, indent=2))
    if args.write:
        BASELINE.write_text(json.dumps(quality(), indent=2) + "\n", encoding="utf-8")
        TABLE_PATH.write_text(json.dumps(counts, indent=2) + "\n", encoding="utf-8")
        path: Path = REPORTS / "calibration.json"
        path.write_text(
            json.dumps({**result, "outcomes": [asdict(o) for o in outcomes]}, indent=1) + "\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
