# Pantry Chef

**A pantry-aware recipe assistant with a bounded Gemini agent and deterministic tools.**

**[Try Pantry Chef live](https://pantry-chef-ai.streamlit.app/)** · [Setup](DEPLOYMENT.md) · [Evaluation](EVALUATION.md) · [Retrieval experiments](evaluation/RETRIEVAL.md)

Explore the cookbook with synthetic pantry data. Gemini chat and video extraction require private demo access.

A recipe can match “quick dinner” and still need twice as much rice as you have. Pantry Chef separates relevance from feasibility. It ranks dishes, checks quantities against a confirmed pantry, and explains missing, insufficient and uncertain ingredients. Try adding 200 g of paneer, then open Paneer Bhurji to see what else you need.

![Structured results in the portfolio demo with AI-generated recipe illustrations](docs/discover.png)

## What it does

- **Discover** ranks eligible dishes from 20 source-identified cookbook records. Seventeen have reviewed AI illustrations and three intentionally use a placeholder. Images never establish ingredients or safety.
- **My Pantry and My Profile** handle stock, equipment, serving targets and restrictions. The same matcher aggregates compatible quantities, scales known yields and leaves unsupported conversions unknown. Recipe selection never consumes stock.
- **AI Chef** uses one bounded agent. It can inspect a profile, propose an update, search and fetch canonical details. Users approve or reject changes in the app. Recipe toggles reuse validated results. Follow-ups can show just the method, shortfalls or scaled quantities.
- **YouTube Recipes** sends a public YouTube or Shorts URL as [native Gemini video input](https://ai.google.dev/gemini-api/docs/video-understanding#youtube). One explicit request analyzes up to the first ten minutes. Pydantic validates a single unverified draft. Pantry comparisons refresh with confirmed profile changes. Drafts stay in the session.
- **Analytics** distinguishes model-emitted calls, actual dispatches, internal actions, latency and available token counts. Video usage appears separately. Combined cost estimates use total minus input for generated tokens, counting thinking once. Missing thinking counts remain unknown.

<details>
<summary>Explore the interface · recipe details, AI Chef, YouTube and Analytics</summary>

These local Chrome screenshots use the hosted configuration, sample pantry data and mocked Gemini transport. Video content, timings and estimates illustrate the interface.

![Paneer Bhurji ingredients, instructions and pantry comparison](docs/detail.png)
![Compact AI Chef recommendations with temporary ingredients](docs/chef.png)
![Mock video draft with missing and insufficient ingredients](docs/youtube.png)
![Session analytics with simulated chat and video usage](docs/analytics.png)

</details>

## Architecture

```mermaid
flowchart TD
    UI[Streamlit session] --> S[Kitchen and ChefSession]
    S --> A[ChefAgent with selective context]
    A <--> G[Gemini via google-genai]
    A --> T[ToolDispatcher]
    S --> T
    T --> P[Proposed profile change]
    P --> H{User confirms?}
    H -->|Yes| S
    T --> R[Source-scoped repository]
    R --> L[Local MySQL]
    R --> C[Hosted read-only snapshot]
    L --> V[Derived Chroma and MiniLM]
    L --> M[Constraints and quantity matching]
    C --> M
    V --> K[Local hybrid ranking]
    M --> K
    UI --> Y[Separate YouTube extraction]
    Y --> G
    Y --> D[Validated session draft]
    D --> M
```

**Retrieval.** Structured search ranks pantry fit. Local semantic search uses cached MiniLM embeddings in Chroma. Local hybrid ranking combines 60% feasibility and 40% semantic relevance. Hard restrictions apply independently. The portfolio demo uses only structured ranking from a hash-checked snapshot exported through read-only MySQL. It requires no database credentials, model cache or index.

**Context and authority.** Intent narrows the four-tool registry. SELECTIVE context sends relevant state and bounded candidate summaries. The host resolves authorized selections, rechecks references against source and profile revision, and invalidates stale results after confirmation. Repeated-search guards, request budgets and timeouts limit loops. The application owns mutations.

**Safety limits.** Empty allergen evidence never confirms absence. A declared allergy excludes every sample recipe. Video drafts can omit critical information. Verify all claims and instructions independently. Experimental substitutions use reviewed directional rules and deterministic revalidation in a separate synthetic demonstration only. They lack independent culinary and allergen verification.

## Evidence

| Check | Result | Scope |
|---|---|---|
| Offline regression | 750 passed, 0 failed, 3 expected opt-in skips | Includes mocked SDK requests and Streamlit workflows |
| Local integration | All three retrieval modes verified | Read-only MySQL, disposable Chroma and cached MiniLM |
| 4E live paired evaluation | 32/39 passed, 7 failures, 51 unstarted. Tool selection and argument accuracy each 86.59% | Synthetic retrieval, incomplete evaluation |
| 4F corrected mock evaluation | 12/12 passed, both tool metrics 16/16 | Includes an exposed development regression |
| 4F live validation | Two passes, one interruption, nine unstarted | Stopped on missing thinking metadata |
| 5A application recovery | Two mocked rehearsals passed 4/4 each | Original live invocation inconclusive after an export defect. Usage unknown. Repeat deferred |
| Portfolio demo and YouTube | Local Chrome startup and six workspaces verified. Native video payload and error handling tested with mocked transport | Earlier five-minute trials returned partial drafts for a Short and a regular video. A user-observed [7 min 31 s hosted trial](EVALUATION.md#hosted-video-smoke-test) under the ten-minute limit also returned a partial draft |

**One hosted observation.** For the same ingredient-based recommendation prompt, an earlier run returned invalid JSON after 3 requests, 6,621 tokens and 14.413 seconds. After the routing correction, a run returned a recommendation in 1 request, 821 tokens and 2.154 seconds. These individual observations are not a controlled benchmark. The final local UI checks used mocked transport.

The incomplete reliability evaluation and synthetic tests do not establish production accuracy or token savings. Read the [4E review](reports/4E-closure-review.md) and [4F review](reports/4F-final-review.md).

## Run locally

For a credential-free preview, use Python 3.13 in PowerShell from the repository root.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:PANTRY_CHEF_CLOUD_DEMO = "1"
python -m streamlit run streamlit_app.py --server.address 127.0.0.1
```

For the full Windows installation, unset the cloud flag and install the retrieval pins, which include [local dependencies](requirements-local.txt). Use an existing MySQL sample cookbook at migration `0001_recipes`, a read-only runtime connection and the local index. See the [setup and application guide](STREAMLIT.md), [engineering handover](docs/engineering/HANDOVER.md), [project history](docs/engineering/ROADMAP.md) and [retrieval runbook](evaluation/RETRIEVAL.md). Gemini is optional.

```powershell
Remove-Item Env:PANTRY_CHEF_CLOUD_DEMO -ErrorAction SilentlyContinue
python -m pip install -r requirements-retrieval.txt
python -B -m pytest -q -rs -p no:cacheprovider
python -m streamlit run streamlit_app.py --server.address 127.0.0.1
```

## Deployment

On [Streamlit Community Cloud](https://share.streamlit.io), select `lordreshi7/pantry-chef`, branch `main`, entry point `streamlit_app.py`, Python 3.13. Set the cloud flag in [Secrets](DEPLOYMENT.md). Public pantry features work without a key. Hosted Gemini requires an access code and uses session and process limits.

Session data is temporary. Process limits can reset and cannot guarantee a spending cap. This small cookbook demonstration has no production reliability or allergen-safety guarantee.
