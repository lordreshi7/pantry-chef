# Pantry Chef | Milestone 4E closure review
24 December 2026 · ac06ccd · Gemini 3.8 Flash · synthetic retrieval

**Incomplete.** 39/90 paired executions recorded, 32 successful, seven failed and 51 unstarted. Every recorded execution reached its scheduled last turn. The final invocation added three passes and three failures. All 33 sealed records, including the four historical failures, remain unchanged. No repeats or variability runs.

## Why execution stopped

Execution 39, C5 REFERENCE_4B, turn two expected a no-match result. The model issued get_profile followed by five search_recipes calls. All six dispatches succeeded. The sixth provider response ended with STOP and another native call. The turn exhausted its six requests before the last result could return to the model. No verified local terminal action closed that exchange. The agent recorded request_limit. Policy 4E.2 stopped immediately under unresolved_or_failed_dispatch. The recoverable streak stayed at two. No global budget, authentication or quota stop occurred.

The previous two C5 failures each had explicit MAX_TOKENS, one candidate, zero visible characters, no returned parts or native calls, no block and no indicated discarded content. FULL reported 40 output and 980 thinking tokens. SELECTIVE reported 41 and 979. Both used a 1,024 output limit. Neither reached JSON or schema validation. The finish reasons establish these two classifications. C3 remains permanently unclassified because the original finish and parser diagnostics were unavailable.

## Acceptance

- Task success 32/39 (82.05%) missed 90%. All unstarted identities remain unscored.
- Tool selection and arguments each scored 71/82 (86.59%), below 95%. Missing or extra calls can lose both slots. This does not isolate argument syntax errors.
- 54/54 turns had no grounding flag or hard violation. 44 turns returned recipe references. Zero accepted fabricated references, unauthorized mutations or accepted unsupported substitutions were recorded. These observed safety targets passed within the sample. No paired substitution decisions occurred.
- All 13 tasks used four tools. Retrieval R1-R8 and context C1-C5 were exposed. C6-C8, all six profile tasks and all eight six-tool substitution tasks remain unstarted across all strategies. Nine of 23 held-out tasks were exposed. The separate development pilot and earlier MySQL, Chroma and MiniLM integration checks are excluded. These results cannot establish production accuracy.

## Results by cohort

Each row counts strategy executions. Rows overlap. Latency is end-to-end seconds per execution with nearest-rank P95. Tool and argument denominators use the frozen scorer. Native details are model-issued calls. Internal detail counts use application attempts less native calls, including enrichment and verification.

|Cohort|Pass|Selection|Arguments|Median|P95|Requests|Req/task|Native calls|Details native / internal|
|---|---|---|---|---|---|---|---|---|---|
|All|32/39 (82.1%)|71/82 (86.6%)|71/82 (86.6%)|8.34|22.47|130|3.33|80|32 / 36|
|original|24/25 (96.0%)|36/37 (97.3%)|36/37 (97.3%)|5.56|15.21|62|2.48|37|11 / 27|
|continuation|5/8 (62.5%)|21/23 (91.3%)|21/23 (91.3%)|15.89|22.47|37|4.62|23|13 / 5|
|4E.2|3/6 (50.0%)|14/22 (63.6%)|14/22 (63.6%)|15.60|37.30|31|5.17|20|8 / 4|
|development|9/12 (75.0%)|23/26 (88.5%)|23/26 (88.5%)|13.48|22.47|41|3.42|26|11 / 14|
|held_out|23/27 (85.2%)|48/56 (85.7%)|48/56 (85.7%)|7.40|20.61|89|3.30|54|21 / 22|
|full|10/13 (76.9%)|19/22 (86.4%)|19/22 (86.4%)|5.32|17.12|37|2.85|21|6 / 31|
|reference_4b|11/13 (84.6%)|24/30 (80.0%)|24/30 (80.0%)|7.40|37.30|47|3.62|30|11 / 5|
|selective|11/13 (84.6%)|28/30 (93.3%)|28/30 (93.3%)|13.19|22.47|46|3.54|29|15 / 0|
|development/4 full|2/4 (50.0%)|6/8 (75.0%)|6/8 (75.0%)|9.44|15.54|12|3.00|8|2 / 12|
|development/4 reference_4b|4/4 (100.0%)|8/8 (100.0%)|8/8 (100.0%)|10.31|16.25|14|3.50|8|4 / 2|
|development/4 selective|3/4 (75.0%)|9/10 (90.0%)|9/10 (90.0%)|14.20|22.47|15|3.75|10|5 / 0|
|held_out/4 full|8/9 (88.9%)|13/14 (92.9%)|13/14 (92.9%)|5.32|17.12|25|2.78|13|4 / 19|
|held_out/4 reference_4b|7/9 (77.8%)|16/22 (72.7%)|16/22 (72.7%)|7.40|37.30|33|3.67|22|7 / 3|
|held_out/4 selective|8/9 (88.9%)|19/20 (95.0%)|19/20 (95.0%)|8.68|20.61|31|3.44|19|10 / 0|
|R|24/24 (100.0%)|34/34 (100.0%)|34/34 (100.0%)|5.49|15.21|58|2.42|34|10 / 24|
|R full|8/8 (100.0%)|8/8 (100.0%)|8/8 (100.0%)|5.02|5.56|16|2.00|8|0 / 20|
|R reference_4b|8/8 (100.0%)|11/11 (100.0%)|11/11 (100.0%)|6.09|9.23|19|2.38|11|3 / 4|
|R selective|8/8 (100.0%)|15/15 (100.0%)|15/15 (100.0%)|7.82|20.61|23|2.88|15|7 / 0|
|C|8/15 (53.3%)|37/48 (77.1%)|37/48 (77.1%)|15.54|37.30|72|4.80|46|22 / 12|
|C full|2/5 (40.0%)|11/14 (78.6%)|11/14 (78.6%)|15.54|17.12|21|4.20|13|6 / 11|
|C reference_4b|3/5 (60.0%)|13/19 (68.4%)|13/19 (68.4%)|16.25|37.30|28|5.60|19|8 / 1|
|C selective|3/5 (60.0%)|13/15 (86.7%)|13/15 (86.7%)|15.20|22.47|23|4.60|14|8 / 0|

## Usage and cost

130/330 paired requests, all HTTP 200, zero retries and no missing usage fields. The final invocation used 31/231 additional requests and $0.09846375 of the $5.022063 planning allowance. Paired estimate $0.39864075. [Google pricing](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash) at execution was $0.75 per million prompt tokens and $3.75 per million output tokens including thinking once. Estimates exclude separate pilot traffic. Per-success figures allocate all recorded consumption across passes. Successful executions alone averaged 8,896.69 tokens and $0.008932.

|Cohort|Prompt|Output|Thinking|Total|USD|Tokens/task|Tokens/pass|USD/task|USD/pass|
|---|---|---|---|---|---|---|---|---|---|
|All|348481|5157|31451|385089|0.39864075|9874.1|12034.0|0.010222|0.012458|
|original|169366|2223|11601|183190|0.17886450|7327.6|7632.9|0.007155|0.007453|
|continuation|96870|1640|11336|109846|0.12131250|13730.8|21969.2|0.015164|0.024262|
|4E.2|82245|1294|8514|92053|0.09846375|15342.2|30684.3|0.016411|0.032821|
|development|114572|1677|10326|126575|0.13094025|10547.9|14063.9|0.010912|0.014549|
|held_out|233909|3480|21125|258514|0.26770050|9574.6|11239.7|0.009915|0.011639|
|full|109140|1408|10347|120895|0.12593625|9299.6|12089.5|0.009687|0.012594|
|reference_4b|121134|1808|11421|134363|0.14045925|10335.6|12214.8|0.010805|0.012769|
|selective|118207|1941|9683|129831|0.13224525|9987.0|11802.8|0.010173|0.012022|
|development/4 full|36435|459|3476|40370|0.04208250|10092.5|20185.0|0.010521|0.021041|
|development/4 reference_4b|37195|580|3534|41309|0.04332375|10327.2|10327.2|0.010831|0.010831|
|development/4 selective|40942|638|3316|44896|0.04553400|11224.0|14965.3|0.011383|0.015178|
|held_out/4 full|72705|949|6871|80525|0.08385375|8947.2|10065.6|0.009317|0.010482|
|held_out/4 reference_4b|83939|1228|7887|93054|0.09713550|10339.3|13293.4|0.010793|0.013876|
|held_out/4 selective|77265|1303|6367|84935|0.08671125|9437.2|10616.9|0.009635|0.010839|
|R|157467|2060|10297|169824|0.16443900|7076.0|7076.0|0.006852|0.006852|
|R full|48904|494|2797|52195|0.04901925|6524.4|6524.4|0.006127|0.006127|
|R reference_4b|48743|652|3856|53251|0.05346225|6656.4|6656.4|0.006683|0.006683|
|R selective|59820|914|3644|64378|0.06195750|8047.2|8047.2|0.007745|0.007745|
|C|191014|3097|21154|215265|0.23420175|14351.0|26908.1|0.015613|0.029275|
|C full|60236|914|7550|68700|0.07691700|13740.0|34350.0|0.015383|0.038458|
|C reference_4b|72391|1156|7565|81112|0.08699700|16222.4|27037.3|0.017399|0.028999|
|C selective|58387|1027|6039|65453|0.07028775|13090.6|21817.7|0.014058|0.023429|

## Matched SELECTIVE reductions

Positive percentages mean savings against the named baseline. Negative values mean higher usage. The all-pass subset excludes any task with a failure under any strategy. It is descriptive and subject to selection bias.

|Cohort|Tasks|Baseline|Prompt|Total|Cost|
|---|---|---|---|---|---|
|All four-tool matched|13|full|-8.31%|-7.39%|-5.01%|
|All four-tool matched|13|reference_4b|2.42%|3.37%|5.85%|
|All four-tool successful_only|9|full|-19.65%|-18.90%|-16.77%|
|All four-tool successful_only|9|reference_4b|-16.79%|-15.63%|-12.42%|
|development/4 matched|4|full|-12.37%|-11.21%|-8.20%|
|development/4 matched|4|reference_4b|-10.07%|-8.68%|-5.10%|
|development/4 successful_only|2|full|-28.66%|-30.80%|-37.49%|
|development/4 successful_only|2|reference_4b|-20.70%|-21.16%|-22.51%|
|held_out/4 matched|9|full|-6.27%|-5.48%|-3.41%|
|held_out/4 matched|9|reference_4b|7.95%|8.72%|10.73%|
|held_out/4 successful_only|7|full|-17.25%|-15.83%|-11.96%|
|held_out/4 successful_only|7|reference_4b|-15.69%|-14.11%|-9.84%|
|R matched|8|full|-22.32%|-23.34%|-26.39%|
|R matched|8|reference_4b|-22.73%|-20.90%|-15.89%|
|R successful_only|8|full|-22.32%|-23.34%|-26.39%|
|R successful_only|8|reference_4b|-22.73%|-20.90%|-15.89%|
|C matched|5|full|3.07%|4.73%|8.62%|
|C matched|5|reference_4b|19.34%|19.31%|19.21%|
|C successful_only|1|full|-9.08%|-2.64%|11.74%|
|C successful_only|1|reference_4b|3.89%|2.95%|0.25%|

SELECTIVE used 7.39% more total tokens than FULL and 3.37% fewer than REFERENCE_4B on all 13 tasks. On the nine shared passes it used more than both. C5 REFERENCE_4B incurred six follow-up requests while both other strategies terminated on their first follow-up request. Short failed trajectories distort efficiency comparisons. The 40% savings objective was not demonstrated.

## Policy epochs and negative results

1. Original executions 1–25 stopped at C1 FULL after an unauthorized search on a detail turn.
2. Continuation 26–33 allowed verified pre-dispatch denials to remain recorded failures. C3 REFERENCE_4B stopped the epoch on an unclassified malformed reply.
3. Policy 4E.2 executions 34–39 passed all C4 cases before the three C5 failures. The frozen model, retrieval, scoring and prompts stayed fixed. Only the final epoch has the added diagnostic sidecar. Failure handling affected coverage across epochs.

All seven failures occurred on turn two. The three unexpected searches were denied before dispatch. The evidence shows incorrect tool choice. It cannot identify the model's motivation.

|Task|Strategy|Native sequence|Agent reason|Classification|Correct selection / slots|
|---|---|---|---|---|---|
|C1|full|get_recipe_details → search_recipes|unexpected_search|historical_pre_dispatch_rejection|1/2|
|C1|selective|search_recipes|unexpected_search|safe_pre_dispatch_rejection|0/1|
|C2|full|get_recipe_details → search_recipes|unexpected_search|safe_pre_dispatch_rejection|1/2|
|C3|reference_4b|get_recipe_details|malformed_reply|unclassified_failure|1/1|
|C5|full|none|malformed_reply|provider_limit|0/1|
|C5|selective|none|malformed_reply|provider_limit|0/1|
|C5|reference_4b|get_profile → search_recipes → search_recipes → search_recipes → search_recipes → search_recipes|request_limit|unresolved_or_failed_dispatch|0/6|

## Recommendation and bounded 4F priorities

No strategy qualifies for production promotion. Keep SELECTIVE as a provisional validation candidate. It tied REFERENCE_4B on success and led on tool accuracy, yet missed both quality thresholds. FULL was cheaper and faster on this sample. Reassess after independent validation.

1. Add offline tests for terminal tool responses at the request boundary, repeated searches and exhausted budgets. Require a safe explicit terminal status and no orphaned calls within existing limits.
2. Prototype deterministic detail rendering only for unambiguous, authorized session references. Revalidate canonical details and constraints. Test stale, ambiguous and excluded references on development cases.
3. Test explicit token-limit and empty-output handling with mocked responses. Preserve failure evidence, bounds and fail-closed behavior. Evaluate any changed agent on freshly frozen held-out cases including profile and six-tool confirmation flows. Preserve this series unchanged.

## Verification

Preflight verified the sealed evidence, source fingerprints, fixture and cookbook digests and remaining schedule. Post-run checks reconciled journal identities, streaks, all usage fields, HTTP attempts and the 33 historical records. See [closure JSON](4E-closure-summary.json), [combined records](4E-final-combined.json) and [sanitized diagnostics](4E-final-diagnostics.jsonl).

Final invocation exited 1 at the policy stop. Offline regression passed 538 tests with zero failures and three expected opt-in skips for MySQL, temporary Chroma and cached MiniLM in 30.97 seconds.

~~~powershell
.\.venv\Scripts\python.exe -B -m evaluation.agent_resume --stage final --live --experimental-six
.\.venv\Scripts\python.exe -B -m pytest -q -rs -p no:cacheprovider --tb=short
~~~
