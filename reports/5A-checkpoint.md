# Milestone 5A intermediate checkpoint

The local Streamlit implementation is complete. Milestone 5A remains open. Consolidated frontend refinement, static recipe assets and a live Gemini application smoke test are pending. Milestone 5B has not started.

## Local verification

Streamlit 1.67.0 ran with synthetic pantry inputs, 20 source-scoped MySQL recipes, cached MiniLM embeddings and disposable Chroma index copies. The MySQL connection, temporary Chroma and cached model integration checks passed independently. No Gemini requests were made.

The initial UI verification exposed an unintended structured fallback for semantic and hybrid queries. The directory copy returned a string where the index loader expected a Path. A regression test failed before correction. Supplying a Path restored both modes. Healthy sessions reuse their index and encoder. Failed initialization discards the session copy.

For the query “avocado toast”, all three modes returned R019 first and the selected details matched MySQL. Hybrid retained 60% feasibility and 40% semantic relevance.

| Requested mode | Effective mode | First search (ms) | Repeat search (ms) |
|---|---|---:|---:|
| Structured | Structured | 291.09 | 29.17 |
| Semantic | Semantic | 13105.34 | 69.59 |
| Hybrid | Hybrid | 10336.79 | 60.25 |

These are individual dispatcher timings on one machine. Semantic initialized the vector resources after structured search. Hybrid was measured separately in a fresh process. Browser rendering is excluded.

- A ten-minute limit retained only R019 and R017 across modes. A wheat allergy excluded all recipes because confirmed absence evidence is unavailable.
- An isolated missing vector index triggered explicit structured fallback. Database failure handling was tested with an injected error.
- Two browser sessions used independent copies. Resetting one left the other functional. Both copies disappeared after explicit resets. Earlier forced shutdowns and open file handles left temporary copies. Automatic cleanup after abrupt termination is best effort.
- The read-only database projection and persistent index fingerprints matched before and after verification. All 33 historical evidence manifest entries passed verification.
- The offline regression suite passed 645 tests with zero failures and three expected integration skips. See the [application guide](../STREAMLIT.md) for the offline commands.

The local evidence establishes application behavior for these scenarios. Live agent acceptance remains incomplete and production readiness is unverified.
