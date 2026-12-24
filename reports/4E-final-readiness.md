# Pantry Chef 4E | Final evaluation readiness

24 December 2026 · ac06ccd · Offline verification complete · Live approval pending

## Historical evidence

No additional C3 diagnostic evidence was found in project artifacts, relevant temporary logs, SDK diagnostics, replay locations, transport records or a surviving evaluator process. HTTP 200 and function-response correlation are recorded. The finish reason, candidate count, part types, prompt-block category, JSON and Pydantic error categories and evidence of discarded content remain unavailable. C3 stays unclassified. No historical provider request was replayed.

The [prefix seal](4E-prefix33-seal.json) covers 14 files. All original hashes, eight journal pairs, 33 unique execution identities, four failures, 99 requests, 293,036 tokens and USD 0.300177 of paired spending reconciled. The last execution was unclassified and its predecessor succeeded. The new recoverable streak starts at zero.

## Changes and controls

- `evaluation/reply_diagnostics.py` and `evaluation/agent_transport.py` observe the SDK envelope and decoded response. No raw content, signatures, profile data, credentials or validation inputs are written.
- `evaluation/agent_eval.py` links each turn to its requests, authorization, dispatch counts, verified host effects and state checks. A successful authorized edit may change state. A failed turn with changed state cannot recover.
- `evaluation/continuation_policy.py` permits only proved pre-dispatch denials, explicit token-limit termination, verified invalid JSON, invalid selection schemas and verified empty output. Ambiguous evidence, blocks, unresolved exchanges, unsafe effects, inconsistent accounting and other failures stop the run.
- `evaluation/agent_resume.py` adds policy 4E.2 beginning at execution 34. An execution failure stays failed. Three consecutive recoverable failures of any type stop the run. Only success resets the streak. Journal replay validates the saved streak. A partial or existing journal prevents automatic restart. Reconcile any uncertain request and obtain new approval before resumption.
- `tests/test_final_evaluation.py` adds 48 offline checks. SDK body bytes and scores matched on six two-request probes across three strategies and two registries. A mixed sequence of token limit, invalid JSON and invalid schema stopped at streak three. Reset, recovery gates, checkpoint carryover, duplicate prevention, interruption, budget and tampering checks passed.

**Regression:** 538 passed, zero failed, three expected skips in 40.59 seconds. No live requests, variability run, production changes or Git publication.

## Offline rehearsal

57/57 scripted executions completed across 114 turns, with 201 mock requests. The original schedule contains C4–C8, P1–P6 and S1–S8 across all three strategies, giving nine development and 48 held-out executions. The first 33 are excluded. Mock successes do not establish model accuracy.

Sanitized mock examples from one turn follow. HTTP 200, STOP and one candidate were recorded on both requests. The first had one complete function call, zero visible characters and no block. The second had 75 visible characters, valid JSON and a valid selection schema. Neither discarded relevant content. The [verification JSON](4E-final-offline-verification.json) includes examples, schedule, checks and source fingerprints.

## Approval requested for one final invocation

```powershell
.\.venv\Scripts\python.exe -B -m evaluation.agent_resume --stage final --live --experimental-six
```

Run from the project root only after approval. Separate files under reports will contain 4E-final.json, 4E-final.jsonl, 4E-final-diagnostics.jsonl and 4E-final-combined.json. The original reports remain intact.

The remaining limit is 231 requests and USD 5.022063 of estimated planning allowance. Rehearsal leaves 30 requests above the scripted path. At [Google standard Gemini 3.8 Flash rates](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash) through 31 December 2026, USD 0.75 per million input and USD 3.75 per million generated tokens including thinking, 624,224 estimated prompt and 51,456 assumed generated tokens cost USD 0.661128. The 231-request planning scenario at 16,384 estimated input and 1,024 generated tokens each costs USD 3.725568. Token estimates are not billing guarantees. Published prices double on 1 January 2027 and the transport expires then.

The synthetic retrieval setup, generation settings, prompts, tool declarations and scoring remain frozen. The new policy changes stopping and therefore observed coverage. Report policy epochs separately. The sidecar adds local measurement overhead. Extra model rounds may exhaust the cap before completion. Milestone 4E remains open.
