"""Read-only presentation of current and historical recipe evidence."""
from base64 import b64encode
from html import escape

import streamlit as st

from app.recipe_images import illustration
from app.session import SessionError
from app.ui_format import amount, availability, count, human, join, timing, title


def photo(k, d, width="stretch"):
    data, specific = illustration(k.session.source_identity, d.external_id)
    if data:
        name = d.recipe.name if specific else "Neutral placeholder"
        st.image(data, width=width, alt=f"{name} · AI-generated illustration")


def table_row(line):
    unknown = line.required is None
    required = "Check amount" if unknown else amount(line.required, line.unit)
    available = amount(line.available, line.unit) if line.available is not None else "—"
    if line.status == "available":
        status = "Available"
    elif line.status == "insufficient":
        status = amount(line.shortfall, line.unit) + " short"
    elif line.status == "missing":
        status = "Missing"
    elif "incompatible" in line.explanation.lower():
        status = "Incompatible units"
    else:
        status = "Check quantity"
    stock = getattr(line, "pantry", [])
    if line.available is None and stock:
        available = " + ".join(amount(x.quantity, x.unit) for x in stock)
    size = join(*(x.size for x in getattr(line, "requirements", []) if x.size))
    return (join(title(line.name), size), required, available, status)


def comparison(lines, *, scroll=False):
    if not lines:
        st.caption("No ingredient quantities to compare.")
        return
    rows = []
    for line in lines:
        name, required, available, status = map(escape, table_row(line))
        rows.append(f'<tr><th scope="row">{name}</th><td>{required}</td><td>{available}</td>'
                    f'<td><span class="pc-{line.status}">{status}</span></td></tr>')
    st.html(f'<div class="pc-table {"pc-scroll" if scroll else ""}" tabindex="0">'
            '<table aria-label="Ingredient comparison"><thead><tr><th>Ingredient</th><th>Required</th>'
            '<th>Available</th><th>Status</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table></div>")


def method(steps):
    if not steps:
        st.info("No reliable steps recorded.")
    for n, step in enumerate(steps, 1):
        number = getattr(step, "step_number", n)
        st.text(f"{number}.  {getattr(step, 'instruction', step)}")


def ingredients(d):
    st.markdown("**Original ingredients**")
    for i in d.recipe.ingredients:
        st.text(join(title(i.name), amount(i.quantity,i.unit), i.size, i.preparation,
                     "Optional" if i.optional else None))


def heading(k, d, image=True):
    r = d.recipe
    with st.container(horizontal=True, vertical_alignment="center"):
        if image:
            photo(k, d, 148)
        with st.container(gap="xsmall"):
            st.subheader(r.name, anchor=False)
            yield_text = f"Serves {r.servings}" if r.servings else "Yield unknown"
            if d.requested_servings and d.requested_servings != r.servings:
                yield_text += f" · Requested {d.requested_servings}"
            st.text(join(yield_text, timing(r), r.cuisine, r.dietary_classification, r.difficulty))
            st.caption(join(r.id, r.source.source_name))
    st.text(join("Equipment", human([e.name for e in r.equipment]) if r.equipment else "Unspecified"))
    st.text(join("Declared allergens", human(r.allergens) if r.allergens else "None listed · absence unverified"))
    for check in d.constraints:
        if check.status in {"conflict", "unknown"}:
            st.text(join(title(check.name), check.reason))
    if d.requested_servings and not r.servings:
        st.warning("Original yield unknown. Serving adjustments cannot be verified.")


def details(k, d, key, *, image=True):
    with st.container(key=key, gap="small"):
        heading(k, d, image)
        with st.grid(2, min_column_width=320, gap="medium"):
            with st.container(gap="xsmall"):
                ingredients(d)
            with st.container(gap="xsmall"):
                st.markdown("**Method · original batch**")
                method(d.recipe.steps)
        with st.expander("Pantry comparison · " + availability(d), key="check-"+key):
            comparison(d.requirements)


def focused(k, d, kind, key):
    if kind == "recipe":
        details(k, d, key, image=False)
        return
    st.subheader(d.recipe.name, anchor=False)
    if kind == "method":
        r = d.recipe
        st.caption(join(f"Serves {r.servings}" if r.servings else "Yield unknown", timing(r), "Original batch"))
        method(r.steps)
        with st.expander("Ingredients and pantry comparison", key=key):
            ingredients(d)
            comparison(d.requirements)
        return
    if kind == "servings":
        st.text(f"Required quantities for {count(d.requested_servings, 'serving')}")
        st.caption("Only compatible quantities scale. Check seasoning, cooking time and equipment separately.")
        if not d.recipe.servings:
            st.warning("The original yield is missing, so quantities cannot be scaled.")
        comparison(d.requirements)
    else:
        if d.requested_servings:
            st.caption("Checking " + count(d.requested_servings, "serving"))
        if d.fully_feasible:
            st.success("You have enough of all required ingredients.")
        for status, name in (("missing","Missing ingredients"), ("insufficient","Not enough"),
                             ("unknown","Check quantity or unit")):
            lines = [x for x in d.requirements if x.status == status]
            if lines:
                st.markdown(f"**{name}**")
                comparison(lines)
                if status == "unknown":
                    for x in lines:
                        st.text(join(title(x.name), x.explanation))
    with st.expander("Full recipe", key=key):
        details(k, d, key+"-full", image=False)


def toggle(k, ref, scope):
    #Closing a panel retains the conversational selection. Never reuse an expired reference.
    if st.session_state.get("open_recipe") == (scope,ref):
        st.session_state.open_recipe = None
        return
    if k.session.pending_update():
        return
    for d, _ in k.cards:
        if d.reference_id == ref:
            try:
                k.session.resolve_reference(ref, d.internal_id)
            except SessionError:
                break
            k.detail = d
            st.session_state.open_recipe = (scope,ref)
            return
    k.notice = ("warning","This selection expired. Find recipes again.")


def action(k, d, scope, opened, *, stretch=False):
    st.button("Hide recipe" if opened else "View recipe", type="primary" if opened else "secondary",
              key=f"view-{scope}-{d.reference_id}", width="stretch" if stretch else "content",
              on_click=toggle, args=(k,d.reference_id,scope))


def compact_row(k, d, scope, opened=False, historical=False, alternative=False):
    data, specific = illustration(k.session.source_identity,d.external_id)
    image = ""
    if data:
        src = b64encode(data).decode("ascii")
        alt = "AI illustration" if specific else "Placeholder"
        image = f'<img alt="{alt}" src="data:image/webp;base64,{src}">'
    r = d.recipe
    meta = join("Alternative" if alternative else None, r.id, timing(r),
                human(r.dietary_classification) if r.dietary_classification else None)
    with st.container(horizontal=True, vertical_alignment="center", gap="small",
                      key=f"option-{scope}-{d.reference_id}" if not historical else None):
        with st.container():
            st.html(f'<div class="pc-row {"pc-selected" if opened else ""}">{image}<div>'
                    f'<strong>{escape(r.name)}</strong><br>{escape(meta)}<br>'
                    f'<b>{escape(availability(d))}</b></div></div>')
        if not historical:
            action(k, d, scope, opened)


def cards(k, scope="discover"):
    if not k.cards:
        return
    opened = st.session_state.get("open_recipe")
    selected = None
    if scope == "discover":
        with st.grid(3, min_column_width=310, gap="medium", key="recipes"):
            for d, scores in k.cards:
                r = d.recipe
                active = opened == (scope, d.reference_id)
                if active:
                    selected = d
                with st.container(border=True, gap="small", height="stretch",
                                  vertical_alignment="distribute", key=("selected" if active else "card")+d.reference_id):
                    with st.container(gap="xsmall"):
                        photo(k,d)
                        st.caption(join(r.id, timing(r), r.cuisine))
                        st.subheader(r.name, anchor=False)
                        st.text(join(title(r.dietary_classification) if r.dietary_classification else None,
                                     title(r.difficulty) if r.difficulty else None,
                                     f"Serves {d.requested_servings or r.servings}" if d.requested_servings or r.servings else None))
                        st.badge(availability(d), color="green" if d.fully_feasible else "orange")
                        if scores:
                            rank = scores.semantic if k.page.effective_mode == "semantic" else scores.hybrid
                            st.progress(float(scores.quantity_coverage))
                            st.caption(join(f"{scores.quantity_coverage:.0%} covered", f"Pantry fit {scores.feasibility:.2f}",
                                            f"Rank {rank:.2f}" if rank is not None else None))
                    action(k,d,scope,active,stretch=True)
    else:
        with st.container(gap="xsmall"):
            for index, (d, _) in enumerate(k.cards):
                active = opened == (scope, d.reference_id)
                if active:
                    selected = d
                compact_row(k, d, scope, active, alternative=index > 0)
    st.caption("AI illustrations for presentation only. Check ingredients and allergens in the recipe.")
    if selected:
        details(k,selected,"detail-"+scope)
        st.button("Close recipe", key="close-"+scope, on_click=toggle, args=(k,selected.reference_id,scope))
