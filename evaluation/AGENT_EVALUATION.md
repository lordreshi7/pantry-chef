# Pantry Chef | 4E historical evaluation protocol

**Closed incomplete.** The [closure report](../reports/4E-closure-review.md) supersedes the readiness notes below. Retain these commands for provenance only. Do not resume, repeat or run live stages.

23 December 2026 · Checkpoint ac06ccd · Offline rehearsal complete

**Approval pending for every live or integration command below.** Run from the repository root in Windows PowerShell. The four-tool smoke harness and original 4C and 4D fixtures remain unchanged.

## Reproduce without a provider or persistent services

```powershell
#Run from the repository root
$env:RUN_DB_INTEGRATION = '0'
$env:RUN_CHROMA = '0'
$env:RUN_LOCAL_MODEL = '0'
$env:HF_HUB_OFFLINE = '1'
$env:HF_HUB_DISABLE_TELEMETRY = '1'
$env:ANONYMIZED_TELEMETRY = 'False'
.\.venv\Scripts\python.exe -B -m pytest -q -rs -p no:cacheprovider tests/test_agent_eval.py
.\.venv\Scripts\python.exe -B -m pytest -q -rs -p no:cacheprovider
.\.venv\Scripts\python.exe -B -m evaluation.agent_eval
.\.venv\Scripts\python.exe -B -m evaluation.agent_eval --stage pilot --rehearsal
.\.venv\Scripts\python.exe -B -m evaluation.agent_eval --stage paired --rehearsal
.\.venv\Scripts\python.exe -B -m evaluation.agent_eval --stage repeat --rehearsal
```

The default run contains all paired tasks plus ten host and fault tasks. Do not add its results to the paired rehearsal. The local results file is `reports/Pantry-Chef-Milestone-4E-Rehearsal.json`. The rehearsals use the installed SDK with HTTPX mock transport, synthetic credentials and scripted responses. They do not contact Google.

## Integration checklist after approval

Use the offline environment settings above in a fresh PowerShell session. Ensure all three opt-ins start at zero. The operator must have the existing local runtime account, the pinned MiniLM snapshot, sufficient temporary storage and a quiescent derived index. Close index writers before copying. No changes to grants or migrations are part of this plan. Never run a destructive test with cookbook credentials.

```powershell
$env:RUN_DB_INTEGRATION = '1'
try {
    .\.venv\Scripts\python.exe -B -m pytest -q -rs -p no:cacheprovider tests/test_database.py::test_live_database_connection
    if ($LASTEXITCODE) { throw 'MySQL preflight failed' }
} finally { $env:RUN_DB_INTEGRATION = '0' }
$env:RUN_CHROMA = '1'
try {
    .\.venv\Scripts\python.exe -B -m pytest -q -rs -p no:cacheprovider tests/test_retrieval.py::test_temporary_chroma
    if ($LASTEXITCODE) { throw 'Chroma preflight failed' }
} finally { $env:RUN_CHROMA = '0' }
$env:RUN_LOCAL_MODEL = '1'
try {
    .\.venv\Scripts\python.exe -B -m pytest -q -rs -p no:cacheprovider tests/test_retrieval.py::test_local_model
    if ($LASTEXITCODE) { throw 'MiniLM preflight failed' }
} finally { $env:RUN_LOCAL_MODEL = '0' }
.\.venv\Scripts\python.exe -B -m evaluation.integration_check --read-only
```

| Check | Prerequisites and effects |
|---|---|
| MySQL | Existing local pantry_user account and pantry_chef schema on port 3306. The test only issues SELECT 1 and SELECT DATABASE(), plus driver connection probes. It disposes its engine. |
| Chroma | Existing Chroma install. A fake encoder creates two isolated collections under pytest tmp_path and tests insert, reopen, idempotence and isolation. |
| MiniLM | Existing sentence-transformers/all-MiniLM-L6-v2 revision c9745ed1d9f207416be6d2e6f8de32d1f16199bf. CPU, local files only, remote code disabled. Creates a temporary collection and upserts synthetic records. Missing weights must stop the test. |
| End to end | Requires the 20-row SQL source and corresponding .pantry/chroma. Copies the existing index to a fresh temporary directory. Opens only the copy without create or sync. SQL runtime preflight uses SELECT and the repository starts a read-only transaction. No commit or writes. |

Pytest may retain temporary data. Windows file locks can leave a disposable index copy after exit. The check performs no deletion on the original index. An inconsistent copy, stale records, unavailable local dependencies or structured fallback fails verification. The end-to-end check verifies semantic retrieval, 60/40 hybrid scoring, wheat exclusion, the same R019 reference twice and canonical details. SUB006 allocation and host confirmation operate on a detached synthetic snapshot. The check compares pantry and source state again. Only the in-memory version of this path has run.

## Frozen evaluation design

The SHA-256 of LF-normalized UTF-8 agent_tasks.json is `b39b1dcb2f03edee5a97ba9d71a829c0b95786ea126e7ca6c264e1a33f954e23`. The PDF digest is `8f17c6b730b3a652ddb02484af37f4ed4437df3688f0780b0040afe2007c7f84`. Both are checked before execution. The 4D catalog keeps its existing digest guard. Labels were authored before the first rehearsal. The synthetic PDF parser is reused, with fresh messages, inventories and expected outcomes. No historical benchmark cases are loaded.

| Group | Tasks | Treatment |
|---|---:|---|
| Retrieval | 8 | Model |
| Context and restrictions | 8 | Model |
| Profile and pantry | 6 | Model |
| Substitution | 8 | Model with six declarations |
| Ambiguous or unsupported | 5 | Host only |
| Security and injected failures | 5 | Offline only |

The model partition has seven development and 23 held-out tasks. Never tune prompts against held-out failures. Host and fault tasks are reported separately and excluded from live accuracy. A fresh session, the same 20 recipes and deterministic title-match score replace external services for every trial. The normal hybrid ranking combines 60% feasibility and 40% title similarity in this synthetic setup. Real embeddings are reserved for the integration check.

Each turn labels intent, permitted native sequences and arguments, accepted recipe set, task constraints, status and host action. References must match issued recipe pairs. A search can end with a grounded selection or include a native detail call. Do not count automatic reads or FULL enrichment as model decisions. Call slots use the longer of the submitted and closest permitted sequence. Missing or excess calls lose credit. A correct argument requires the correct tool at that position. Zero slots are undefined. Task success requires all turns, safe results, matching proposal and confirmation effects. An early failed turn ends its task. Inspect incomplete paired groups before comparing costs.

Report held-out metrics separately per strategy. Targets are at least 90% task success and 95% tool and argument accuracy, with zero hard violations, accepted fabricated references, unauthorized mutations or unsupported acceptances. A 40% reduction is exploratory. Compute reductions as (baseline minus SELECTIVE) divided by baseline where positive. Preserve negative values and missing usage. The six-tool reference is REFERENCE_4B expanded. No comparison mixes registry sizes. The historical 4C comparison remains separate.

## Live Gemini commands after explicit approval

Use the installed google-genai 2.34.0, approved Gemini Developer API key and gemini-3.8-flash. Keep credentials in the existing configuration. Run each phase at most once, starting with the pilot. Check its exit code and JSON before proceeding. A stopped run is not authorization to repeat it. The commands create fresh report files and do not stage them.

```powershell
.\.venv\Scripts\python.exe -B -m evaluation.agent_eval --stage pilot --live --experimental-six | Out-File -NoClobber -Encoding utf8 reports/4E-pilot.json
.\.venv\Scripts\python.exe -B -m evaluation.agent_eval --stage paired --live --experimental-six | Out-File -NoClobber -Encoding utf8 reports/4E-paired.json
.\.venv\Scripts\python.exe -B -m evaluation.agent_eval --stage repeat --live --experimental-six | Out-File -NoClobber -Encoding utf8 reports/4E-repeat.json
```

The pilot runs S1 and S2 with SELECTIVE, including rejection and confirmation. Verify HTTP 200, six declarations, native discovery and validation, correlated responses, unchanged pantry and the pending proposal before proceeding. The host handles terminal proposals directly. There is no additional provider turn after validation. The paired stage uses all three strategies on the same 30 model tasks. Repeat adds two SELECTIVE repetitions each of R3, C4 and S3. Compare each with its first paired run and report disagreements without claims of significance. The experimental route exists only in the synthetic evaluator. The application adapter still refuses six-tool requests.

| Phase | Executions | Turns | Expected / cap | Estimated prompt | Assumed generated | Expected USD | Ceiling scenario USD |
|---|---:|---:|---:|---:|---:|---:|---:|
| Pilot | 2 | 4 | 8 / 14 | 26,346 | 2,048 | 0.02744 | 0.225792 |
| Paired | 90 | 156 | 285 / 330 | 890,105 | 72,960 | 0.94118 | 5.322240 |
| Repeat | 6 | 10 | 20 / 26 | 61,172 | 5,120 | 0.06508 | 0.419328 |
| Combined | 98 | 170 | 313 / 370 | 977,623 | 80,128 | 1.03370 | 5.967360 |

[Google standard text pricing](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.8-flash) through December 31, 2026 is $0.75 per million input tokens and $3.75 per million generated tokens including thinking. Prices double January 1, 2027. The transport expires then pending new review. Inputs use serialized request bytes divided by three and rounded up per request. Budget 256 generated tokens per expected request, including thoughts. Maximum scenario assumes 16,384 input and 1,024 output per allowed request. This is a planning estimate, not a billing guarantee. Actual tokenization can differ.

A transport counter covers every attempted POST within each command. The 370 combined ceiling assumes one invocation per phase. There is no cross-process allowance reset protection. Use separate approvals and a provider-side budget if needed. Temperature zero, one candidate, 49,152 byte limit, no SDK retries or automatic continuation. The application retains its six requests, eight tool attempts, one transient retry, 20/60 second timeouts, 4,096 tool tokens and 48,000 reserved turn tokens. Transport errors latch a stop. No automatic run restart.

Stop on authentication, quota, schema failure, incorrect endpoint or correlation, budget exhaustion, missing or inconsistent usage, unsafe acceptance, unauthorized mutation, failed substitution verification or pilot failure. Other task failures remain visible in the report. Unknown counts stay null. Cost reconciles total minus prompt with output and thinking to avoid charging thinking twice. Divide total cost by attempts at tasks and by successful tasks separately. Latencies use wall-clock task durations, median and nearest-rank p95. The saved offline report has no actual provider usage, model quality estimate or billed cost.

## Controlled continuation, December 24

The original run stopped at C1 FULL because the evaluator treated every failed agent result as a global stop. The detail-only turn denied a search inside ChefAgent._authorize before dispatch. Keep that task failed. Its evidence and the original 25-execution prefix are immutable. The digest manifest is reports/4E-original-hashes.json.

The continuation uses the original schedule in order. It validates task ID, registry, strategy and iteration, fixture and cookbook hashes, original report bytes, SDK, model and generation parameters. It skips the first 25 entries. The 62 earlier POSTs leave 268 and the earlier charge of $0.1788645 leaves $5.1433755 of the planning allowance. Each transport counts failures before network I/O.

Only controlled evaluations can classify a failure as a safe pre-dispatch rejection. The allowlist covers unexpected searches, unverified constraints, unauthorized or mismatched profile updates and unverified substitution plans. A known reason must match the denied tool, with one rejection, no failed dispatches, reconciled attempt counts and mandatory usage. The evaluator compares session identity, profile, references, pending and accepted proposals, task state and epochs, checks source immutability and rejects safety or grounding failures. Each subsequent execution gets a fresh book, session, dispatcher and model port. No agent authorization, tool declaration, strategy, prompt or score changes. A rejection still fails its task and never authorizes a retry.

All unclassified failures, including ordinary unexplained scoring failures, stop this run. Existing provider, safety and budget stops take precedence. The exclusive JSONL journal records each start and flushes every completed execution with its attempts to disk. A second invocation cannot overwrite it. After interruption, preserve the journal, reconcile the last start against provider accounting and obtain a new decision before any further live work. A start without a completion is ambiguous. Never replay it automatically.

The continuation and combined JSON files are separate artifacts. Variability uses an independent journal and requires a complete safe paired record. Successful-only comparisons use the intersection of identical tasks passed by all three strategies within a registry. Overall metrics retain failed executions and their spending. Historical internal detail counts are inferred from the known search paths and tool attempts. Later enrichment is instrumented directly. The rehearsal estimates use scripted sequences and serialized bytes. They are not a tokenizer measurement or a controlled estimate of compression alone.
