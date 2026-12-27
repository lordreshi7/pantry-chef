# Pantry Chef local application

## Start in PowerShell

From the repository root, use the existing virtual environment. The base packages in `requirements-local.txt` include Streamlit 1.67.0, PyMySQL and google-genai. Semantic and hybrid ranking also use `requirements-retrieval.txt`, the existing Chroma index and cached MiniLM. Startup and pantry editing work without a service connection.

```powershell
$env:HF_HUB_OFFLINE = '1'
$env:HF_HUB_DISABLE_TELEMETRY = '1'
$env:ANONYMIZED_TELEMETRY = 'False'
.\.venv\Scripts\python.exe -B -m streamlit run streamlit_app.py --server.address 127.0.0.1
```

Open [the local app](http://127.0.0.1:8501). Stop with Ctrl+C. Keep this single-machine application on loopback. It has no user authentication.

Use the existing private environment or project `.env` for `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER` and `DB_PASSWORD`. Use the local runtime account with read access to the imported sample cookbook. Keep secrets out of chat, logs and screenshots. The app neither imports recipes nor builds indexes.

## Use your kitchen

1. Add ingredients in **My Pantry**. Leave an unknown amount blank. Review and confirm each change. Set dietary preferences, allergies, equipment, servings, skill and time in **My Profile**. Unspecified equipment leaves that filter open. Explicitly empty equipment permits no required equipment.
2. Use **Discover** for Gemini-free searches. Hybrid uses 60% feasibility and 40% semantic relevance. Structured ranks by pantry fit. Semantic uses text relevance within eligible recipes. Scores indicate ranking, never probability. Enter hard requirements in the profile. **Cook now** requires verified quantities.
3. Check the effective mode above the cards. Open **View recipe** to revalidate the reference and inspect preparation, equipment, serving-adjusted requirements and shortfalls. Hide recipe closes the panel and retains the selection for follow-ups. Previous chat groups reopen as read-only snapshots. Recipe selection never deducts stock. The sample cookbook lacks confirmed allergen-absence evidence. Declaring an allergy excludes every sample recipe.
4. **AI Chef** starts with local fallback and deterministic selections. Try “Show the first recipe” and “What am I missing?” after searching. Full natural-language requests require the optional Gemini toggle, a private `GEMINI_API_KEY` and `GEMINI_MODEL=gemini-3.8-flash`. Enabling it and sending a message may transmit relevant conversation, profile, pantry and recipe data to Google and incur charges. No paid requests run at startup or during direct search.
5. Review any proposed profile change before continuing. Confirmation checks proposal identity and revision and clears old results. Rejection preserves the current profile. Navigation preserves the current kitchen, chat, and pending review. Query text, ranking mode and Cook now survive navigation and profile confirmation. Run a new search for updated results. **Reset session** discards the kitchen, messages, proposals and analytics. A new browser session or server restart can also lose in-memory state.

## Application boundaries

- `streamlit_app.py` configures the page. `.streamlit/config.toml` sets the theme. Use the explicit loopback flag for local access. `app/ui.py` renders forms, cards, chat and analytics. `app/ui_recipes.py` presents validated recipes and escaped comparison tables. `app/ui_format.py` formats display values.
- `app/kitchen.py` holds a Kitchen and ChefSession in Streamlit session state. Submitted actions consume a single-use ticket before service calls. ToolDispatcher validates searches, canonical details and updates. ChefAgent uses provisional SELECTIVE context, existing intent-specific tools, limits and generation settings. No automatic paid retry is added.
- `app/ui_services.py` binds the lazy Gemini client and serialized per-session search. MySQL is authoritative. Each session needing vectors uses a disposable snapshot of the existing index. Allow temporary space for a copy per active session. Restart after index changes. Avoid concurrent index maintenance.
- For an isolated example only, set `$env:PANTRY_CHEF_DEMO = '1'` before launch. Prepare the fixed synthetic avocado toast example and confirm or reject the exact proposal. The demo checks the sample cookbook hash, uses detached records and a separate session, and has no access to personal stock. The normal assistant retains the four-tool registry. Culinary and allergen safety of substitutions remain unverified. Remove the variable and restart to hide the demo.

## Recipe illustrations

`app/recipe_images.py` reads the approved `assets/recipes/manifest.json` by source SHA-256 and external recipe ID. Internal IDs serve as verification hints. Seventeen dishes use individual AI-generated WebP illustrations. R005, R017 and R018 intentionally use the neutral image. Never infer allergens, ingredients, diet, equipment or quantities from photographs. Images stay local and are excluded from model and retrieval inputs.

Unknown identities and invalid files use the separately pinned placeholder. A missing or damaged placeholder leaves a text-only card. For a future replacement, review the illustration against the canonical record and verify provenance, source identity, filename, dimensions, byte count and hash. Update the manifest and its reviewed SHA-256 in the resolver together. Update the neutral hash only if the approved fallback changes. Run the bundle tests before release. Keep review candidates outside the runtime directory.

## Read session analytics

Open **Analytics** for session totals. Native calls count model-emitted tool requests, including rejected calls. Dispatches include agent tool outcomes and direct UI tool calls. Internal counts cover deterministic operations and can be unknown when attribution is ambiguous. Model time sums recorded provider attempts. Tool time includes direct dispatch and agent tool latency. Total backend time includes other processing and excludes browser painting.

`app/ui_metrics.py` separates native model calls from deterministic tool work. Provider attempts count adapter submissions, including failures, without proving billing. Latency sums backend action times and excludes browser rendering. Expand diagnostics for the last ten actions. Video usage is shown separately and included once in combined totals. The synthetic demo is excluded.

A missing provider field stays missing in the request and its session total. Residual tokens equal total minus prompt minus output when consistent. A zero residual can include thinking already counted in output. A positive residual with missing thinking metadata remains unattributed. Neither value fills a missing thinking count. Inconsistent usage is flagged. This handles the C41 display gap without changing historical evaluation guards.

Cost is unavailable by default. For an optional estimate, supply a verified effective date in `PANTRY_RATE_DATE` (YYYY-MM-DD) and nonnegative USD rates in `PANTRY_INPUT_PER_MILLION` and `PANTRY_GENERATED_PER_MILLION` as process environment variables before launch. The calculation uses prompt and total minus prompt, counting generated tokens once. It requires consistent usable totals for every attempt. Rates are operator-supplied. Actual billing, discounts and tier adjustments are unavailable.

## Troubleshooting and offline checks

- If startup fails, check the working directory, existing virtual environment and port. Append `--server.port 8502` if needed.
- If the cookbook is unavailable, check the local MySQL service, runtime credentials and sample source. A search returning no matches can instead reflect restrictions or unknown quantities.
- For structured fallback, check for a nonempty query, readable `.pantry/chroma`, cached model and temporary disk space. Use Structured while investigating. Keep downloads disabled.
- If chat falls back, check the toggle and local model configuration. Use Discover for direct lookup. If a selection expires, search again. Resolve pending proposals before searching.
- For offline regression, keep the offline variables above and run the following in PowerShell.

```powershell
$env:RUN_DB_INTEGRATION = '0'
$env:RUN_CHROMA = '0'
$env:RUN_LOCAL_MODEL = '0'
.\.venv\Scripts\python.exe -B -m pytest -q -rs -p no:cacheprovider tests/test_kitchen.py tests/test_ui_search.py tests/test_frontend.py
.\.venv\Scripts\python.exe -B -m pytest -q -rs -p no:cacheprovider
```

## Local verification

The [5A checkpoint](reports/5A-checkpoint.md) covers desktop testing with a synthetic pantry, the local MySQL cookbook and cached embeddings. Reset the session before stopping the server to release the disposable index. A disconnected tab may retain its resources until the session expires. Abrupt termination or open Windows file handles can leave temporary files. Local Chrome checks covered the six-workspace portfolio demo with synthetic inputs. Live 5A application acceptance remains inconclusive and the repeat test was deferred.

## Recommendation completion

For a single authorized native search, AI Chef ranks the returned page and resolves its canonical details inside the remaining tool budget. It checks the requested dish and restrictions before rendering. A successful search needs no additional model request for formatting. Current-result follow-ups use authorized references locally. Temporary ingredient names supply no quantities and never change the confirmed pantry.

You can list ingredients before or after a meal request. The app extracts explicit stock and limits, then sends the original message to Gemini when enabled. Gemini can ask for clarification or supply literal ingredient mentions and meal preferences through the same search call. For read-only recommendations, the host checks each mention against the message and existing task. It can use verified items while flagging unsupported suggestions. Conversational amounts such as “a couple of tomatoes” establish presence only. Entirely unverified lists need clarification. Contradictions, unsafe qualifiers and unverified restrictions still block dispatch. The host removes interpretation fields before calling the search tool. Free-text search queries cannot add stock. Broad groups such as “basic spices” supply no specific items. Examples after a group such as “spices like haldi and jeera” supply turmeric and cumin, with no quantities inferred.

Follow-ups retain the temporary list and filters. Asking what to make with specific foods prioritizes eligible recipes using those foods. For example, “What can I make with eggs and bread?” keeps previous stock in scope. “Replace my temporary ingredients with eggs and bread” replaces the list while retaining restrictions. Analytics shows the same temporary list used for matching. Say “start fresh” to clear them. Select a recipe before asking about a different serving count.

“Never mind” followed by a new request starts a fresh meal. “No restrictions” answers a preference question without removing confirmed restrictions. “Use only what I mentioned” excludes other stock, missing ingredients and known shortfalls. Unknown amounts still need checking.

AI Chef filters the returned page before requesting canonical details. It uses required ingredient overlap, cookbook frequency, title words and the first required ingredient as a proxy for the base. A speed preference favors shorter recipes within the surviving page. These heuristics can miss relevant dishes, especially outside the retrieved page. Discover and the 60/40 local hybrid score are unchanged.

Analytics distinguishes the native search from internal detail lookups.

## YouTube Recipes

Paste a single public HTTPS watch, Shorts or youtu.be URL and click **Extract recipe**. This submits one clipped Gemini request, even when the AI Chef toggle is off. Use only public material you are authorized to analyze. The first ten minutes can be incomplete. Verify uncertain steps and review the original extracted ingredients. Whole numbers without units count only for explicitly supported individual foods. Garlic needs an unambiguous unit. A validated draft remains in the current session and changes to the confirmed pantry or profile refresh its comparison. Check uncertain amounts and all dietary claims against the source. Clear the recipe to discard the draft. Analytics retains separate video counters until reset.

## Portfolio mode

See [DEPLOYMENT.md](DEPLOYMENT.md) for the structured-only snapshot, access code and spending limits. Use the root requirements only for this mode. The local retrieval stack remains separate.
