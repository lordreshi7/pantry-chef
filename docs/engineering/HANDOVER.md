# Pantry Chef engineering handover

## Portfolio MVP · 5E portfolio closure

The Streamlit implementation is complete. Start with the [application guide](../../STREAMLIT.md). Structured, semantic and hybrid discovery passed local integration verification. The [checkpoint summary](../../reports/5A-checkpoint.md) records the original fallback defect, correction and cleanup limitations. See the [current verification summary](../../README.md#evidence) for offline and hosted results.

Keep the authoritative MySQL connection read-only during discovery. Each session lazily opens a disposable Chroma snapshot using a Path destination. Reset closes the client before releasing the snapshot. A disconnected tab can retain its session and abrupt process termination can leave temporary files. Preserve structured fallback, explicit profile confirmation and independent telemetry for provider-reported and derived values.

The six workspaces share one Kitchen. Search settings survive profile review while confirmation expires the previous results. The pinned local manifest covers 17 recipe illustrations and intentional placeholder mappings for R005, R017 and R018. Follow the [asset review instructions](../../STREAMLIT.md#recipe-illustrations) when replacing images. The original live 5A execution remains inconclusive after a final export error. Its usage and charges are unknown. All 23 offline recovery checks passed and the repeat live test was deferred. Preserve the original local marker and report.

**5B** uses a separate single-request Gemini video service. Drafts never enter the cookbook or chat context. Individual hosted trials produced drafts for regular and short videos. See the [user-observed hosted trial](../../EVALUATION.md#hosted-video-smoke-test) under the ten-minute limit. Automated transport checks use mocks.

**5C** uses [Community Cloud settings](../../DEPLOYMENT.md) and a structured-only repository. The snapshot was compared field for field with all 20 read-only MySQL projections. The exporter refuses to replace an existing file. For future refreshes use a separate clean export location, review the data and checksum before updating the pin in `app/demo.py`. Never put private recipes or user details in this file. The [public portfolio app](https://pantry-chef-ai.streamlit.app/) requires private access for Gemini. Chrome verified cloud mode locally without credentials, a database connection or vector services.

## Milestone 4 closure

Live acceptance remains incomplete. No context strategy is certified for unrestricted production release. The [evaluation record](../../EVALUATION.md) links the separate 4E and 4F datasets, results and limitations. Preserve the closed journals and manifests. Do not rerun or resume these evaluations.

- 4E closed at 39/90 paired executions, 32 passes and seven failures. Success was 82.05% and both native tool metrics were 86.59%. Token savings were not established.
- 4F passed 612 offline tests with zero failures and three expected skips. The corrected rehearsal passed 12/12 tasks and scored 16/16 for selection and arguments. Treat S42 as exposed development evidence.
- The seven live requests had zero retries. Two tasks passed, C41 was interrupted and nine were unstarted. The inclusive estimate was $0.01136625. No safety violations were observed in this limited sample.

## Integration boundaries

Keep a separate ChefSession for each user session. Use ChefAgent for bounded turns, intent-specific tools and deterministic authorized details. Keep confirmation in the application. The S42 correction recognizes the operation before resolving a recipe reference. Maintain temporary restrictions, repeat-search prevention and generation limits. Keep experimental substitutions isolated from production.

Preserve missing provider fields explicitly. C41 reported 621 prompt, 32 output and 653 total tokens. Thinking was missing. The existing aggregate contributes zero for that field. Treat this as a placeholder only. Separate provider values, derivations and cost estimates. The accounting guard stopped before tool dispatch.

## Earlier checkpoints

| Commit | Completed work |
| --- | --- |
| `9fb6816` | 0 — Lazy database setup, configuration and baseline tests |
| `36316a7` | 1A — Relational models and lossless recipe mapping |
| `accd732` | 1B — Transactional repository and persistence tests |
| `21ce5b5` | 1C — Alembic revision, rehearsal and validated read projection |
| `878d354` | Database completion — MySQL migration and repeatable cookbook ingestion |
| `bca354b` | 2 — Quantity-aware pantry matching and constraints, approved for MVP |
| `a232c88` | 3 — Semantic and hybrid retrieval |
| `dda1ba9` | 4A–4C — Bounded agent and context engineering |
| `ac06ccd` | 4D — Deterministic substitution engine |
| `000b324` | 4E — Evaluation and diagnostic evidence |

## Working architecture

The goal is to help a cook find recipes they can actually make and explain what is missing. Search combines factual recipe text with deterministic quantity and restriction checks.

| Path | Responsibility |
| --- | --- |
| `app/pdf_parser.py`, `app/extractor.py`, `app/storage.py` | PDF parsing, Gemini extraction and preserved JSON path. Existing stored recipes need no extraction for search. |
| `scripts/migrate_json_to_mysql.py`, `scripts/ingest_cookbook.py`, `app/source_identity.py` | Legacy migration, cookbook ingestion and source identity. Reuse the reviewed PDF fingerprint constant `DIGEST`. |
| `app/database.py`, `app/import_database.py` | Lazy engine/session getters and guarded local runtime sessions. |
| `app/models.py`, `app/recipe_mapper.py`, `app/recipe_repository.py` | SQLAlchemy tables, ordered mapping and source-scoped transactions. Updates retain SQL IDs. ORM deletion removes owned details and preserves shared vocabulary. |
| `app/schemas.py` | Pydantic boundaries. `StoredRecipe` combines a recipe snapshot, internal ID and allergen evidence. Profiles and inventories remain session-scoped. |
| `app/normalization.py`, `app/allergens.py`, `app/matching.py` | Curated aliases, compatible unit conversion, exclusions, serving scaling, quantity shortfalls and feasibility. |
| `app/embeddings.py`, `app/vector_store.py`, `scripts/index_recipes.py` | Recipe-only documents, local CPU encoding, collection checks and incremental synchronization. |
| `app/retrieval.py` | Public `retrieve(repo, source, user, query, ...)` API. Returns ranked hits, effective mode, fallback, explanation and timings. |

**MySQL** runs locally on port 3306. Last verified server was 8.0.46. Application schema `pantry_chef` is at `0001_recipes` with ten application tables and one Alembic table, InnoDB and utf8mb4. The isolated rehearsal schema is `pc1cverify`. Runtime has table-level CRUD only. Use a fresh read-only transaction per search to avoid stale snapshots. External IDs can repeat across sources. Join by stable SQL ID and keep all detail lookup source-scoped.

**Index** lives under ignored `.pantry/chroma`. The source-specific collection contains 20 sample recipes R001–R020. The legacy demo remains in MySQL, giving 21 total. Local `sentence-transformers/all-MiniLM-L6-v2` uses the cached revision pinned in `app/embeddings.py`, 384 normalized dimensions and cosine distance. The first build took 37.52 s and occupied 565,412 bytes. A repeat skipped all 20 with no stale IDs. The 21-row projection checksum was unchanged.

Index refresh is a separate operation after ingestion. Text hashes skip unchanged documents. Current SQL quantities and restrictions are always reloaded. Missing, stale, partial or incompatible vectors trigger explicit structured fallback. Keep an encoder/index instance available for warm requests. Whole-source validation and ranking are practical at this size. Concurrent synchronization and large-corpus candidate recall remain unverified.

## Reproduction

Windows x64, PowerShell, existing Python 3.13.7 virtual environment. Base local pins are in `requirements-local.txt`. Optional `requirements-retrieval.txt` includes them plus ChromaDB 1.5.9, Sentence Transformers 5.7.0, CPU Torch 2.16.0 and Transformers 5.27.1. The approved installation passed `pip check`.

From the project root in a fresh PowerShell session, run the offline suite with integrations disabled.

```powershell
.\.venv\Scripts\Activate.ps1
$env:RUN_DB_INTEGRATION = "0"
$env:RUN_CHROMA = "0"
$env:RUN_LOCAL_MODEL = "0"
python -B -m pytest -q -rs -p no:cacheprovider
```

See [evaluation/RETRIEVAL.md](../../evaluation/RETRIEVAL.md) for offline model settings, four-thread configuration, opt-in tests and refresh commands. The following evaluations require the configured local runtime and read MySQL. Use a fresh shell if offline testing disabled dotenv loading. The second also needs the existing index.

```powershell
python -B -m evaluation.evaluate --runs 30
python -B -m evaluation.semantic
```

## Historical Milestone 3 retrieval evidence

- Offline **185 passed, 0 failed, 3 skipped**. With temporary Chroma and real cached MiniLM enabled **187 passed, 0 failed, 1 skipped** in 38.90 s. The database integration test remained disabled. Read-only MySQL demonstrations ran separately. Four Chroma legacy embedding configuration warnings remain.
- Original eight profiles in `evaluation/test_cases.json` and `ground_truth.json` retained 43/43 quantity statuses, ingredient precision/recall/F1 of 1.0, P@3 0.667, Recall@5 0.958 and NDCG@5 0.943. Suppressing zero overlap reduced results from 52 to 35 with zero violations. The original holdout informed an equipment fix, so interpret it as exploratory.
- New benchmark has six development and 18 final queries. Precision includes all 18. Recall, NDCG and reciprocal rank exclude three with no relevant answers. Eight independent numerical shortfalls matched.

| Mode | P@3 | P@5 | Recall@5 | NDCG@5 | MRR@5 | Warm median / p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Structured | .222 | .178 | .633 | .492 | .516 | 18.43 / 23.50 |
| Semantic | .407 | .267 | .978 | .968 | .956 | 28.00 / 30.52 |
| Hybrid | .315 | .233 | .833 | .649 | .700 | 30.88 / 33.34 |

Each mode returned 77 rows with zero labelled violations and only three fully feasible hits. All correctly withheld two blocked requests but returned unrelated food for chocolate ice cream. Cold semantic startup took 12.07 s. These are small synthetic samples.

## Decisions and open issues

- Hard restrictions must be explicit profile fields. Text affects ranking only. Omitted equipment serializes as null, explicit `[]` means no tools. Unrestricted diet differs from an explicit non-vegetarian request. No sample recipe confirms allergen absence, so declared allergies currently block the entire sample. Never imply guaranteed safety.
- No required ingredient overlap means no ordinary suggestions, including an empty pantry. Unknown quantities get no quantity credit. Optional ingredients still contribute allergen evidence. Exact aliases and incompatible units limit coverage.
- Default hybrid weights remain 60% feasibility and 40% semantic. Pantry staples can outrank the requested dish. A 30/70 blend led development NDCG at .957 but was never tested on final cases. Collect new labels before changing weights or setting an abstention threshold. Use `cook_now=True` to prioritize complete matches.
- Database uniqueness and row-lock tests do not settle all concurrent writer races. Retry handling remains limited. MySQL DDL can implicitly commit.
