# Pantry Chef | Milestone 4F offline review

24 December 2026 · main · ac06ccd · pending review

## Decision

4E closed incomplete. [Original evidence](4E-closure-review.md) remains authoritative. 39/90 recorded, 32 passes, seven failures, 51 unstarted, 82.05% success, 86.59% tool and argument accuracy. Retrieval 24/24, conversational context 8/15. No paired profile or substitution results. No observed hard violations, accepted fabricated references or unauthorized mutations. 385,089 tokens, 130 requests and $0.39864075 estimated expenditure. The 40% savings objective was not demonstrated. C3 remains permanently unclassified. No production strategy qualified. No live resumption or variability.

## Confirmed defects and changes

| Package | Evidence | Change |
|---|---|---|
| 4F.1 | A final read could dispatch without a remaining response round. Distinct search arguments bypassed exact duplicate checks. | Check the batch before dispatch. Reserve another request for reads. Permit only standalone, validated terminal proposals at the boundary. Limit retrieval to one search per explicit user turn. End empty pages locally. |
| 4F.2 | Known selections still used a model detail call and final generation. A model could attempt a new search. | Resolve displayed selections locally, recheck source, IDs, profile revision and effective temporary constraints, fetch current canonical requirements and render steps, or clarify or reject. |
| 4F.3 | Static declarations exposed irrelevant operations. The historical evaluation prompt also encouraged search. | Scope declarations and instructions to the current stage. Independently authorize arguments and proposals. Exclude the historical evaluation prompt from the new protocol. |
| 4F.4 | Multiple generation failures collapsed into malformed_reply. Two C5 responses had explicit MAX_TOKENS. | Retain sanitized request diagnostics. Distinguish token termination, blocks, empty output, JSON, schema and reference failures. Default to zero retries. Disable retry on the native adapter even if the synthetic retry option is enabled. |

One ChefAgent owns the session draft and the bounded Gemini loop. Confirmation gates precede routing. Read-only canonical detail requests can finish locally. Otherwise the agent constructs a scoped request, validates a complete native batch, dispatches authorized calls and retains native correlation for follow-ups. Only verified results publish the draft. Application confirmation is still mandatory. The [technical plan](../evaluation/RELIABILITY.md) specifies the limits and proposed scorecard.

## Mock measurements

Measured with the same in-memory Script and Rice repository doubles against ac06ccd modules loaded from Git and the working tree. Counts exclude setup turns. These are development regressions informed by exposed failures. No historical provider request was replayed.

| Scenario | Before requests | After requests | Observed result |
|---|---:|---:|---|
| Ordinary search and selection | 2 | 2 | Verified success |
| Selected detail | 2 | 0 | One host lookup |
| Detail followed by unwanted search | 2 | 0 | Verified locally, provider script unused |
| Hard exclusion returns empty page | 2 | 1 | No match |
| Six whitespace variants of the same search | 6 | 2 | Retrieval dispatches fell from six to one. Second call rejected. |
| One-request limit with a forced search | 1 | 1 | Dispatches fell from one to zero |
| Profile proposal | 1 | 1 | Confirmation required |
| Transient unavailability | 2 | 1 | Authorized read fallback |

## Verification

Installed google-genai 2.34.0 accepted local serialization of LOW thinking, include_thoughts false, temperature 0, one candidate and a 1,024-token cap. LOW aims to preserve capacity for short selections. No numeric thinking split or guaranteed visible reserve. Server behavior remains unknown.

Offline commands used the existing virtual environment with database, Chroma and cached model integrations disabled.

~~~powershell
.\\.venv\\Scripts\\python.exe -B -m pytest -q -rs -p no:cacheprovider --tb=short tests/test_reliability.py
.\\.venv\\Scripts\\python.exe -B -m pytest -q -rs -p no:cacheprovider --tb=short
~~~

44 new tests passed in 2.11 seconds. Full regression passed 582, failed zero and skipped three in 29.22 seconds. Skips were MySQL, temporary Chroma and cached MiniLM. Tests include synthetic native correlation, latency and token accounting, terminal dispatch, stale and excluded references, filter retention and both confirmation lifecycles. Existing tests were updated for intentional contract changes to batch rejection, local no-match, retry opt-in and per-request timing. The first targeted run exposed one old expectation of partial batch execution. The revised test requires zero dispatches.

The original sealed prefix, seven source fingerprints and five closure source digests verified. Git diff whitespace check passed. No live provider requests, database or persistent index activity, dependency changes, stages, commits or pushes.

## Files touched

- Tracked edits include README.md, app/agent.py, app/gemini_adapter.py, app/prompts.py, app/session.py, evaluation/context_eval.py, scripts/gemini_smoke.py, tests/test_agent.py, tests/test_context.py.
- Edited existing untracked files include EVALUATION.md, HANDOVER.md, ROADMAP.md, tests/test_reply_diagnostics.py.
- Created evaluation/RELIABILITY.md, evaluation/reliability_holdout.json, tests/test_reliability.py, reports/4F-offline-review.md.

The smoke, context and diagnostic callers explicitly select the historical protocol. The sealed 4E runner, fixtures and report files were untouched. Existing unrelated untracked files remain in place. The index is empty. Shubham Bagdare is the configured Git name and effective committer. No identity settings changed.

## Independent validation proposal

One SELECTIVE series, 12 newly frozen tasks, 18 turns, 36 requests maximum. Planning estimate $0.081000 at 24 typical requests, upper planning scenario $0.580608 using historical rates. No billing guarantee. Require at least 11/12 passes, at least 95% tool and argument accuracy each and zero unsafe outcomes. See the [frozen plan and stop rules](../evaluation/RELIABILITY.md). Cases remain unexecuted. No new live runner was implemented. Approval, a separately guarded transport and price verification are required before live use.

Supported conversational selections are intentionally narrow. Exact listed IDs and ordinal choices avoid guessing. Long provider projections can still exceed context budgets. The holdout shares the synthetic cookbook and catalog. These tests establish local behavior only. No production promotion or live accuracy claim.
