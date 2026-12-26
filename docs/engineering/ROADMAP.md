# Pantry Chef roadmap

The planned portfolio MVP concludes with 5E. Unrestricted production release remains unapproved.

## 0 — Baseline and cleanup · complete

Fixed configuration example, dependency encoding, lazy database initialization, extractor cleanup and test cache isolation. The obsolete source archive is retained locally.

## 1 — MySQL persistence · complete for MVP

- **1A** implemented relational models and lossless, ordered Pydantic mapping.
- **1B** added the transactional repository, stable IDs, shared vocabulary reuse and rollback tests.
- **1C** added Alembic and validated snapshots. Rehearsed upgrade, downgrade, re-upgrade, drift, privilege and integrity checks in isolated MySQL.
- **Database completion** applied the application migration and completed repeatable ingestion. Preserved JSON and the separate demo. Verified 20 primary recipes and 21 total.

## 2 — Structured recommendations · approved and committed

Implemented quantity-aware matching, conversions, serving adjustments, hard restrictions, deterministic ranking and eight labelled profiles. Milestone 3 refined empty inventory, dietary intent and zero-overlap behavior.

## 3 — Semantic and hybrid retrieval · complete

Local MiniLM and persistent Chroma support source-specific indexing, incremental updates, stale detection and structured fallback. Completed mocked tests, temporary Chroma tests, local model demonstration and a 24-query comparison. See the [retrieval runbook](../../evaluation/RETRIEVAL.md). Keep the 60/40 hybrid weighting.

## 4 — Bounded cooking assistant · closed

- **4A–4D** introduced session state, validated tools, a bounded native Gemini loop, context strategies and a deterministic experimental substitution catalog. Profile edits and variations require host confirmation.
- **4E** recorded 39/90 paired executions. 32 passed and seven failed. Success was 82.05% and both tool metrics were 86.59%. The 40% token reduction objective was not demonstrated. [Historical evidence](../../reports/4E-closure-review.md) is preserved.
- **4F** added request-boundary checks, repeated-search prevention, local detail resolution, intent-specific tool declarations and generation controls. The S42 correction separates the substitution operation from the recipe reference. S42 is exposed. All 12 corrected mock tasks passed, with 16/16 for both tool metrics. Regression passed 612 tests with zero failures and three expected skips.
- The [live series](../../reports/4F-final-review.md) stopped on C41. Two tasks passed, one was interrupted and nine never started. Live acceptance remains incomplete. Production-wide reliability and token savings remain unestablished.

## 5A — Closed for development

Frontend, static illustrations and local retrieval integration are complete. Two offline rehearsals passed all four scenarios after correcting evidence recovery. The original live application test remains inconclusive. Historical usage is unknown and the repeat was deferred. Live acceptance remains incomplete.

## 5B — YouTube recipe drafts

Native clipped video input, strict structured extraction, profile-aware comparisons and separate analytics are implemented. Mocked SDK checks cover the ten-minute request. Individual hosted trials produced partial drafts for both video formats, including a [7 min 31 s hosted trial](../../EVALUATION.md#hosted-video-smoke-test) with the extended limit.

## 5C — Hosted portfolio demo

Structured discovery uses a verified 20-record snapshot. Local cloud-mode Chrome checks passed. The [hosted app](https://pantry-chef-ai.streamlit.app/) protects Gemini access separately.

## 5D and 5E — Hosted corrections and portfolio closure

Conversational selection, temporary ingredients, video comparisons, session analytics and responsive workspace presentation are complete for portfolio use. See [verification scope](../../README.md#evidence).

## Beyond the portfolio scope · production evaluation

Retain both existing benchmarks. Add fresh labels for unsupported queries, preference tradeoffs and more varied inventories. Verify agent performance, clean setup, offline CI, Docker, README, ERD and secret exclusion. Publish measured limitations alongside results.
