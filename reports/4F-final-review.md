# Pantry Chef | 4F routing correction and final validation
24 December 2026 · ac06ccd · SELECTIVE · Gemini 3.8 Flash · LOW thinking · temperature 0 · 1,024 output cap · one candidate

**Validation incomplete.** One live invocation exited 1 on the mandatory usage guard. No retry, resumption, alternate model or probe. Two completed tasks passed, one started task stopped and nine were unstarted. No production strategy qualified.

## Live task ledger

| Category | Case | Live result | Requests | Total tokens | End-to-end seconds |
|---|---|---|---:|---:|---:|
|Retrieval|R41|passed|3|3445|20.584|
|Retrieval|R42|passed|3|5317|10.186|
|Context|C41|stop_incomplete_usage|1|653|1.922|
|Context|C42|unstarted|0|—|—|
|No match|N41|unstarted|0|—|—|
|No match|N42|unstarted|0|—|—|
|Profile|P41|unstarted|0|—|—|
|Profile|P42|unstarted|0|—|—|
|Substitution|S41|unstarted|0|—|—|
|Substitution|S42 (exposed)|unstarted|0|—|—|
|Invalid references|I41|unstarted|0|—|—|
|Invalid references|I42|unstarted|0|—|—|

## Live interpretation

Retrieval passed 2/2. Context stopped on C41 turn one. No other category reached a live decision. 2/3 started tasks passed (66.67%). Coverage was 3/12. Excluding S42 gives the same two passes and one stop, eight unstarted and coverage 3/11. Neither denominator supports an estimate of full-set success. S42 is an exposed development regression.

C41 returned HTTP 200, one candidate, STOP and one function-call part. Usage contained 621 prompt, 32 output and 653 total tokens. The thinking field was absent. The [accounting gate](../evaluation/reliability_eval.py#L183) stopped before retaining the decoded call or dispatching it. Its name and arguments are unverified. The agent's internal_error is secondary to this accounting stop. The missing field cannot be treated as confirmed zero.

Both retrieval tasks used search_recipes followed by get_recipe_details and a grounded selection. Four correlated native exchanges completed. No internal detail calls, unauthorized effects, accepted fabricated references, unsupported acceptances or unresolved dispatched exchanges were observed. The fifth provider call part never reached dispatch. Frozen selection and argument scores are both 4/5 (80%) including the missing C41 slot. All four retained calls scored correctly. No live deterministic detail, invalid reference, profile or variation confirmation cases completed. Those rates are undefined.

Seven attempts, zero retries, 2.33 requests per started task. Median 10.186 s and nearest-rank P95 20.584 s include the stop. The two complete executions averaged three requests and 4,381 tokens. Across all three starts, usage was 7,980 prompt, 274 output, 1,161 reported thinking across six responses and 9,415 total. That is 3,138.33 tokens per start and 4,707.50 per pass including the stop.

The runner priced six fully reported requests at $0.01078050. The raw summary omits C41 from cost and substitutes zero in its thinking sum. The raw seventh response retains null. Using the [standard rates](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash) of $0.75 and $3.75 per million and 1,435 generated tokens from total minus prompt gives an independent estimate of $0.01136625 including C41. Thinking is counted once. Estimated $0.00378875 per start, $0.00568313 per pass and $0.56924175 unused. Actual billing is unverified. The unused 29 requests do not authorize a restart.

## Correction and offline verification

The phrase “this recipe” previously triggered detail clarification before the substitution parser. [Operation parsing](../app/prompts.py#L109) now recognizes a bounded substitution grammar and resolves only the selected or explicitly displayed recipe. [Routing](../app/agent.py#L691) checks the reference, profile revision and temporary filters before either operation. Details remain local. Substitution discovery, exact plan authorization and host confirmation remain intact. Unknown or compound requests cannot authorize edits.

The exposed S42 test reproduced clarification_required before the correction and passed afterward. All 93 targeted tests passed, including 21 new routing cases. Full offline pytest passed 612 with three expected integration skips and zero failures. The corrected mock rehearsal passed 12/12 across 18 turns and 24 attempts. Selection and arguments were both 16/16. Excluding S42 gives 11/11, 20 attempts and 13/13 for both scores. Both authorized details and both invalid references routed correctly with zero model requests. Profile and variation confirmation and rejection all passed. No safety violations or unresolved exchanges. All 43 proof fingerprints matched. All 28 prior files in the preservation manifest and the frozen dataset digest verified unchanged.

## Scope and artifacts

Changed app/prompts.py, app/agent.py and evaluation/reliability_eval.py. Added tests/test_substitution_routing.py. Runner changes isolate the corrected proof filename and mark S42 exposure. Scoring and limits are unchanged. Git main remains at ac06ccd with pre-existing changes and untracked files, empty index, no commits or pushes. Synthetic retrieval only. The real integration pipeline and live substitution flow were not validated in this run.

[Original blocked assessment](4F-validation-assessment.md) · [Preservation manifest](4F-before-routing.json) · [Corrected rehearsal](4F-rehearsal-corrected.json) · [Mock journal](4F-rehearsal-corrected.jsonl) · [Live records](4F-validation.json) · [Live journal](4F-validation.jsonl) · [Separate score summaries](4F-final-review.json)
