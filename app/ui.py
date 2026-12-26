"""Streamlit presentation. Only static, application-owned markup is rendered."""
from base64 import b64encode
import os
import re

import streamlit as st

from app.kitchen import Kitchen
from app.demo import cloud, configured
from app.ui_metrics import summarize
from app.recipe_images import illustration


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
.stMainBlockContainer {max-width:1450px;padding:4.2rem clamp(1rem,5vw,5rem) 3rem}
.pc-cover {background:#194833;border-radius:22px;padding:16px 30px;color:#fff9e6;
display:flex;align-items:center;justify-content:space-between;gap:10px}
.pc-cover strong {font:normal clamp(30px,4vw,50px)/1.1 Georgia,serif;letter-spacing:-1px}
.pc-cover small {display:block;color:#d6e7a4;letter-spacing:2.6px;font-weight:650;margin-bottom:8px}
.pc-cover img {width:22%;max-width:150px}
h2,h3 {font-family:Georgia,serif!important;letter-spacing:-.4px}
.st-key-recipes img,.st-key-detail img {border-radius:12px}
.st-key-recipes h3 {font-size:1.48rem;line-height:1.18;padding:0}
[data-testid="stCaptionContainer"] {opacity:1!important}
[data-testid="stCaptionContainer"] p {color:#354f42}
.st-key-workspace [role="radiogroup"] {gap:5px;background:#ebefe4;padding:5px;border-radius:16px}
.st-key-workspace button[role="radio"] {border:none!important;border-radius:12px!important;min-height:38px}
.st-key-workspace button[aria-checked="true"] {background:#23533c!important;color:#fffdf3!important}
.st-key-workspace button[aria-checked="true"] p {color:#fffdf3!important;font-weight:600}
@media(max-width:640px){.st-key-workspace button[role="radio"]{flex:1 1 29%!important;padding:0 4px}}
.pc-counts {display:flex;gap:10px;flex-wrap:wrap}
.pc-counts div {flex:1 1 125px;background:#eef1e6;color:#234b35;padding:10px 16px;border-radius:14px}
.pc-counts b {font:600 24px Georgia,serif;margin-right:10px}
@media(max-width:640px){.pc-cover{padding:18px}.pc-cover img{width:24%}.pc-cover small{font-size:10px;letter-spacing:1px}
.pc-counts div{padding:8px 10px;font-size:13px}.pc-counts b{font-size:19px}}
</style>
<div class="pc-cover"><div><small>PANTRY CHEF &nbsp; / &nbsp; SAMPLE COOKBOOK</small>
<strong>What’s cooking?</strong><div style="margin-top:8px">Start with what you have. See what you need.</div></div>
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


def amount(q, unit):
    return f"{q:g} {unit or ''}".strip() if q is not None else "Amount unknown"


def names(value):
    return [x.strip() for x in value.split(",") if x.strip()]


def pantry(k, snapshot):
    profile = snapshot.profile
    items = profile.pantry or []
    st.subheader("Pantry", anchor=False)
    if not items:
        st.caption("Add an ingredient to get started." if profile.pantry is None else "Your pantry is empty.")
    if items:
        with st.grid(3, min_column_width=225):
            for i, item in enumerate(items):
                with st.container(border=True, gap="xsmall"):
                    st.write(f"**{i+1}. {escape(item.name)}**")
                    st.caption(amount(item.quantity, item.unit))
    options = ["Add ingredient"] + [f"Edit item {i+1}" for i in range(len(items))]
    choice = st.selectbox("Pantry action", options, label_visibility="collapsed",
                          key=f"stock-{snapshot.revision}") if items else options[0]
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
            diet = st.multiselect("Dietary preferences", sorted(set(DIETS) | set(p.dietary_preference)),
                                  default=p.dietary_preference)
            allergies = st.text_input("Allergies", ", ".join(p.allergies), placeholder="Comma-separated")
            specified = st.checkbox("Specify available equipment", value=p.available_equipment is not None)
            equip = st.text_input("Equipment", ", ".join(e.name for e in p.available_equipment or []),
                                  help="Checked with no equipment listed means none. Unchecked means unspecified.")
            levels = [None, "beginner", "intermediate", "advanced"]
            skill = st.selectbox("Skill level", levels, index=levels.index(p.skill_level),
                                 format_func=lambda x: x.title() if x else "Unspecified")
            servings = st.number_input("Servings", 1, 9999, value=p.servings, placeholder="Original yield")
            minutes = st.number_input("Maximum minutes", 1, 99999, value=p.max_cooking_time_mins,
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
    for key in pending.changes.model_fields_set:
        st.write(key.replace("_", " ").title())
        for col, label, data in zip(st.columns(2), ("Current", "Proposed"), (before, after)):
            col.caption(label)
            values = data[key]
            if isinstance(values, list):
                for item in values:
                    if isinstance(item, dict):
                        col.text(item["name"] + (" · " + amount(item["quantity"], item["unit"])
                                                if "quantity" in item else ""))
                    else:
                        col.text(item)
                if not values:
                    col.text("None")
            else:
                col.text("Unspecified" if values is None else str(values))
    a, b = st.columns(2)
    if a.button("Confirm changes", type="primary", width="stretch", key="accept-"+pending.proposal_id):
        act(k, k.decide, pending, True)
    if b.button("Reject changes", width="stretch", key="reject-"+pending.proposal_id):
        act(k, k.decide, pending, False)


def photo(k, d):
    data, specific = illustration(k.session.source_identity, d.external_id)
    if data:
        label = d.recipe.name if specific else "Neutral placeholder"
        st.image(data, width="stretch", alt=f"{label} · AI-generated illustration")
        if not specific:
            st.caption("Placeholder · recipe illustration unavailable")
    else:
        st.caption("Illustration unavailable")


def details(k, d, key="detail"):
    recipe = d.recipe
    with st.container(border=True, key=key):
        pic, info = st.columns([1, 2], gap="medium")
        with pic:
            photo(k, d)
        with info:
            st.caption(f"{recipe.id}   /   {recipe.source.source_name}")
            st.subheader(escape(recipe.name), anchor=False)
            if d.requested_servings and not recipe.servings:
                st.warning("Original yield unknown. Serving adjustments cannot be verified.")
            st.text(f"Original servings   {recipe.servings or 'unknown'}     ·     Requested   {d.requested_servings or 'original'}")
            st.text("Equipment   " + (", ".join(e.name for e in recipe.equipment) or "Not specified"))
            st.text("Declared allergens   " + (", ".join(recipe.allergens) or "None listed — absence unverified"))
        st.write("**Pantry check · requested yield**")
        labels = {"available": ("Enough", "green"), "insufficient": ("Short", "orange"),
                  "missing": ("Missing", "red"), "unknown": ("Check amount", "gray")}
        with st.grid(3, min_column_width=280, gap="small"):
            for x in d.requirements:
                with st.container(border=True, gap="xsmall"):
                    label, color = labels.get(x.status, ("Check amount", "gray"))
                    st.badge(label, color=color)
                    st.write("**" + escape(x.name) + "**")
                    stock = "Not in pantry" if x.status == "missing" else (
                        "Amount unknown" if x.available is None else f"Have {amount(x.available, x.unit)}")
                    st.text(f"Need {amount(x.required, x.unit)} · {stock}")
                    if x.status != "available":
                        st.caption(x.explanation)
        st.write("**Original ingredients**")
        for i in recipe.ingredients:
            st.text(" · ".join(x for x in (i.name, amount(i.quantity,i.unit), i.size, i.preparation,
                                           "Optional" if i.optional else "") if x))
        st.write("**Method · original batch**")
        for step in recipe.steps:
            st.text(f"{step.step_number}.  {step.instruction}")
        if not recipe.steps:
            st.caption("No instructions recorded.")


def escape(value):
    return re.sub(r"([^\w\s])", r"\\\1", value)


def cards(k):
    if not k.cards:
        return
    st.caption("AI-generated illustrations · Ingredients, allergens and portions come from the cookbook. "
               "Garnishes and sides may differ.")
    if k.detail:
        details(k, k.detail)
    st.subheader("Your matches", anchor=False)
    with st.grid(3, min_column_width=310, gap="medium", key="recipes"):
        for d, scores in k.cards:
            r = d.recipe
            with st.container(border=True, gap="small", height="stretch"):
                photo(k, d)
                st.badge("Ready to cook" if d.fully_feasible else "Check pantry",
                         color="green" if d.fully_feasible else "orange")
                st.subheader(escape(r.name), anchor=False)
                st.caption(f"{r.id}   ·   {r.cuisine or r.source.source_name}   ·   {r.dietary_classification or 'Diet unspecified'}   ·   {r.difficulty or 'Skill unspecified'}")
                prep = r.prep_time_mins if r.prep_time_mins is not None else "—"
                cook = r.cook_time_mins if r.cook_time_mins is not None else "—"
                st.text(f"Prep {prep} min   ·   Cook {cook} min   ·   Serves {d.requested_servings or r.servings or '—'}")
                st.text(f"{len(d.missing)} missing   ·   {len(d.insufficient)} short   ·   {len(d.unknown)} unknown")
                if scores:
                    rank = scores.semantic if k.page.effective_mode == "semantic" else scores.hybrid
                    st.progress(float(scores.quantity_coverage))
                    st.caption(f"Quantity coverage {scores.quantity_coverage:.0%}  ·  Feasibility {scores.feasibility:.2f}"
                               + (f"  ·  Rank {rank:.2f}" if rank is not None else ""))
                if st.button("View recipe", key="view-"+d.reference_id, width="stretch", icon=":material/menu_book:"):
                    act(k, k.select, d.reference_id, d.internal_id)


def summary(k, snapshot):
    items = snapshot.profile.pantry or []
    counts = [(len(items), "Pantry items"), (sum(i.quantity is None for i in items), "Unknown amounts"),
              (len(k.cards), "Matches shown"), (sum(d.fully_feasible for d, _ in k.cards), "Ready to cook")]
    st.html('<div class="pc-counts">' + "".join(f"<div><b>{n}</b>{label}</div>" for n, label in counts) + "</div>")


def discover(k, snapshot):
    summary(k, snapshot)
    with st.container(border=True):
        query = ""
        if not cloud():
            query = st.text_input("What sounds good?", placeholder="A quick lunch, lemon, something crispy…",
                                  key="query", max_chars=2000, persist_state="session", icon=":material/search:")
        mode, ready, go = st.columns([1.2,1,1], vertical_alignment="bottom")
        ranking = mode.selectbox("Rank by", ["Structured"] if cloud() else ["Hybrid", "Structured", "Semantic"], key="ranking",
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
        st.caption("No Gemini requests · Ranked by pantry fit." if cloud() else
                   "No Gemini requests · Text ranks preferences. Set hard limits in My Profile.")
    if k.page:
        st.caption(f"Requested {k.page.requested_mode}   /   Using {k.page.effective_mode}")
        if k.page.fallback_reason:
            st.info("Structured results because the query is empty." if k.page.fallback_reason == "empty_query"
                    else "Semantic search unavailable. Showing structured results.")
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
            st.caption(f"Demo access · {10-k.access.counts['chat']} AI messages and "
                       f"{3-k.access.counts['video']} video requests left in this session.")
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


def conversation(k):
    allowed = authorized(k)
    enabled = st.toggle("Use Gemini for new messages", key="use_gemini", disabled=not allowed, persist_state="session",
                        help="May incur charges. Sends requests and relevant kitchen data to Google.")
    enabled = enabled and allowed
    if enabled:
        st.warning("Messages and relevant pantry, profile and recipe data may be sent to Gemini. Charges may apply.")
    else:
        st.caption("Local only · structured fallback, verified details and missing ingredients. Use My Pantry and My Profile for edits.")
    if not k.messages:
        st.subheader("Try asking", anchor=False)
        for col, prompt in zip(st.columns(3), ("Recommend dinner within 20 minutes",
                                               "Show the first recipe", "What am I missing?")):
            with col.container(border=True):
                st.text("“" + prompt + "”")
    current = {d.reference_id for d, _ in k.cards}
    active = next((i for i in reversed(k.history)
                   if current == {d.reference_id for d, _ in k.history[i][0]}), None)
    revision = k.session.snapshot().revision
    for i, (role, text) in enumerate(k.messages):
        with st.chat_message(role):
            st.text(text)
            if i == active:
                cards(k)
            elif i in k.history:
                past, selected = k.history[i]
                changed = past[0][0].revision != revision
                st.caption("Historical assessment · pantry or profile changed. Search again before cooking."
                           if changed else "Earlier assessment · read only")
                for j, (d, _) in enumerate(past):
                    item = selected if selected and selected.reference_id == d.reference_id else d
                    label = (f"{escape(item.recipe.name)} · {len(item.missing)} missing · "
                             f"{len(item.insufficient)} short · {len(item.unknown)} unknown")
                    with st.expander(label, key=f"past-{i}-{j}", on_change="rerun") as panel:
                        if panel.open:
                            details(k, item, key=f"past-detail-{i}-{j}")
    prompt = st.chat_input("Ask about your kitchen…", max_chars=2000, key="chat-"+k.ticket)
    if prompt:
        act(k, k.ask, prompt, enabled)
    if active is None:
        cards(k)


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
    with st.container(border=True):
        st.text(r.title)
        st.text("   ·   ".join(f"{key} {value if value is not None else 'unknown'}" for key, value in (
            ("Cuisine", r.cuisine), ("Serves", r.servings), ("Prep (min)", r.prep_time_mins),
            ("Cook (min)", r.cook_time_mins), ("Difficulty", r.difficulty))))
        st.text("Equipment · " + (", ".join(r.equipment) or "Unknown"))
        st.text("Reported diet · " + (r.dietary_classification or "Unknown"))
        st.text("Reported allergens · " + (", ".join(r.allergens) or "Unknown"))
        for note in r.uncertainties:
            st.text("Uncertain · " + note)
    if any(c.blocks for c in checks):
        st.error("This draft does not meet or cannot verify your restrictions. Do not rely on it.")
    for check in checks:
        if check.status in ("conflict", "unknown"):
            st.text(check.name.title() + " · " + check.reason)
    st.subheader("Pantry comparison", anchor=False)
    if profile.servings:
        st.caption(f"Comparing for {profile.servings} servings." if r.servings else
                   "Original yield unknown. Scaled quantities cannot be verified.")
    st.text("   ·   ".join(f"{state.title()} {sum(m.status == state for m in matches)}"
                            for state in ("available", "missing", "insufficient", "unknown")))
    unknown = sum(m.required_unknown for m in matches)
    if unknown:
        st.caption(f"Required amount unknown for {unknown} groups, including "
                   f"{sum(m.absent and m.required_unknown for m in matches)} absent from the pantry.")
    with st.expander("Original extracted ingredients"):
        for line in r.ingredients:
            st.text(f"{line.name} · {amount(line.quantity, line.unit)}")
    for m in matches:
        with st.container(border=True):
            st.text(f"{m.name} · {m.status.title()}")
            st.text("Comparison · " + ", ".join(f"{amount(i.quantity, i.unit)} {i.size or ''}".strip()
                                                  for i in m.requirements))
            st.text(f"Need {amount(m.required, m.unit)}   /   Have {amount(m.available, m.unit)}")
            st.text(m.explanation)
    st.subheader("Preparation and cooking", anchor=False)
    if not r.steps:
        st.info("No reliable steps extracted.")
    for n, step in enumerate(r.steps, 1):
        st.text(f"{n}. {step}")


def analytics(k):
    if k.video_events:
        from app.ui_metrics import estimate_cost, rates, reconcile
        st.subheader("YouTube extraction", anchor=False)
        st.caption(f"{len(k.video_events)} provider attempts · excluded from kitchen and chat totals below")
        video_cost = estimate_cost([reconcile(u) for _, _, u in k.video_events], rates())
        st.caption("Video estimate unavailable" if video_cost is None else f"Video estimate USD {video_cost:.8f}")
        st.dataframe([{"Outcome":status, "Time (ms)":round(ms),
                       **{key:str(v) if v is not None else "Missing"
                          for key,v in reconcile(usage)["reported"].items()}}
                      for status, ms, usage in k.video_events])
    with st.container():
        data = summarize(k.events)
        st.subheader("Session analytics", anchor=False)
        st.caption("Kitchen and AI Chef · Video requests are counted separately.")
        with st.grid(4, min_column_width=155):
            for label, field in (("Provider attempts", "attempts"), ("Native calls emitted", "native"),
                                 ("Tool dispatches", "dispatched"), ("Internal calls", "internal")):
                st.metric(label, "Unknown" if data[field] is None else data[field], border=True)
        st.caption("Native calls are recorded model requests for tools, including rejected calls. "
                   "Dispatches include deterministic work. Internal counts can be unknown after rejection.")
        with st.grid(4, min_column_width=155):
            for label, count in data["totals"].items():
                st.metric(label.title() + " tokens", "Missing" if count is None else count, border=True)
        with st.grid(3, min_column_width=175):
            for label, key in (("Model time", "model_ms"), ("Tool time", "tool_ms"), ("Total backend time", "latency")):
                st.metric(label, "Unknown" if data[key] is None else f"{data[key]:,.0f} ms")
        st.caption("Session totals exclude the synthetic demo. Model time covers provider attempts.")
        st.text("Last retrieval mode   " + (data["mode"] or "No search yet")
                + (" · Structured fallback" if data["fallback"] else ""))
        if not data["rates"]:
            st.caption("Estimate unavailable. Configure the three pricing settings in DEPLOYMENT.md.")
        elif data["estimate"] is None:
            st.caption("Estimate unavailable because provider usage is incomplete or inconsistent.")
        else:
            st.caption(f"Configured estimate USD {data['estimate']:.8f} · rates dated {data['rates'][0]}")
        st.caption("Actual billing unavailable. Missing fields stay missing. Residual = total − prompt − output. "
                   "Residual tokens are calculated separately from reported thinking.")
        if data["rows"]:
            st.dataframe([{"Request":n, **{k:str(v) if v is not None else "Missing" for k,v in r["reported"].items()},
                       "Residual":str(r["residual"]) if r["residual"] is not None else "—",
                       "Accounting":r["state"]} for n,r in enumerate(data["rows"],1)])
        if k.events:
            st.caption("Recent actions · last 10")
            st.dataframe([{"Action":e["action"],"Latency":f"{e['ms']:.0f} ms",
                       "Mode":e.get("mode") or "—","Error or fallback":e.get("provider_state") or e.get("error") or
                       ("Structured fallback" if e.get("fallback") else "—")} for e in k.events[-10:]])


def render():
    if "kitchen" not in st.session_state:
        st.session_state.kitchen = Kitchen()
    k = st.session_state.kitchen
    st.html(BANNER.replace("ARTWORK", b64encode(ART).decode("ascii")))
    snapshot = k.session.snapshot()
    pending = k.session.pending_update()
    views = ["Discover", "My Pantry", "Assistant", "My Profile", "Analytics", "YouTube Recipes"]
    if cloud():
        st.caption("Portfolio demo · Structured pantry ranking only. Semantic and hybrid search require local mode.")
    elif os.getenv("PANTRY_CHEF_DEMO") == "1":
        views.append("Substitution demo")
    st.session_state.setdefault("workspace", "Discover")
    active = st.segmented_control("Workspace", views, required=True,
                                  format_func=lambda name: "AI Chef" if name == "Assistant" else name,
                                  key="workspace", label_visibility="collapsed", width="stretch", wrap=True)
    st.caption("The sample cookbook has no confirmed allergen-absence evidence. Declared allergies exclude all sample recipes.")
    task = k.session.context_snapshot().task
    if task.get("ingredients"):
        st.text("Temporary ingredients · " + ", ".join(task["ingredients"]) + " · Confirmed pantry unchanged")
    if task.get("constraints") or task.get("no_cook") or task.get("cook_now"):
        st.caption("Temporary filters apply. Start a fresh task with “new task dinner” in AI Chef.")
        filters = dict(task.get("constraints", {}))
        filters.update({key:"Yes" for key in ("no_cook","cook_now") if task.get(key)})
        st.text("   ·   ".join(f"{key.replace('_', ' ').title()}   {value}" for key,value in filters.items()))
    if k.notice:
        getattr(st, k.notice[0])(k.notice[1])
    if pending:
        review(k, pending)
    elif active == "Discover":
        discover(k, snapshot)
    elif active == "My Pantry":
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
        st.subheader("AI Chef", anchor=False)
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
