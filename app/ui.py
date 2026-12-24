"""Streamlit presentation. Only static, application-owned markup is rendered."""
from base64 import b64encode
import os
import re

import streamlit as st

from app.kitchen import Kitchen
from app.ui_metrics import summarize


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
.stMainBlockContainer {max-width:1250px;padding-top:4.5rem}
.pc-cover {background:#204b38;border-radius:22px;padding:28px 32px;color:#fff9e6;
display:flex;align-items:center;justify-content:space-between;gap:10px}
.pc-cover strong {font:normal clamp(32px,4vw,54px)/1.12 Georgia,serif;letter-spacing:-1px}
.pc-cover small {display:block;color:#d6e7a4;letter-spacing:2.6px;font-weight:650;margin-bottom:10px}
.pc-cover img {width:24%;max-width:196px}
@media(max-width:640px){.pc-cover{padding:22px}.pc-cover img{display:none}}
</style>
<div class="pc-cover"><div><small>PANTRY CHEF &nbsp; / &nbsp; SAMPLE COOKBOOK</small>
<strong>What’s cooking?</strong><div style="margin-top:8px">Start with what you have. See what you need.</div></div>
<img alt="" src="data:image/svg+xml;base64,ARTWORK"></div>
"""


def reset():
    kitchen = st.session_state.get("kitchen")
    if kitchen is not None:
        kitchen.search_service.close()
    st.session_state.clear()


def act(k, action, *args):
    with st.spinner("Checking your kitchen…"):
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
    for i, item in enumerate(items):
        st.text(f"{i+1}. {item.name}   ·   {amount(item.quantity, item.unit)}")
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


def preferences(k, snapshot):
    p = snapshot.profile
    with st.expander("Profile & restrictions", icon=":material/tune:"):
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


def details(d):
    recipe = d.recipe
    with st.container(border=True):
        st.text(f"{recipe.id}   /   {recipe.source.source_name}")
        st.subheader(escape(recipe.name), anchor=False)
        if d.requested_servings and not recipe.servings:
            st.warning("Original yield unknown. Serving adjustments cannot be verified.")
        st.text(f"Original servings   {recipe.servings or 'unknown'}     ·     Requested   {d.requested_servings or 'original'}")
        st.text("Equipment   " + (", ".join(e.name for e in recipe.equipment) or "Not specified"))
        st.text("Declared allergens   " + (", ".join(recipe.allergens) or "None listed — absence unverified"))
        st.write("**Pantry check · requested yield**")
        st.dataframe([{"Ingredient":x.name, "Required":amount(x.required,x.unit),
                       "Available":amount(x.available,x.unit),
                       "Shortfall":amount(x.shortfall,x.unit) if x.shortfall is not None else "—",
                       "Status":x.status.title()} for x in d.requirements], hide_index=True)
        for x in d.requirements:
            if x.status != "available":
                st.text(f"{x.name} · {x.explanation}")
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
    if k.detail:
        details(k.detail)
    for offset in range(0, len(k.cards), 2):
        for col, (d, scores) in zip(st.columns(2), k.cards[offset:offset+2]):
            r = d.recipe
            with col.container(border=True):
                st.badge("Ready to cook" if d.fully_feasible else "Needs ingredients or checks",
                         color="green" if d.fully_feasible else "orange")
                st.subheader(escape(r.name), anchor=False)
                st.text(f"{r.id}   ·   {r.cuisine or r.source.source_name}")
                st.text("  ·  ".join([r.dietary_classification or "Diet unspecified",
                                      r.difficulty or "Skill unspecified",f"Serves {r.servings or '—'}"]))
                prep = r.prep_time_mins if r.prep_time_mins is not None else "—"
                cook = r.cook_time_mins if r.cook_time_mins is not None else "—"
                st.caption(f"Prep {prep} min   ·   Cook {cook} min")
                st.text(f"{len(d.missing)} missing   ·   {len(d.insufficient)} short   ·   {len(d.unknown)} unknown")
                if scores:
                    rank = scores.semantic if k.page.effective_mode == "semantic" else scores.hybrid
                    label = f"Quantity coverage {scores.quantity_coverage:.0%}  ·  Feasibility score {scores.feasibility:.2f}"
                    st.caption(label + (f"  ·  Rank score {rank:.2f}" if rank is not None else ""))
                if st.button("View recipe", key="view-"+d.reference_id, width="stretch", icon=":material/menu_book:"):
                    act(k, k.select, d.reference_id, d.internal_id)


def discover(k):
    with st.form("discover"):
        st.text_input("What sounds good?", placeholder="A quick lunch, lemon, something crispy…", key="query",
                      max_chars=2000)
        mode, ready, go = st.columns([1.2,1,1], vertical_alignment="bottom")
        ranking = mode.selectbox("Rank by", ["Hybrid", "Structured", "Semantic"], key="ranking")
        cook = ready.checkbox("Cook now", help="Only recipes with verified required quantities.")
        if go.form_submit_button("Find recipes", type="primary", width="stretch"):
            act(k, k.discover, st.session_state.query, ranking.lower(), cook)
    st.caption("Direct search uses no Gemini. Text ranks preferences. Set hard restrictions in your profile.")
    if k.page:
        st.caption(f"Requested {k.page.requested_mode}   /   Using {k.page.effective_mode}")
        if k.page.fallback_reason:
            st.info("Structured results because the query is empty." if k.page.fallback_reason == "empty_query"
                    else "Semantic search unavailable. Showing structured results.")
        if not k.cards:
            st.info(k.page.explanation if not k.page.candidates else "No results meet the temporary filters.")
    elif not k.cards:
        st.subheader("From pantry to plate", anchor=False)
        for col, title, hint in zip(st.columns(3),
                ("01  ·  Stock your pantry", "02  ·  Choose your filters", "03  ·  Check quantities"),
                ("Add items from the sidebar. Leave an unknown amount blank.",
                 "Confirm allergies and equipment first. Cook now requires full coverage.",
                 "Open a recipe to see available amounts and shortfalls at your serving size.")):
            with col.container(border=True):
                st.write(f"**{title}**")
                st.caption(hint)
    cards(k)


def conversation(k):
    enabled = st.toggle("Use Gemini for new messages", key="use_gemini",
                        help="May incur charges. Sends requests and relevant kitchen data to Google.")
    if enabled:
        st.warning("Messages and relevant pantry, profile and recipe data may be sent to Gemini. Charges may apply.")
    else:
        st.caption("Local only · structured fallback, verified details and missing ingredients. Use the sidebar for edits.")
    if not k.messages:
        st.subheader("Try asking", anchor=False)
        for col, prompt in zip(st.columns(3), ("Recommend dinner within 20 minutes",
                                               "Show the first recipe", "What am I missing?")):
            with col.container(border=True):
                st.text("“" + prompt + "”")
    for role, text in k.messages:
        with st.chat_message(role):
            st.text(text)
    prompt = st.chat_input("Ask about your kitchen…", max_chars=2000, key="chat-"+k.ticket)
    if prompt:
        act(k, k.ask, prompt, enabled)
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


def analytics(k):
    with st.expander("Session analytics", icon=":material/monitoring:"):
        data = summarize(k.events)
        a,b,c,d = st.columns(4)
        a.metric("Provider attempts", len(data["rows"]))
        b.metric("Native calls", data["native"])
        c.metric("Internal calls", data["internal"])
        d.metric("Total latency", f"{data['latency']/1000:.2f} s")
        st.caption("Main kitchen only. Latency sums backend actions, including end-to-end conversation turns.")
        for col, (label, count) in zip(st.columns(4), data["totals"].items()):
            col.metric(label.title() + " tokens", "Missing" if count is None else count)
        st.text("Last retrieval mode   " + (data["mode"] or "No search yet"))
        if data["estimate"] is None:
            st.caption("Estimated expenditure unavailable. No configured rates or insufficient usage data.")
        else:
            st.caption(f"Configured estimate USD {data['estimate']:.6f} · rates dated {data['rates'][0]}")
        st.caption("Actual billing unavailable. Missing fields stay missing. Residual = total − prompt − output. "
                   "A residual is a calculation, not a provider thinking count.")
        if data["rows"]:
            st.table([{"Request":n, **{k:str(v) if v is not None else "Missing" for k,v in r["reported"].items()},
                       "Residual":str(r["residual"]) if r["residual"] is not None else "—",
                       "Accounting":r["state"]} for n,r in enumerate(data["rows"],1)])
        if k.events:
            st.caption("Recent actions · last 10")
            st.table([{"Action":e["action"],"Latency":f"{e['ms']:.0f} ms",
                       "Mode":e.get("mode") or "—","Error or fallback":e.get("error") or
                       ("Structured fallback" if e.get("fallback") else "—")} for e in k.events[-10:]])


def render():
    if "kitchen" not in st.session_state:
        st.session_state.kitchen = Kitchen()
    k = st.session_state.kitchen
    st.html(BANNER.replace("ARTWORK", b64encode(ART).decode("ascii")))
    with st.sidebar:
        st.header("My kitchen")
        snapshot = k.session.snapshot()
        pending = k.session.pending_update()
        if not pending:
            pantry(k, snapshot)
            preferences(k, snapshot)
        st.divider()
        st.button("Reset session", on_click=reset, icon=":material/restart_alt:")
    st.caption("The sample cookbook has no confirmed allergen-absence evidence. Declared allergies exclude all sample recipes.")
    task = k.session.context_snapshot().task
    if task.get("constraints") or task.get("no_cook") or task.get("cook_now"):
        st.caption("Temporary filters apply. Start a fresh task with “new task dinner” in Assistant.")
        filters = dict(task.get("constraints", {}))
        filters.update({key:"Yes" for key in ("no_cook","cook_now") if task.get(key)})
        st.text("   ·   ".join(f"{key.replace('_', ' ').title()}   {value}" for key,value in filters.items()))
    if k.notice:
        getattr(st, k.notice[0])(k.notice[1])
    if pending:
        review(k, pending)
    else:
        views = ["Discover", "Assistant"]
        if os.getenv("PANTRY_CHEF_DEMO") == "1":
            views.append("Substitution demo")
        active = st.segmented_control("Workspace", views, default="Discover", required=True,
                                      key="workspace", label_visibility="collapsed", width="stretch")
        {"Discover": discover, "Assistant": conversation, "Substitution demo": experiment}[active](k)
    analytics(k)
