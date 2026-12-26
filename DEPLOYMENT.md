# Deploy Pantry Chef

[Open the hosted demo](https://pantry-chef-ai.streamlit.app/) · Public cookbook access is available without Gemini. Protected requests require private demo access.

## Community Cloud

1. Sign in at [share.streamlit.io](https://share.streamlit.io) using GitHub. Connect the GitHub account with access to `lordreshi7/pantry-chef` and authorize the repository when prompted.
2. Choose **Create app**, then **Deploy a public app from GitHub**. Select repository `lordreshi7/pantry-chef`, branch `main`, main file `streamlit_app.py`. Choose an available subdomain.
3. Open **Advanced settings**. Select Python **3.13**, matching local verification. The six direct dependencies also declare Python 3.12 compatibility. Community Cloud discovers [requirements.txt](requirements.txt) at the repository root. Leave the server address under Cloud control.
4. Paste these root-level TOML settings in **Secrets**. Blank values leave provider features disabled. To enable them, privately replace both blanks with a restricted Gemini API key and a long, unique random access code. Never put real secrets in Git.

```toml
PANTRY_CHEF_CLOUD_DEMO = "1"
GEMINI_MODEL = "gemini-3.8-flash"
GEMINI_API_KEY = ""
DEMO_ACCESS_CODE = ""
PANTRY_RATE_DATE = "2026-12-26"
PANTRY_INPUT_PER_MILLION = "0.75"
PANTRY_GENERATED_PER_MILLION = "3.75"
```

5. Save and select **Deploy**. Check the build log privately. Verify the app in a fresh browser session before sharing its URL. After changing secrets, reboot the app.

See the official [deployment guide](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy) and [dependency discovery rules](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/app-dependencies).

### Optional Analytics pricing

These three PANTRY rate settings enable estimates for standard Gemini 3.8 Flash requests. [Google pricing](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.8-flash) lists $0.75 per million input and $3.75 per million generated tokens through December 31, 2026. From January 1, 2027, verify the published $1.50 and $7.50 rates and update both values and the date together. Changes require a restart. The application does not refresh prices automatically. Omit all three settings to leave estimates unavailable.

Analytics prices total minus input once, including thinking. Missing usage stays unknown. The estimate assumes standard uncached token prices and may differ from billed usage, including preview and free-tier video treatment. Analytics separates video and AI Chef usage and shows a combined estimate only when both can be priced. Expand the accounting sections for request details and rates.

## Verify without spending

- Confirm **Portfolio demo**, six workspaces and structured-only ranking. No database or vector setup is required.
- In **My Pantry**, add one avocado in `count` units. Review and confirm. In **Discover**, find recipes and open Avocado Toast. Check missing ingredients and illustration.
- Reject a profile change, then confirm a new one. Old matches should clear. A second browser session should have an empty pantry.
- Verify Gemini stays locked or disabled in **AI Chef** and **YouTube Recipes**. Check zero provider attempts in **Analytics**. Reset the session.

## Spending and privacy

The code unlocks Gemini only. Public cookbook functions need no password. Use synthetic inputs. AI Chef sends relevant session context to Google when enabled. Video extraction sends the normalized public URL for native video processing. Only submit videos you have permission to use. No ingestion into the cookbook occurs.

Each session allows three video submissions and ten provider-backed chat submissions. Each agent turn can use multiple attempts. Both paths share a process-local, locked rolling limit of 50 attempts per 24 hours, including failures. Video requests have a 60-second SDK timeout and a 4,096-token generation limit. The app requests at most the first 600 seconds (ten minutes). Longer clips can increase input tokens and cost per request. No automatic provider retries. Reset clears the kitchen and unlock state but preserves session spending counters. New sessions and process restarts can reset limits. Multiple instances have separate counters. These controls cannot guarantee a billing ceiling. Set provider-side quotas and monitor usage. Leave both secrets blank for a zero-inference demo.

## Troubleshooting

- **Local mode warning** — Verify the cloud flag is a quoted top-level string. Never publish the local MySQL configuration.
- **Build failure** — Check branch, entry point, Python version and root requirements. Local retrieval pins target Windows and are separate.
- **No results** — Add a matching ingredient, check restrictions and turn off Cook now. The sample cannot verify allergen absence. Check that `data/demo.json` and the pinned illustrations are present and unchanged.
- **AI unavailable** — Check both private values, the configured model, limits and provider availability. Use a public single-recipe clip. Private videos, quota errors and incomplete output can prevent extraction. No fallback downloads are attempted.
