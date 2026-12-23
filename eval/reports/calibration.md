# The AI's confidence against how often it is right

| | |
|---|---|
| **Requirements** | NFR-22 (calibrated confidence), NFR-21, FR-13, US-07 |
| **Model and prompts** | Groq `openai/gpt-oss-120b`; group prompt v3 with its Dependent gate, single prompt v3 (what the app uses) |
| **Data** | benchmark v2: planted SRS (60 requirements) and 40 posts, strict labels, both splits |
| **Runs** | No new model calls. The replies recorded for `accuracy_hybrid.md` (`group_v3_pack.json`, `single_v3_pack.json`) are read again by `eval/calibration.py` |
| **Date** | 22 Dec 2026 |

## 1. The score is not a chance of being right

96 findings: 72 right, 24 wrong.

| | |
|---|---|
| Share right | **75%** |
| Mean score of all findings | 95% |
| Mean score of right / wrong findings | 95.7% / 92.9% |
| Findings scored 90% or more | 90 of 96 |

The level is wrong, but the order is not random: a right finding outscores a wrong one 79% of the time (50% would be a
coin toss). All of it happens between 92% and 98%, where a reader sees no difference. The project's confidence
threshold (default 0.5) therefore marks nothing. Within Dependent and Incomplete, the two least reliable categories,
the score does not separate right from wrong at all (57% and 48%). The earlier "95% vs 94%"
(`s6_live_classification.md`) was about single-requirement checks only.

## 2. By category

| Category | dev | held-out | both | 95% interval |
|---|---|---|---|---|
| Conflicting | 14/18 | 10/14 | **24/32 (75%)** | 58–87% |
| … a rule check agrees | 6/6 | 7/7 | **13/13** | 77–100% |
| … no rule check agrees | 8/12 | 3/7 | **11/19 (58%)** | 36–77% |
| Duplicate | 11/11 | 4/4 | **15/15** | 80–100% |
| Dependent | 5/9 | 3/7 | **8/16 (50%)** | 28–72% |
| Ambiguous | 10/11 | 4/5 | **14/16 (88%)** | 64–97% |
| Incomplete | 9/11 | 2/6 | **11/17 (65%)** | 41–83% |

## 3. Does a measured share do better than the score?

The share of right findings per category, with one right and one wrong added, fitted on dev and read on held-out
(36 findings). Lower is better in both columns.

| Shown to the reader | Brier score | Calibration error (10 bins) |
|---|---|---|
| The model's score | 0.322 | 0.314 |
| One share for every category | 0.259 | 0.168 |
| **A share per category** | **0.222** | **0.124** |

So the category says more about a finding than the model's own number. The app shows the score by its name ("AI score")
and the counts of §2 beside it.

## 4. What separates right from wrong conflicts

The rule checks (US-58) compare stated values without AI. Where one finds the same contradiction as the AI, the AI's
conflict was right 13 of 13 times; elsewhere 11 of 19 (§2). Counting these apart, fitted on dev and read on held-out:

| | Brier score | Calibration error | A right finding ranked above a wrong one |
|---|---|---|---|
| The model's score | 0.322 | 0.314 | 73% |
| A share per category | 0.222 | **0.124** | 66% |
| **… and rule agreement** | **0.202** | 0.163 | **79%** |

The findings page therefore lists the best supported findings first (ADR-44). With 23 right and 13 wrong held-out
findings, a few of them decide these differences. Nothing is hidden: the 19 conflicts without agreement include 11
real ones. In the app the rule checks may also use values a model read from text the patterns cannot parse; that was
not part of this measurement.

## 5. Limits

* **Small.** 36 held-out findings; one finding moves a held-out category by 7 to 25 points. That is why the app shows
  counts and an interval, and not one precise percentage. No claim is made for documents of other kinds.
* **Dev was used to choose the prompts**, so the "both" column is somewhat optimistic, most of all for Incomplete
  (82% on dev, 33% on held-out).
* **Strict labels.** Some findings counted as wrong are ones nobody labelled (`accuracy_hybrid.md` §7).
* **Only what was measured.** Findings from Gemini, from the hand-off check (`handoff-v1`), or from pair prompt v6 (a
  pair that is alone in its group) say "not measured". The recorded run asked those nine lone pairs with the old pair
  prompt v2, so v6 has never been measured end to end; two of the nine were flagged and are left out here.
* **Severity** still uses the raw score (High needs 0.85 or more), which nearly every conflict passes.

## 6. Repeat

```bash
python eval/calibration.py            # print
python eval/calibration.py --write    # update calibration.json, baseline.json and the app's reliability.json
```

A new prompt version or model shows "not measured" until it is run on the benchmark and this script is pointed at the
recording. `tests/classification/test_reliability.py` fails when a prompt in use has no figure, or when the committed
counts are not what the recordings say.
