"""Streamlit workspaces for one session."""
from base64 import b64encode
import os
import re

import streamlit as st

from app.kitchen import Kitchen
from app.demo import cloud, configured
from app.ui_metrics import summarize
from app.ui_format import amount, count, human, join, label, preference, response_kind, title
from app.ui_recipes import cards, compact_row, comparison, details, focused, method


ART = b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 210 130" aria-hidden="true">
<g transform="rotate(-16 103 66)">
<path fill="#cedb94" d="M66 102Q12 92 15 34Q66 33 66 102M70 89Q43 8 94 6Q118 51 70 89"/>
<path d="M27 47L69 106L85 22" fill="none" stroke="#476b43" stroke-width="3"/>
<circle cx="144" cy="78" r="43" fill="#f6c667"/><circle cx="144" cy="78" r="34" fill="none" stroke="#fff4c4" stroke-width="4"/>
<path d="M144 45V110M112 78H177M121 55L167 101M121 101L167 55" stroke="#fff4c4" stroke-width="3"/>
<circle cx="91" cy="82" r="41" fill="#e87852"/><path fill="#284c36" d="M91 65L63 51L84 54L93 35L99 53L120 49L101 64L106 81Z"/>
<path d="M64 80Q60 88 69 96" stroke="#ffb690" stroke-width="5" stroke-linecap="round" fill="none"/>
</g></svg>"""

BANNER = """
<style>
.stMainBlockContainer{max-width:1400px;padding:3.9rem clamp(1rem,4.8vw,5rem) 2rem}
.pc-cover{background:#174832;color:#fff9e6;padding:12px 24px;border-radius:16px;
display:flex;align-items:center;justify-content:space-between;gap:10px}
.pc-cover strong{font:normal clamp(28px,3vw,40px)/1.15 Georgia,serif;letter-spacing:-1px}
.pc-cover small{color:#deefba;letter-spacing:1.6px;font-weight:650;margin-left:18px}
.pc-cover img{width:20%;max-width:106px}
h2,h3,.pc-row strong{font-family:Georgia,serif!important;letter-spacing:-.35px}
.st-key-workspace [role="radiogroup"]{gap:4px;background:#e9efe3;padding:5px;border-radius:14px}
.st-key-workspace button[role=radio]{border:none!important;border-radius:10px!important;min-height:38px}
.st-key-workspace button[aria-checked=true]{background:#22513b!important;color:#fffdf3!important}
.st-key-workspace button[aria-checked=true] p{color:#fffdf3!important;font-weight:600}
.st-key-recipes img,[class*="st-key-detail-"] img{border-radius:11px}
.st-key-recipes h3{font-size:1.4rem;line-height:1.22;padding:0}
.st-key-recipes [class*="st-key-selected"]{outline:2px solid #327351;border-radius:16px}
.pc-counts{display:flex;gap:8px;flex-wrap:wrap}
.pc-counts div{flex:1 1 125px;background:#eef1e6;color:#234b35;padding:8px 14px;border-radius:10px}
.pc-counts b{font:600 22px Georgia,serif;margin-right:10px}
.pc-row{display:flex;align-items:center;gap:16px;padding:7px 10px;background:#f1f3e9;border-radius:12px;
font-size:14px;line-height:1.4;color:#415b4b;overflow-wrap:anywhere}
.pc-row img{width:96px;aspect-ratio:4/3;border-radius:8px;object-fit:cover}
.pc-row strong{font-size:20px;color:#173e2b}
.pc-row b{font-weight:600;color:#315338}
.pc-selected{background:#e3efd9;box-shadow:inset 3px 0 #286444}
.pc-table table{border-collapse:collapse;width:100%;table-layout:fixed;text-align:left;font-size:15px}
.pc-table th,.pc-table td{padding:8px 10px;border:none;border-bottom:1px solid #dce2d6;overflow-wrap:anywhere}
.pc-table th{font-weight:600}
.pc-table thead{background:#e7eee2;color:#214931;position:sticky;top:0}
.pc-table th:first-child{width:32%}
.pc-table span{font-weight:600}
.pc-missing{color:#9f3824}.pc-available{color:#19613a}.pc-insufficient{color:#895113}.pc-unknown{color:#485984}
.pc-scroll{max-height:390px;overflow-y:auto}
@media(max-width:540px){
[class*="st-key-option-"]{display:grid!important;grid-template-columns:100%;gap:5px!important;margin-bottom:8px}
.pc-row{overflow-wrap:break-word}}
@media(max-width:800px){
.st-key-workspace button[role=radio]{flex:1 1 29%!important;padding:0 4px}
.pc-cover{padding:10px 14px}.pc-cover small{display:block;margin:4px 0 0;font-size:10px}
.pc-counts div{padding:7px 10px;font-size:13px}.pc-counts b{font-size:18px}
.pc-table th,.pc-table td{padding:7px 3px;font-size:13px}
.pc-table th:first-child{width:27%}.pc-table th:last-child{width:26%}
.pc-row{gap:10px;font-size:13px}.pc-row img{width:66px}.pc-row strong{font-size:18px}}
</style>
<div class="pc-cover"><div><strong>Pantry Chef</strong><small>EDITION</small></div>
<img alt="" src="data:image/svg+xml;base64,ARTWORK"></div>
"""


def reset():
    kitchen = st.session_state.get("kitchen")
    if kitchen is not None:
        kitchen.search_service.close()
    counts = kitchen.access.counts if kitchen and cloud() else None
    st.session_state.clear()
    if counts:
        st.session_state.kitchen = Kitchen()
        st.session_state.kitchen.access.counts = counts
    #Synchronize the browser's retained controls with the new empty kitchen.
    st.session_state.update(workspace="Discover", query="", ranking="Structured" if cloud() else "Hybrid", cook_now=False)


def act(k, action, *args):
    loading = (action == k.discover and args[0].strip() and args[1] != "structured"
               and k.search_service.index is None)
    with st.spinner("Loading local semantic search for the first time…" if loading else "Checking your kitchen…"):
        k.submit(k.ticket, action, *args)
    st.rerun()


def markdown_escape(value):
    return re.sub(r"([^\w\s])", r"\\\1", value)


def names(value):
    return [x.strip() for x in value.split(",") if x.strip()]


def pantry(k, snapshot):
    profile = snapshot.profile
    items = profile.pantry or []
    if items:
        with st.grid(3, min_column_width=186, gap="xsmall"):
            for item in items:
                st.text(join(title(item.name), amount(item.quantity, item.unit)))
    options = ["Add ingredient"] + [f"Edit {i+1} · {title(item.name)}" for i,item in enumerate(items)]
    choice = st.selectbox("Pantry action", options, key=f"stock-{snapshot.revision}") if items else options[0]
    index = options.index(choice)-1
    old = items[index] if index >= 0 else None
    with st.form(f"stock-entry-{snapshot.revision}-{index}"):
        name = st.text_input("Ingredient", value=old.name if old else "", placeholder="e.g. avocado", max_chars=255)
        a, b = st.columns(2)
        qty = a.number_input("Quantity", value=old.quantity if old else None, min_value=0.0,
                             placeholder="Unknown", format="%0.3f")
        unit = b.text_input("Unit", value=(old.unit or "") if old else "", placeholder="g, ml, count")
        if st.form_submit_button("Review edit" if old else "Review addition", width="stretch", type="primary"):
            act(k, k.stock, index if old else None,
                dict(name=name.strip(), quantity=qty, unit=unit.strip() or None))
        if old and st.form_submit_button("Remove ingredient", width="stretch"):
            act(k, k.stock, index, None)
    if not items and profile.pantry is not None and st.button("Leave pantry unspecified"):
        act(k, k.propose, {"pantry": None})


def preferences(k, snapshot, expanded=False):
    p = snapshot.profile
    with st.expander("Profile & restrictions", icon=":material/tune:", expanded=expanded):
        with st.form(f"profile-{snapshot.revision}"):
            from app.allergens import DIETS
            st.markdown("**Food preferences and allergies**")
            diet = st.multiselect("Dietary preferences", sorted(set(DIETS) | set(p.dietary_preference)),
                                  default=p.dietary_preference, format_func=title)
            allergies = st.text_input("Allergies", ", ".join(p.allergies), placeholder="Comma-separated")
            st.markdown("**Your kitchen**")
            specified = st.checkbox("Specify available equipment", value=p.available_equipment is not None)
            equip = st.text_input("Equipment", ", ".join(e.name for e in p.available_equipment or []),
                                  help="Checked with no equipment listed means none. Unchecked means unspecified.")
            levels = [None, "beginner", "intermediate", "advanced"]
            a,b,c = st.columns(3)
            skill = a.selectbox("Skill level", levels, index=levels.index(p.skill_level),
                                 format_func=lambda x: x.title() if x else "Unspecified")
            servings = b.number_input("Servings", 1, 9999, value=p.servings, placeholder="Original yield")
            minutes = c.number_input("Maximum minutes", 1, 99999, value=p.max_cooking_time_mins,
                                      placeholder="No limit")
            if st.form_submit_button("Review profile", width="stretch"):
                known = {e.name:e.model_dump() for e in p.available_equipment or []}
                proposed = dict(allergies=names(allergies), dietary_preference=diet, skill_level=skill,
                                servings=servings, max_cooking_time_mins=minutes,
                                available_equipment=[known.get(n, {"name":n}) for n in names(equip)]
                                if specified else None)
                act(k, k.propose, {key:v for key,v in proposed.items() if v != p.model_dump()[key]})


def review(k, pending):
    st.subheader("Review changes")
    st.caption("Your confirmed profile stays active until you confirm.")
    before = k.session.snapshot().profile.model_dump()
    after = pending.proposed_profile.model_dump()
    if pending.removed_allergies or pending.removed_dietary_preferences:
        st.warning("This change removes a confirmed restriction.")
    st.badge("Awaiting confirmation", color="orange")
    for key in sorted(pending.changes.model_fields_set):
        st.markdown("**"+label(key)+"**")
        for col, heading, data in zip(st.columns(2), ("Confirmed", "Proposed"), (before, after)):
            col.caption(heading)
            col.text(preference(key, data[key]))
    a, b = st.columns(2)
    if a.button("Confirm changes", type="primary", width="stretch", key="accept-"+pending.proposal_id):
        act(k, k.decide, pending, True)
    if b.button("Reject changes", width="stretch", key="reject-"+pending.proposal_id):
        act(k, k.decide, pending, False)


def summary(k, snapshot):
    items = snapshot.profile.pantry or []
    counts = [(len(items), "Pantry items"), (sum(i.quantity is None for i in items), "Unknown amounts"),
              (len(k.cards), "Matches shown"), (sum(d.fully_feasible for d, _ in k.cards), "Ready to cook")]
    st.html('<div class="pc-counts">' + "".join(f"<div><b>{n}</b>{label}</div>" for n, label in counts) + "</div>")


def discover(k, snapshot):
    summary(k, snapshot)
    with st.container(gap="small"):
        query = ""
        if not cloud():
            query = st.text_input("What sounds good?", placeholder="A quick lunch, lemon, something crispy…",
                                  key="query", max_chars=2000, persist_state="session", icon=":material/search:")
        mode, ready, go = st.columns([1.2,1,1], vertical_alignment="bottom")
        ranking = mode.selectbox("Rank by", ["Structured"] if cloud() else ["Hybrid", "Structured", "Semantic"], key="ranking",
                                 disabled=cloud(),
                                 persist_state="session")
        cook = ready.checkbox("Cook now", help="Only recipes with verified required quantities.",
                              key="cook_now", persist_state="session")
        if go.button("Find recipes", type="primary", width="stretch"):
            act(k, k.discover, query, ranking.lower(), cook)
    with st.container(horizontal=True, vertical_alignment="center"):
        with st.popover("Pantry", icon=":material/grocery:"):
            pantry(k, snapshot)
        with st.popover("Restrictions", icon=":material/tune:"):
            preferences(k, snapshot, True)
        st.caption("Pantry fit only · Semantic and hybrid search available locally." if cloud() else
                   "No Gemini requests · Text ranks preferences. Set hard limits in My Profile.")
    if k.page:
        if not cloud():
            st.caption(f"Ranked by {label(k.page.effective_mode)}")
        if k.page.fallback_reason:
            st.info("Using pantry-based recommendations because the query is empty." if k.page.fallback_reason == "empty_query"
                    else "Semantic search unavailable. Using pantry-based recommendations.")
        if not k.cards:
            st.info(k.page.explanation if not k.page.candidates else "No results meet the temporary filters.")
    elif not k.cards:
        if snapshot.profile.pantry:
            st.info("Your pantry is ready. Find recipes to see current matches and quantity checks.")
        else:
            st.info("Start in My Pantry or use Pantry above. Add what you have, then confirm your changes.")
    cards(k)


def authorized(k):
    if k.access.allowed():
        if cloud():
            st.caption(f"Demo access · {count(10-k.access.counts['chat'], 'AI message')} and "
                       f"{count(3-k.access.counts['video'], 'video request')} remaining")
        return True
    if not configured():
        st.info("Gemini is disabled in this demo. Pantry and cookbook tools remain available.")
        return False
    with st.form("unlock", clear_on_submit=True):
        code = st.text_input("Demo access code", type="password", max_chars=256)
        if st.form_submit_button("Unlock Gemini"):
            if k.access.unlock(code):
                st.rerun()
            st.error("Access denied.")
    return False


def collapse_history():
    st.session_state.open_recipe = None
    for key in list(st.session_state):
        if key.startswith("previous-"):
            st.session_state[key] = False


def response_text(text):
    return text.replace("Structured ranking used: semantic_unavailable",
                        "Using pantry-based recommendations.").replace(
        "Structured ranking used: empty_query", "Ranked by pantry fit.").replace(
        "Used deterministic checks.", "Used standard recipe matching.").replace(
        "Temporary task filters apply. Your confirmed profile is unchanged.", "").strip()


def conversation(k):
    allowed = authorized(k)
    enabled = st.toggle("Use Gemini for new messages", key="use_gemini", disabled=not allowed,
                        persist_state="session", help="Switch off to use standard recipe matching.") and allowed
    if enabled:
        st.caption("Messages and relevant kitchen data go to Google. Charges may apply.")
    else:
        st.caption("Standard recipe matching · No Gemini requests")
    if not k.messages:
        st.subheader("What would you like to cook?", anchor=False)
        st.text("Try “I have paneer, onion and tomato. What can I cook within 30 minutes?”")
    revision = k.session.snapshot().revision
    current_refs = [d.reference_id for d, _ in k.cards]
    represented = False
    for i, (role, text) in enumerate(k.messages):
        with st.chat_message(role, avatar=":material/person:" if role == "user" else ":material/skillet:"):
            if i not in k.history:
                st.text(response_text(text) if role == "assistant" else text)
                continue
            past, chosen = k.history[i]
            prompt = k.messages[i-1][1]
            same_results = [d.reference_id for d, _ in past] == current_refs
            represented |= same_results
            current = i == len(k.messages)-1 and same_results
            is_selection = chosen and not text.startswith("Verified against your current kitchen.")
            if is_selection:
                kind = response_kind(prompt)
                intro = text if kind == "servings" else {
                    "missing":"Pantry check", "method":"Cooking instructions", "recipe":"Complete recipe"
                }[kind]
            else:
                intro = "One recipe for your kitchen." if len(past) == 1 else f"{len(past)} recipes for your kitchen."
                extra = response_text(text.partition("\n")[2])
                if extra:
                    intro += " " + extra
            if current:
                st.text(intro)
                if is_selection:
                    focused(k, chosen, kind, f"answer-{i}")
                else:
                    cards(k, f"chat-{i}")
                continue
            if not is_selection and extra:
                st.text(extra)
            if past[0][0].revision != revision:
                st.caption("Historical assessment · pantry or profile changed. Recheck before cooking.")
            caption = ("Previous response · "+chosen.recipe.name if is_selection else
                       f"Previous recommendations ({count(len(past), 'recipe')})")
            with st.expander(caption, key=f"previous-{i}", on_change="rerun") as panel:
                if panel.open:
                    st.caption("Read-only snapshot · Earlier pantry assessment")
                    if is_selection:
                        focused(k, chosen, kind, f"past-{i}")
                    else:
                        for j, (d, _) in enumerate(past):
                            compact_row(k,d,None,historical=True)
                            with st.expander("Recipe · "+d.recipe.name, key=f"history-{i}-{j}", on_change="rerun") as item:
                                if item.open:
                                    details(k,d,f"past-{i}-{j}",image=False)
    #A new Discover search can replace the active results without adding a chat turn.
    if k.cards and not represented:
        if not k.history and k.messages and k.detail and not k.page:
            details(k, k.detail, "detail-chat")
        else:
            cards(k, "chat")
    prompt = st.chat_input("Ask about your kitchen…", max_chars=2000, key="chat-"+k.ticket,
                           on_submit=collapse_history)
    if prompt:
        act(k, k.ask, prompt, enabled)


def experiment(k):
    st.warning("Experimental · synthetic avocado toast example only. Culinary and allergy safety are unverified.")
    st.caption("Uses a separate sample pantry. No changes to your kitchen or the cookbook.")
    if not k.demo or k.demo.outcome:
        if k.demo:
            st.text(k.demo.outcome + " in the demo only.")
        if st.button("Prepare example", type="primary"):
            act(k, k.start_demo)
        return
    st.subheader("Review the proposed variation")
    for decision in k.demo.proposal.review.plans[0].decisions:
        st.text(f"Replace {decision.original} with {amount(decision.needed, decision.unit)} {decision.substitute}.")
        st.text(decision.adjustment)
        st.text(decision.limitation)
    left, right = st.columns(2)
    if left.button("Confirm example", type="primary"):
        act(k, k.demo.decide, True)
    if right.button("Reject example"):
        act(k, k.demo.decide, False)


VIDEO_ERRORS = {
    "limit": "Demo access unavailable or request limit reached.",
    "disabled": "Video extraction is disabled. Check Gemini access and model configuration.",
    "non_recipe": "No recipe found in the clip.",
    "unsupported": "Gemini could not analyze this video format or content.",
    "multiple_recipes": "Several recipes were detected without a single main dish.",
    "insufficient": "The first ten minutes did not identify a dish and its ingredients.",
    "request_rejected": "Gemini rejected the video request (400). Check input and model compatibility.",
    "access_denied": "Gemini denied access to the request or video (403).",
    "no_response": "Gemini returned no usable completed response.",
    "truncated": "Gemini reached its output limit. No draft was accepted.",
    "unavailable": "Video unavailable or private, or access denied.",
    "invalid": "Gemini output failed recipe schema validation. No draft was accepted.",
    "timeout": "Video analysis timed out.",
    "quota": "Gemini quota reached.",
    "provider": "Gemini is unavailable. No draft was accepted.",
}


def videos(k, snapshot):
    from app import config, youtube
    st.subheader("YouTube Recipes", anchor=False)
    st.caption("Send a public video to Gemini for analysis. Only the first ten minutes are requested. "
               "Steps or ingredients may be missing. Charges may apply.")
    enabled = authorized(k) and bool(config.GEMINI_API_KEY and config.GEMINI_MODEL == youtube.MODEL)
    if not enabled and not cloud():
        st.info(VIDEO_ERRORS["disabled"])
    with st.form("video-" + k.ticket, enter_to_submit=False):
        raw = st.text_input("Public YouTube or Shorts URL", max_chars=1024, key="video_url",
                            placeholder="https://www.youtube.com/watch?v=…")
        submit = st.form_submit_button("Extract recipe", type="primary", disabled=not enabled)
    if enabled and submit:
        def analyze():
            k.video = None
            try:
                url = youtube.canonical_url(raw)
            except ValueError:
                k.notice = ("error", "Enter a valid HTTPS YouTube watch, Shorts or youtu.be link.")
                return
            k.video = youtube.extract(url, k.access)
            if k.video.attempted:
                k.video_events.append((k.video.status, k.video.ms, k.video.usage))

        with st.spinner("Analyzing the first ten minutes…"):
            k.submit(k.ticket, analyze)
        st.rerun()
    if k.video is None:
        return
    result = k.video
    with st.container(horizontal=True):
        st.link_button("Open original video", result.url)
        if st.button("Clear recipe"):
            k.video = None
            st.rerun()
    r = result.draft
    if not r:
        st.warning(VIDEO_ERRORS[result.status])
        return
    st.warning("AI-generated, unverified draft · " + ("Partial extraction" if result.status == "partial"
               else "Extraction complete") + ". Verify every step and allergen against the source.")
    profile = snapshot.profile
    matches, checks = r.compare(result.url, profile)
    st.subheader(markdown_escape(r.title), anchor=False)
    times = join(f"Prep {r.prep_time_mins} min" if r.prep_time_mins is not None else None,
                 f"Cook {r.cook_time_mins} min" if r.cook_time_mins is not None else None)
    metadata = join(r.cuisine, f"Serves {r.servings}" if r.servings else None, times, r.difficulty,
                    f"Reported diet · {title(r.dietary_classification)}" if r.dietary_classification else None)
    if metadata:
        st.text(metadata)
    if r.equipment:
        st.text("Equipment · " + human(r.equipment))
    st.text("Reported allergens · " + (human(r.allergens) if r.allergens else "Unknown"))
    for note in r.uncertainties:
        st.text("Uncertain · " + note)
    if any(c.blocks for c in checks):
        st.error("This draft does not meet or cannot verify your restrictions. Do not rely on it.")
    for check in checks:
        if check.status in ("conflict", "unknown"):
            st.text(check.name.title() + " · " + check.reason)
    left, right = st.tabs(["Ingredients", "Method"])
    with left:
        if profile.servings:
            st.caption(f"Comparing for {count(profile.servings, 'serving')}." if r.servings else
                       "Original yield unknown. Scaled quantities cannot be verified.")
        with st.container(horizontal=True):
            for code, word, color in (("available","available","green"), ("missing","missing","red"),
                                      ("insufficient","short","orange"), ("unknown","to check","blue")):
                st.badge(f"{sum(m.status == code for m in matches)} {word}", color=color)
        unknown = sum(m.required_unknown for m in matches)
        if unknown:
            st.caption(f"Required amount unknown for {count(unknown, 'ingredient')}, including "
                       f"{sum(m.absent and m.required_unknown for m in matches)} missing from your pantry.")
        comparison(matches, scroll=True)
        with st.expander("Original extracted ingredients"):
            for line in r.ingredients:
                st.text(join(title(line.name), amount(line.quantity,line.unit)))
    with right:
        method(r.steps)


def seconds(ms):
    if ms is None:
        return "Unknown"
    return f"{ms:,.0f} ms" if ms < 1000 else f"{ms/1000:,.2f} s"


def number(value):
    return "Unknown" if value is None else f"{value:,}"


def money(value):
    return "Unavailable" if value is None else f"${value:.8f}".rstrip("0").rstrip(".")


def analytics(k):
    from app.ui_metrics import estimate_cost, reconcile
    data = summarize(k.events)
    videos = [reconcile(usage) for _, _, usage in k.video_events]
    video_cost = estimate_cost(videos, data["rates"])
    combined = None if data["estimate"] is None or video_cost is None else data["estimate"] + video_cost
    rows = data["rows"] + videos

    def total(field):
        values = [row["reported"][field] for row in rows]
        return None if None in values else sum(values)

    st.subheader("Session analytics", anchor=False)
    st.caption("Gemini activity across AI Chef and YouTube · Estimates in USD, actual billing may differ.")
    with st.grid(3, min_column_width=190, gap="small"):
        for name, value in (
                ("Provider attempts", number(data["attempts"]+len(videos))),
                ("Native function calls", number(data["native"])),
                ("Tool dispatches", number(data["dispatched"])),
                ("Total tokens", number(total("total"))),
                ("AI Chef model time", seconds(data["model_ms"])),
                ("Combined estimate", money(combined))):
            st.metric(name, value, border=True)
    with st.grid(2, min_column_width=280, gap="medium"):
        for name, attempts, tokens, elapsed, cost in (
                ("AI Chef & kitchen", data["attempts"], data["totals"]["total"], data["latency"], data["estimate"]),
                ("YouTube Recipes", len(videos), None if any(v["reported"]["total"] is None for v in videos)
                 else sum(v["reported"]["total"] for v in videos), sum(ms for _,ms,_ in k.video_events), video_cost)):
            with st.container(gap="xsmall"):
                st.markdown(f"**{name}**")
                st.text(join(count(attempts, "attempt"), count(tokens, "token") if tokens is not None else "Tokens unknown",
                             money(cost)+" estimated" if cost is not None else "Estimate unavailable"))
                st.caption("Cumulative backend time · "+seconds(elapsed))
    if not data["rates"]:
        st.caption("Estimate unavailable. Configure all three pricing settings in DEPLOYMENT.md.")
    elif combined is None:
        st.caption("Incomplete or inconsistent token counts prevent a combined estimate.")
    if data["mode"]:
        st.caption("Latest search · "+label(data["mode"]) + (" · Pantry-based fallback" if data["fallback"] else ""))
    if k.events:
        st.markdown("**Recent actions**")
        for event in reversed(k.events[-3:]):
            issue = event.get("provider_state") or event.get("error")
            st.text(join(label(event["action"]), label(issue) if issue else None, seconds(event["ms"])))
    with st.expander("Token breakdown and timing"):
        with st.grid(3, min_column_width=150):
            for field in ("prompt","output","thinking"):
                st.metric(title(field)+" tokens", number(total(field)))
        st.text(join("Internal tool calls · "+number(data["internal"]), "Tool time · "+seconds(data["tool_ms"])))
        if rows:
            st.dataframe([{"Source":source, "Request":i,
                           **{title(key):number(v) for key,v in row["reported"].items()},
                           "Residual":number(row["residual"]), "Accounting":title(row["state"])}
                          for source, group in (("AI Chef", data["rows"]), ("YouTube", videos))
                          for i, row in enumerate(group, 1)], hide_index=True, alt="Reported usage per request")
        if videos:
            st.text("AI Chef tokens · " + join(*(f"{title(field)} {number(value)}"
                                             for field, value in data["totals"].items())))
            st.dataframe([{"Video outcome":label(code), "Elapsed":seconds(ms)}
                          for code,ms,_ in k.video_events], hide_index=True, alt="Video extraction times")
    with st.expander("Technical diagnostics and accounting"):
        if data["rates"]:
            day, input_rate, generated_rate = data["rates"]
            st.text(f"Rates dated {day} · USD per million tokens · Input {input_rate:g} · Generated {generated_rate:g}")
        st.caption("Generated tokens equal total minus prompt. This counts thinking once. Residual equals "
                   "generated minus output and does not replace missing thinking counts. Model time sums "
                   "AI Chef attempts. Backend times exclude browser rendering and can include tool work. "
                   "Native calls include rejected requests. Dispatches include local actions. The synthetic demo is excluded.")
        if k.events:
            st.dataframe([{"Action":e["action"],"Latency":seconds(e["ms"]),"Mode":e.get("mode") or "—",
                           "Error":e.get("error") or "—","Provider":e.get("provider_state") or "—",
                           "Fallback":str(e.get("fallback") or "—")} for e in k.events[-10:]],
                         hide_index=True, alt="Last ten kitchen actions")


def render():
    if "kitchen" not in st.session_state:
        st.session_state.kitchen = Kitchen()
    k = st.session_state.kitchen
    st.html(BANNER.replace("EDITION", "Portfolio demo" if cloud() else "Local cookbook")
            .replace("ARTWORK", b64encode(ART).decode("ascii")))
    snapshot = k.session.snapshot()
    pending = k.session.pending_update()
    views = ["Discover", "My Pantry", "Assistant", "My Profile", "Analytics", "YouTube Recipes"]
    if not cloud() and os.getenv("PANTRY_CHEF_DEMO") == "1":
        views.append("Substitution demo")
    st.session_state.setdefault("workspace", "Discover")
    active = st.segmented_control("Workspace", views, required=True,
                                  format_func=lambda name: "AI Chef" if name == "Assistant" else name,
                                  key="workspace", label_visibility="collapsed", width="stretch", wrap=True)
    if active in {"Discover", "My Profile"} or snapshot.profile.allergies:
        st.caption("The cookbook cannot confirm allergen absence. Declared allergies exclude all sample recipes.")
    task = k.session.context_snapshot().task
    if task.get("ingredients"):
        st.text("Temporary ingredients · " + human(task["ingredients"]) + " · Pantry unchanged")
    filters = task.get("constraints", {})
    p = snapshot.profile
    has_filters = (filters or task.get("no_cook") or task.get("cook_now") or
                   p.dietary_preference or p.allergies or p.max_cooking_time_mins)
    if has_filters and active in {"My Profile", "Discover", "Assistant"}:
        with st.container(horizontal=True, gap="xsmall"):
            for key in ("dietary_preference","allergies","max_cooking_time_mins"):
                value = getattr(p,key)
                if value:
                    prefix = "Allergies · " if key == "allergies" else ""
                    st.badge(markdown_escape(prefix + preference(key,value)), color="red" if prefix else "green")
            for key, value in filters.items():
                prefix = "Allergies · " if key == "allergies" else ""
                st.badge("Temporary · " + markdown_escape(prefix + preference(key,value)),color="orange")
            for key in ("no_cook", "cook_now"):
                if task.get(key):
                    st.badge("Temporary · " + label(key), color="orange")
        if filters or task.get("no_cook") or task.get("cook_now"):
            st.caption("Say “new task dinner” in AI Chef to clear temporary filters.")
    if k.notice:
        getattr(st, k.notice[0])(k.notice[1])
    if pending:
        review(k, pending)
    elif active == "Discover":
        discover(k, snapshot)
    elif active == "My Pantry":
        st.subheader("My Pantry", anchor=False)
        summary(k, snapshot)
        if not snapshot.profile.pantry:
            st.info("Add an ingredient, then review and confirm it. Leave unknown quantities blank.")
        with st.container(border=True):
            pantry(k, snapshot)
    elif active == "My Profile":
        st.subheader("My Profile", anchor=False)
        st.caption("Confirmed restrictions apply across your kitchen. Leave equipment unspecified to skip that filter.")
        preferences(k, snapshot, True)
    elif active == "Assistant":
        conversation(k)
    elif active == "YouTube Recipes":
        videos(k, snapshot)
    elif active == "Analytics":
        analytics(k)
    elif active == "Substitution demo":
        experiment(k)
    st.divider()
    with st.container(horizontal=True, vertical_alignment="center"):
        st.button("Reset session", on_click=reset, icon=":material/restart_alt:")
        st.caption("Clears this kitchen, conversation and session analytics.")
