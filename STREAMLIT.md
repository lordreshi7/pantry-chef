# Pantry Chef local application

## Start in PowerShell

From the repository root, use the existing virtual environment. The base packages in `requirements.txt` include Streamlit 1.67.0, PyMySQL and google-genai. Semantic and hybrid ranking also use `requirements-retrieval.txt`, the existing Chroma index and cached MiniLM. Startup and pantry editing work without a service connection.

```powershell
$env:HF_HUB_OFFLINE = '1'
$env:HF_HUB_DISABLE_TELEMETRY = '1'
$env:ANONYMIZED_TELEMETRY = 'False'
.\.venv\Scripts\python.exe -B -m streamlit run streamlit_app.py --server.address 127.0.0.1
```

Open [the local app](http://127.0.0.1:8501). Stop with Ctrl+C. Keep this single-machine application on loopback. It has no user authentication.

Use the existing private environment or project `.env` for `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER` and `DB_PASSWORD`. Use the local runtime account with read access to the imported sample cookbook. Keep secrets out of chat, logs and screenshots. The app neither imports recipes nor builds indexes.

## Use your kitchen

1. Add ingredients in **My kitchen**. Leave an unknown amount blank. Review and confirm each change. Set dietary preferences, allergies, equipment, servings, skill and time in the profile. Unspecified equipment leaves that filter open. Explicitly empty equipment permits no required equipment.
2. Use **Discover** for Gemini-free searches. Hybrid uses 60% feasibility and 40% semantic relevance. Structured ranks by pantry fit. Semantic uses text relevance within eligible recipes. Scores indicate ranking, never probability. Enter hard requirements in the profile. **Cook now** requires verified quantities.
3. Check the effective mode above the cards. Open **View recipe** to revalidate the reference and inspect preparation, equipment, serving-adjusted requirements and shortfalls. Recipe selection never deducts stock. The sample cookbook lacks confirmed allergen-absence evidence. Declaring an allergy excludes every sample recipe.
4. **Assistant** starts with local fallback and deterministic selections. Try “Show the first recipe” and “What am I missing?” after searching. Full natural-language requests require the optional Gemini toggle, a private `GEMINI_API_KEY` and `GEMINI_MODEL=gemini-3.8-flash`. Enabling it and sending a message may transmit relevant conversation, profile, pantry and recipe data to Google and incur charges. No paid requests run at startup or during direct search.
5. Review any proposed profile change before continuing. Confirmation checks proposal identity and revision and clears old results. Rejection preserves the current profile. **Reset session** discards the kitchen, messages, proposals and analytics. A new browser session or server restart can also lose in-memory state.

## Application boundaries

- `streamlit_app.py` configures the page. `.streamlit/config.toml` sets the theme and local server defaults. `app/ui.py` renders forms, cards, chat and analytics. Only static artwork uses HTML.
- `app/kitchen.py` holds a Kitchen and ChefSession in Streamlit session state. Submitted actions consume a single-use ticket before service calls. ToolDispatcher validates searches, canonical details and updates. ChefAgent uses provisional SELECTIVE context, existing intent-specific tools, limits and generation settings. No automatic paid retry is added.
- `app/ui_services.py` binds the lazy Gemini client and serialized per-session search. MySQL is authoritative. Each session needing vectors uses a disposable snapshot of the existing index. Allow temporary space for a copy per active session. Restart after index changes. Avoid concurrent index maintenance.
- For an isolated example only, set `$env:PANTRY_CHEF_DEMO = '1'` before launch. Prepare the fixed synthetic avocado toast example and confirm or reject the exact proposal. The demo checks the sample cookbook hash, uses detached records and a separate session, and has no access to personal stock. The normal assistant retains the four-tool registry. Culinary and allergen safety of substitutions remain unverified. Remove the variable and restart to hide the demo.

## Read session analytics

`app/ui_metrics.py` separates native model calls from deterministic tool work. Provider attempts count adapter submissions, including failures, without proving billing. Latency sums backend action times and excludes browser rendering. The panel shows the latest mode and ten recent actions. The synthetic demo is excluded.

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
.\.venv\Scripts\python.exe -B -m pytest -q -rs -p no:cacheprovider tests/test_kitchen.py tests/test_ui_search.py
.\.venv\Scripts\python.exe -B -m pytest -q -rs -p no:cacheprovider
```

## Local verification

The [5A checkpoint](reports/5A-checkpoint.md) covers desktop testing with a synthetic pantry, the local MySQL cookbook and cached embeddings. Reset the session before stopping the server to release the disposable index. A disconnected tab may retain its resources until the session expires. Abrupt termination or open Windows file handles can leave temporary files. Mobile layouts and the live Gemini application workflow remain unverified.
