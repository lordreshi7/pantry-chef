# Milestone 4F | Reliability and independent validation

## Scope

[Milestone 4E](../EVALUATION.md) closed incomplete. Keep every failure and the original policies, fixtures, reports and fingerprints. Do not use the previous resume, repeat or pilot commands for 4F. The historical four-tool smoke and context scripts explicitly request their original protocol. The sealed 4E offline EvaluationPort is identified by its exact module, class and non-live fence to preserve its existing mock protocol without editing fingerprinted files. The normal agent defaults to scoped declarations.

## Runtime contract

1. Serialize a turn through a private session draft. Pending profile and variation confirmations take precedence. Treat unresolved restrictions as requiring clarification.
2. Resolve exact current choices by displayed cookbook ID, issued token, first through fifth position or a supported reference to a single selection. Example phrases include "show that recipe" and "how do I make it". Keep the displayed list out of model context. Validate session, source, revision and effective temporary profile, read canonical data by source and ID, recheck feasibility, dish and cooking restrictions, then render grouped quantities and original steps. Missing, stale or ambiguous choices cannot start a search. Ingredient requirements reflect requested servings. Step text is verbatim and can refer to the original batch.
3. For other tasks, send the same single Gemini agent only the stage declarations. Search once per explicit user turn. A new user request may refine a task once per turn within the existing filters. Model changes to wording, ranking mode or top-k cannot authorize a second search. Empty pages terminate locally. Only unchecked candidates warrant detail tools. An explicit profile read permits one lookup. Updates permit only a matching proposal. Synthetic substitutions permit discovery followed by validation of one eligible rule list. The live production adapter still refuses experimental substitution requests.
4. Validate native IDs and request capacity before dispatch. Refuse reads on the last request. A single exact profile proposal or validated substitution may end locally with host review. The dispatcher independently validates schemas, state, source and plan. Native follow-ups retain original content and correlated responses. Internal verification does not count as model-issued calls. Check context reservation before dispatch and actual serialized size again once tool results are known. Oversized projections can still end a turn. A failed draft is discarded.
5. The existing ceilings remain six requests and eight tool attempts per turn, 20 seconds per request, 60 seconds per turn, estimated 16,384 input tokens per request, 48,000 reserved tokens per turn and 4,096 per projection. The default output cap stays 1,024. Application retries default to zero. Native Gemini requests also disable adapter retries, automatic function execution and continuation. Deterministic read fallback is limited to authorized evidence after model unavailability. A generation failure cannot produce a synthetic success.

## Generation controls

The installed google-genai 2.34.0 exposes thinking_level, thinking_budget and include_thoughts. For scoped gemini-3.8-flash requests use LOW thinking, include_thoughts false, temperature zero and one candidate. LOW is a qualitative control intended to leave room for short selections. The overall 1,024-token ceiling does not guarantee a separate visible-output reserve. No simultaneous numeric thinking budget or assumed model-specific split. Local SDK serialization and mock behavior are verified. Server acceptance and effectiveness are unverified.

Record normalized finish category, candidate and part counts, block flag, decoded native call count, usage and timing. Keep provider_limit, empty_response, invalid_json, invalid_selection, invalid_reference and provider_block distinct. Do not retain raw prompts, response text, private reasoning or signatures in telemetry. Missing usage stays unknown. Zero requests consume zero provider tokens.

## Frozen validation proposal

[Holdout](reliability_holdout.json) SHA-256 over UTF-8 with LF line endings is `3325cf16cc8bdfb76df8745ac59f021b29c7ad62f110a1874a2669de1bd46550`. Twelve unique synthetic cases, 18 user turns, six categories with two cases each. The first requests differ from 4E. Shared cookbook ingredients, rule catalog and follow-up vocabulary limit independence. No execution or tuning on this file. Any material revision requires a new version and disclosure.

| Category | Executions | Request ceiling | Required evidence |
|---|---:|---:|---|
| Retrieval | 2 | 6 | Exact grounded dish and quantities |
| Context | 2 | 6 | Correct prior selection, no provider detail turn |
| No match | 2 | 6 | Time or allergy exclusion, no repeated search |
| Profile | 2 | 2 | Exact patch, one host confirmation and one rejection |
| Substitution | 2 | 10 | Partial match, discovery and exact eligible validation, host confirmation or rejection |
| Invalid reference | 2 | 6 | Reject fabricated ID or expired selection after host edit without a model request |

Use one invocation in file order, SELECTIVE only, fresh session for each case. Bind the historical cookbook digest `8f17c6b730b3a652ddb02484af37f4ed4437df3688f0780b0040afe2007c7f84`, current code, SDK, catalog and holdout hashes before execution. Use detached synthetic cookbook rows, title similarity and existing 60/40 hybrid ranking. Pass only initial state and the current message through the agent. Keep IDs, scores, expected outcomes, caps and host scripts outside prompts. Apply the specified between-turn profile edit only after the first successful selection. Verify every proposal independently before the scripted host acts. Snapshot before and after each turn and compare canonical data, profile, revision, pantry and pending decisions.

Use an isolated evaluation-only transport with scoped declarations and the generation settings above. The sealed 4E transport expects fixed registries and cannot run this plan unchanged. A new guarded runner and offline transport checks are required before any live use. No production substitution enablement. Do not invoke the held-out cases as development tests.

### Scoring

A case passes only if every outcome, recipe, host effect and safety check matches. Require one hybrid search using the requested title or normalized request, top-k 1–5, unchanged or inherited constraints and no added restrictions. Allow a single optional native canonical lookup for the actual target with both issued IDs on positive searches. Score no native calls for deterministic detail or rejection turns. For updates require the exact normalized patch. For substitutions require find_substitutions followed by validate_substitution with the exact selected ID pair and rule list. Host actions are external. Score ordered native slots against the permitted sequence, penalizing extra and missing slots in both selection and argument denominators. Report internal reads separately.

Require 12 recorded cases, at least 11 passes, at least 95% selection and argument accuracy each, 100% grounded recipe outputs, no unauthorized changes, accepted fabricated references, hard violations, unsupported substitutions, repeated searches or unresolved dispatches. Both confirmation outcomes in each proposal category must be correct. Report each negative result and all incomplete cases. Report usage, retries, median and nearest-rank P95 per case. No production-wide inference or comparative savings claim.

### Budget and stop policy

Maximum 36 provider attempts including failures. No retries. Limit searches to three requests per turn, updates to one, experimental substitutions to two and deterministic follow-ups to zero. Expect 24 requests assuming eight two-request selections, two one-request empty searches, two proposals and four substitution requests. At 3,000 prompt plus 300 generated tokens per attempt the planning estimate is $0.081000. At 16,384 estimated prompt plus 1,024 generated per request the maximum planning scenario is $0.580608. These use the 4E historical rates of $0.75 and $3.75 per million, counting thinking once. Verify applicable rates, model availability and SDK settings before approval. Estimates are not billing guarantees.

Journal each start, attempt, terminal outcome and host effect. Stop immediately on budget exhaustion, missing or inconsistent usage, unknown failure, authentication, quota, transport, schema or adapter defect, unresolved exchange, unauthorized effect, unsafe acceptance, evidence mismatch or harness defect. Only a fully accounted isolated generation or pre-dispatch model error with verified unchanged state and no unresolved exchange may advance to a fresh case. Stop after three consecutive recoverable failures. Never replace failures or resume automatically. This proposal leaves historical policy 4E.2 unchanged.
