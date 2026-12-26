# Evaluation results and methods

The Milestone 3 review records eight structured profiles and 24 retrieval queries. The first live agent series is closed. Use synthetic labelled fixtures independent of model output. Record dataset version, model, embedding model, configuration, seed where relevant, hardware, sample count, failures and actual run date. Separate tuning and held-out cases; small sample limits generalization.

## Extraction
Manually annotate cookbook recipes from source PDF. Match normalized ingredient identities with explicit duplicate policy; report micro precision, recall and F1, quantity/unit exact or tolerance-based accuracy on known values, source fidelity and unsupported-field rate. Record latency and token usage. Missing labels excluded with denominator reported.

## Hosted video smoke test

With the ten-minute analysis limit enabled, the user submitted a [7 min 31 s recipe video](https://www.youtube.com/watch?v=bUounn_Bmy4) to the hosted application. The result was **Partial**. The draft contained 29 ingredient entries and 17 preparation steps, including the final paneer addition and garnishing.

| Provider attempts | Input tokens | Output tokens | Total tokens | Recorded latency | Estimated cost |
|---:|---:|---:|---:|---:|---:|
| 1 | 41,173 | 1,703 | 42,876 | 19,008 ms | USD 0.037266 |

This user-reported observation demonstrates extraction beyond the earlier five-minute limit. It does not independently measure accuracy, verify completeness, establish actual billing or validate the full ten-minute window.

## Retrieval
Create labelled pantry/query/profile cases including exact match, missing quantities, incompatible units, synonyms, dietary/allergen exclusions, unknown safety, equipment and semantic preferences. Label relevance (0–3) and feasibility independently before running systems. Compare structured-only, vector-only and hybrid on identical corpus and cases; label semantic mode as subject to the common eligibility checks. Report Precision@3 (relevant retrieved / 3, define short lists), Recall@5 (relevant retrieved / all relevant), NDCG@5 (graded relevance), feasibility and constraint violation rates, unknown-safety handling and retrieval latency median/p95. Define zero-relevance cases explicitly. Tune weights only on development cases. Report per-case outputs and aggregate denominators. No claim that similarity is probability.

## Milestone 4E closure

Closed incomplete at 39/90 paired executions on synthetic retrieval. 32 successful, seven failed and 51 unstarted. Retrieval passed 24/24 and conversational context passed 8/15. Paired profile and substitution tasks were unexecuted. Success was 82.05%. Tool selection and argument accuracy were each 86.59%. The sample had zero observed hard violations, accepted fabricated references or unauthorized mutations. 385,089 tokens across 130 provider requests cost an estimated $0.39864075. The 40% context reduction objective was not demonstrated. No strategy qualifies for production promotion.

C3 remains permanently unclassified. Policy 4E.2 stopped at C5 REFERENCE_4B with an unresolved exchange. Preserve the [closure report](reports/4E-closure-review.md), diagnostics, policies and hashes. Do not resume or run variability. See the [paired records](reports/4E-final-combined.json) and [sanitized diagnostics](reports/4E-final-diagnostics.jsonl).

## Milestone 4F closure

Offline verification passed. The full regression recorded **612 passed, zero failed and three expected integration skips**. The [original rehearsal](reports/4F-validation-assessment.md) exposed S42. The correction recognizes substitution intent before resolving the recipe reference. S42 is a development regression. The [corrected rehearsal](reports/4F-rehearsal-corrected.json) passed 12/12 tasks and both native metrics scored 16/16. Excluding S42 leaves 11/11 tasks and 13/13 on each metric. These are scripted results.

The [live records](reports/4F-validation.json) cover two successful retrieval tasks and one interrupted context task. Nine tasks never started. No safety violations were observed within that sample. Seven requests, zero retries and four correlated native exchanges were recorded. Both native metrics scored 4/5 when the interrupted slot was counted. Live detail routing and confirmations remain unevaluated. Different datasets and protocols prevent a controlled 4E–4F comparison. Production-wide accuracy and token savings remain unestablished.

### C41 accounting

The interrupted response reported 621 prompt, 32 output and 653 total tokens. The [raw journal](reports/4F-validation.jsonl) shows a missing thinking count. The existing aggregate uses zero for that missing value. The provider did not confirm zero thinking tokens. The guard stopped before tool dispatch.

Six fully accounted requests cost an estimated $0.01078050. Using total minus prompt for generated tokens across all seven gives 9,415 − 7,980 = 1,435. The inclusive estimate was **$0.01136625** at the then-applicable rates, with thinking counted once. This estimate does not establish the missing field or the final bill.

Preserve the [final review](reports/4F-final-review.md), [five evidence hashes](reports/4F-final-review.json) and [28 historical hashes](reports/4F-before-routing.json). The [4F plan](evaluation/RELIABILITY.md) describes the original protocol. The closed series must not be resumed. Streamlit distinguishes provider-reported values, missing metadata, derived values and estimated expenditure. Live acceptance and unrestricted production release remain unapproved.

## Agent and context
Script multi-turn tasks: profile updates, search, missing ingredients, recipe details, substitutions, no-match and tool failure. Define task success and correct tool/arguments before running. Compare full-context baseline to selective retrieval with same model and tasks; measure prompt tokens, total tokens, latency, task success and constraint adherence. Report token reduction = (baseline - selective)/baseline when baseline positive. Do not claim improvement if quality falls without reporting tradeoff. Separate mocked tests from live model runs.

## Reproducibility
Run `python -B -m evaluation.evaluate --runs 30` for the original profiles and `python -B -m evaluation.semantic` for the retrieval comparison. Both require configured MySQL. The latter requires the existing index. See [the runbook](evaluation/RETRIEVAL.md) for setup and denominators. Provide CLI, machine-readable outputs and summary tables; no paid calls by default. Track failures, retries, missing usage metadata and cold/warm latency separately. Do not fabricate results or use test counts as accuracy. Keep real credentials and private user data out of fixtures.
