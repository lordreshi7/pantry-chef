# Pantry Chef 4F | Independent validation blocked

24 December 2026 · ac06ccd · SELECTIVE · offline only

**Preflight failed on S42. No live invocation.** The first turn returned the expected partial match. On turn two, [detail_intent](../app/prompts.py#L141) recognized “this recipe” and requested clarification. [ChefAgent](../app/agent.py#L691) accepted that intent before the [substitution branch](../app/prompts.py#L171) could run. Neither native substitution operation was requested. No proposal existed for host rejection. This is an application routing defect. No production or fixture changes were made.

## Rehearsal

| Category | Task | Result | Mock requests | End-to-end ms |
|---|---|---|---:|---:|
|Retrieval|R41|passed|2|92.8|
|Retrieval|R42|passed|2|137.5|
|Context|C41|passed|2|52.9|
|Context|C42|passed|2|52.7|
|No match|N41|passed|1|28.7|
|No match|N42|passed|1|31.9|
|Profile|P41|passed|1|28.7|
|Profile|P42|passed|1|27.0|
|Substitution|S41|passed|4|80.2|
|Substitution|S42|application_routing|2|49.2|
|Invalid references|I41|passed|2|45.3|
|Invalid references|I42|passed|2|63.5|

11/12 tasks passed (91.67%). Substitution passed 1/2 and the five other categories passed 2/2 each. The live gate required all offline checks to pass. The initial in-memory rehearsal also exhibited the same S42 failure. The durable rehearsal retains it. No paid probe, retry or live series ran.

- All 14 issued mock native calls had the right tools and arguments. Two omissions on S42 count against the 16 expected slots. Both scored metrics were 14/16 (87.5%), below 95%. The two omissions occurred before generation.
- Deterministic routing passed 4/4 with zero model requests. Both authorized details succeeded. Fabricated and stale references were rejected. Ten internal detail reads comprised eight search verifications and two explicit selections. Independent scorer checks were excluded.
- Nine native follow-ups correlated. Zero unresolved exchanges, repeated retrievals, observed hard violations, accepted fabricated references, unauthorized mutations or unsupported acceptances. Profile confirmation and rejection passed. Variation confirmation passed. Variation rejection was untested in the rehearsal.
- 22 mock attempts, zero retries, 1.83 mock requests per task, median 50.96 ms and nearest-rank P95 137.46 ms. Synthetic usage counters recorded 2,200 prompt, 440 output, 220 thinking and 2,860 total tokens. That is 238.33 per execution or 260 per success including failures. The rehearsal JSON usd field prices artificial counters for accounting tests only.
- Actual provider requests and all four live token counts were zero. Actual spend was $0. The full $0.580608 planning allowance remains unused. No live execution or success denominators exist for unit costs, latency or accuracy.

## Verification and readiness

The frozen digest is `3325cf16cc8bdfb76df8745ac59f021b29c7ad62f110a1874a2669de1bd46550`. All 12 opening requests differ from 4E. Shared cookbook material and follow-up language limit independence. The model receives session context, the user turn and native exchanges. Scores and host actions remain outside that input. Historical 4E evidence and sealed hashes verified separately.

[Google pricing](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash) supported $0.75 per million prompt and $3.75 per million generated tokens through December 31, 2026. [LOW thinking](https://ai.google.dev/gemini-api/docs/thinking) is listed for Gemini 3.8 Flash. At 36 attempts using 16,384 estimated input and 1,024 generated tokens each, the planning scenario was $0.580608. Server compatibility was not exercised.

The offline command `python -B -m evaluation.reliability_eval` exited 1. The live proof check independently rejected the result. The full offline pytest suite passed 591 tests with zero failures and three expected opt-in skips in 37.65 seconds. Nine new runner tests passed. Tests used mocks and detached data. No production promotion is supported. S42 blocks MVP validation of the substitution rejection flow.

[Machine summary](4F-validation-assessment.json) · [Rehearsal records](4F-rehearsal.json) · [Sanitized journal](4F-rehearsal.jsonl)
