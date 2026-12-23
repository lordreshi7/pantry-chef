# Local cookbook retrieval

Use the existing Windows x64 Python 3.13 environment. The optional pins in
`requirements-retrieval.txt` include the base requirements. Obtain approval
before installing packages or downloading weights. The encoder expects the
cached MiniLM snapshot pinned in `app/embeddings.py`. It uses CPU inference
and refuses network model loading.

## Reproduce

From the repository root in the activated environment, run the offline suite
with database integration disabled. Enable the two optional local tests only
after the packages and cached weights are available.

```powershell
$env:HF_HUB_OFFLINE = "1"
$env:HF_HUB_DISABLE_TELEMETRY = "1"
$env:ANONYMIZED_TELEMETRY = "False"
$env:OMP_NUM_THREADS = "4"
$env:MKL_NUM_THREADS = "4"
$env:RUN_DB_INTEGRATION = "0"
python -B -m pytest -q -rs -p no:cacheprovider
$env:RUN_CHROMA = "1"
$env:RUN_LOCAL_MODEL = "1"
python -B -m pytest -q tests/test_retrieval.py
```

These next commands use local MySQL with the configured runtime account.
The first writes the derived local index under `.pantry/chroma`. It reports
stale records without deleting them. Stop on a mismatch. For reconciliation
obtain explicit approval for the listed IDs and reload the complete SQL
source before passing those exact IDs as `approved_stale` to `RecipeIndex.sync`.
Do not reconcile from filtered search results.

```powershell
python -B -m scripts.index_recipes
python -B -m evaluation.evaluate --runs 30
python -B -m evaluation.semantic
```

## Query contract

Pass a fresh read-only repository and source fingerprint to
`app.retrieval.retrieve`. Hard restrictions must be structured UserProfile
fields. Free text influences ranking only. A missing pantry or no ingredient
overlap yields no ordinary recommendations. Explicitly request `cook_now=True`
to prioritize complete matches regardless of semantic rank.

Cosine distance is one minus cosine similarity. The relevance score is
`1 - distance / 2` after checking distance bounds. It is not a probability.
The default hybrid score is `0.6 * feasibility + 0.4 * relevance`.
Inspect the returned mode, fallback reason and explanation before display.
Each hit contains the current SQL match, semantic score and hybrid score.
The last two are absent in structured mode. A positive score alone cannot
prove a query is answerable.

## Benchmark version 1

Labels were manually assigned before retrieval. Cases 1 through 6 are for
development and 7 through 24 are for final evaluation. Every profile gets
the base pantry plus the named additions. A grade of 3 means a close match,
2 a useful alternative and 1 a weak match. Unlisted recipes score zero.
The eligibility lists encode hard constraints independently of relevance.
The evaluation joins external numbers to R001 through R020 only within the
reviewed source. The score arrays contain SQL ID, feasibility, relevance and
hybrid score in that order. Fixed precision denominators penalize short lists.
Recall, NDCG and reciprocal rank exclude cases with no positive labels.
Reciprocal rank is truncated at five. Latencies use milliseconds and report
median, nearest-rank p95 and count. The benchmark fails on unintended fallback.
