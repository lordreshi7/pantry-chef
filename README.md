# Pantry Chef

Pantry Chef ranks cookbook recipes against pantry quantities and explicit dietary, allergy, time and equipment constraints. It reports missing ingredients and uncertain quantities. The current MVP supports structured, semantic and hybrid search. The bounded Gemini agent supports session-scoped tasks and application-confirmed profile updates.

MySQL holds the recipes. Semantic search uses cached MiniLM embeddings and a derived local Chroma index. Hybrid ranking weights feasibility at 60% and semantic relevance at 40%. See the [retrieval runbook](evaluation/RETRIEVAL.md) for offline tests, search options and evaluation.

Use the confirmed profile for persistent restrictions within a session. The agent can apply supported temporary filters to narrow a search. The sample cookbook lacks confirmed allergen absence, so declared allergies exclude all its recipes. Unsupported requests can still return unrelated dishes.

## Local Streamlit application

**Milestone 5A remains open.** The Streamlit implementation is complete. Local verification passed for structured, semantic and hybrid retrieval. The offline suite passed 645 tests with zero failures and three expected skips. See the [verification summary](reports/5A-checkpoint.md).

Consolidated frontend refinement, static recipe assets and a live Gemini application smoke test are pending. Milestone 5B has not started.

Run `.\.venv\Scripts\python.exe -B -m streamlit run streamlit_app.py --server.address 127.0.0.1` from the repository root. Open **Discover** to search without Gemini. The **Assistant** starts in local mode. See the [5A application guide](STREAMLIT.md) for configuration, telemetry and troubleshooting.

## Milestone 4 closed for development

The agent limits requests, prevents repeated searches, resolves authorized recipe selections locally, and exposes tools by intent. Experimental substitutions remain confined to synthetic evaluation and an optional isolated demo and require host confirmation.

- **4E** closed incomplete. Of 90 planned executions, 39 were recorded, 32 passed and seven failed. Success was 82.05%. Tool selection and argument accuracy were each 86.59%. The token reduction objective was unproven.
- **4F** passed 612 offline tests with zero failures and three expected integration skips. The corrected mock rehearsal passed 12/12 tasks and scored 16/16 for both tool metrics. S42 is an exposed development regression.
- **Live validation** recorded two passes, one interruption and nine unstarted tasks. The guard stopped on missing thinking-token metadata before dispatch. Seven requests, zero retries and an estimated $0.01136625 inclusive cost. No safety violations were observed in this limited sample.

Live acceptance remains incomplete. Production-wide accuracy and token savings are unproven. See the [roadmap](ROADMAP.md), [handover](HANDOVER.md) and [evaluation evidence](EVALUATION.md).
