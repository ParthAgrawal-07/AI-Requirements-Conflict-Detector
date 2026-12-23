# Benchmark v3, draft: two other domains

40 requirements about a clinic and a warehouse, with 26 proposed labels. Benchmark v2 is one domain (user accounts
and security), so a rule or a prompt tuned on it can look better than it is.

**The labels are proposals.** One author wrote the requirements and the labels together, with an AI assistant. Nobody
has reviewed them, so no accuracy figure in the app or the reports uses them. They become a benchmark when two people
have labelled the set on their own and settled the differences (`../benchmark_v2/PLAN.md`, section 3). To review:

1. Label `requirements.csv` with `sample_docs/planted_conflicts/LABELING_GUIDE.md`, without opening `labels_proposed.csv`.
2. Compare. Questions worth settling: C-10/C-19 and W-10/W-12 (None, or related?), W-20 (Incomplete or Ambiguous?).
3. Save the agreed labels as `labels.csv` with a `split` column (keep a requirement and its look-alikes in one split).

What it was used for so far (Dec 2026): finding gaps in the rule checks and the wording check, which need no model.

| | Before | After |
|---|---|---|
| Proposed conflicts a rule check finds | 2 of 8 | 4 of 8 |
| Rule hits on other pairs | 0 | 0 |
| Ambiguous items the wording check flags / wrong flags | 3 of 3 / 5 | 3 of 3 / 1 |

The changes were made while looking at this set, so these are development figures, not a test on unseen data.
