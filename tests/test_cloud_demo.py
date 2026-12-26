from collections import deque
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest
from streamlit.testing.v1 import AppTest

from app import config, demo, youtube
from app.kitchen import Kitchen
from app.recipe_images import illustration
from app.ui_services import ConversationPort
from app.agent import ModelError


@pytest.fixture(autouse=True)
def hosted(monkeypatch):
    monkeypatch.setenv("PANTRY_CHEF_CLOUD_DEMO", "1")
    monkeypatch.delenv("DEMO_ACCESS_CODE", raising=False)
    monkeypatch.setattr(config, "GEMINI_API_KEY", None)
    monkeypatch.setattr(config, "GEMINI_MODEL", youtube.MODEL)
    monkeypatch.setattr(config, "DB_USER", None)
    monkeypatch.setattr(config, "DB_PASSWORD", None)
    monkeypatch.setattr(demo, "_attempts", deque())
    monkeypatch.setattr("app.tools.import_sessions", lambda *a: pytest.fail("MySQL"))
    monkeypatch.setattr("app.ui_services.open_index", lambda *a: pytest.fail("Chroma"))


def test_snapshot(tmp_path, monkeypatch):
    from scripts.migrate_json_to_mysql import DIGEST
    rows = demo.Cookbook().list_stored_recipes(identity=DIGEST)
    assert len(rows) == 20
    assert len({r.recipe.id for r in rows}) == 20
    assert all(illustration(DIGEST, r.recipe.id)[0] for r in rows)
    assert sum(illustration(DIGEST, r.recipe.id)[1] for r in rows) == 17
    altered = tmp_path / "bad.json"
    altered.write_bytes(demo.SNAPSHOT.read_bytes()+b" ")
    monkeypatch.setattr(demo, "SNAPSHOT", altered)
    with pytest.raises(ValueError):
        demo.Cookbook()


def test_isolated_search():
    k = Kitchen()
    k.stock(None, dict(name="avocado", quantity=1, unit="count"))
    k.decide(k.session.pending_update(), True)
    k.discover("toast", "hybrid", False)
    assert k.page.effective_mode == "structured" and k.page.fallback_reason
    assert k.cards[0][0].external_id == "R019" and not k.search_service.index
    assert not Kitchen().session.snapshot().profile.pantry
    assert len(k.tools._registry) == 4


def start():
    app = AppTest.from_file("../streamlit_app.py", default_timeout=20).run()
    assert not app.exception
    return app


def click(app, title):
    next(b for b in app.button if b.label == title).click().run()
    assert not app.exception


def test_public():
    app = start()
    assert app.selectbox(key="ranking").options == ["Structured"]
    app.segmented_control[0].set_value("My Pantry").run()
    next(w for w in app.text_input if w.label == "Ingredient").set_value("avocado")
    click(app, "Review addition")
    click(app, "Confirm changes")
    app.segmented_control[0].set_value("Discover").run()
    click(app, "Find recipes")
    click(app, "View recipe")
    assert app.session_state["kitchen"].detail.external_id == "R019"
    app.segmented_control[0].set_value("Assistant").run()
    assert app.toggle[0].disabled
    app.chat_input[0].set_value("Show details for R019").run()
    assert not app.exception
    for view in ("My Profile", "Analytics", "YouTube Recipes"):
        app.segmented_control[0].set_value(view).run()
        assert not app.exception
    assert next(b for b in app.button if b.label == "Extract recipe").disabled
    click(app,"Reset session")
    assert not app.session_state["kitchen"].session.snapshot().profile.pantry
    assert not demo._attempts


def test_gate(monkeypatch):
    import asyncio
    monkeypatch.setenv("DEMO_ACCESS_CODE", "test-pass")
    a = demo.Access()
    assert not a.unlock("test-pass")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "synthetic")
    assert not a.unlock("wrong") and not a.reserve()
    assert not youtube.extract("https://youtu.be/abcdefghijk", a).attempted
    with pytest.raises(ModelError):
        asyncio.run(ConversationPort(True, a).generate(Mock(substitutions=False), timeout_seconds=1))
    assert a.unlock("test-pass")
    for kind, n in (("video",3),("chat",10)):
        assert all(a.submit(kind) for _ in range(n))
        assert not a.submit(kind)
    second = demo.Access()
    assert not second.allowed() and second.unlock("test-pass")
    with ThreadPoolExecutor(8) as workers:
        assert sum(workers.map(lambda x: x.reserve(), [a,second]*40)) == 50
    now = demo.monotonic()
    monkeypatch.setattr(demo, "monotonic", lambda: now+86401)
    assert second.reserve()


def test_unlock_reset(monkeypatch):
    monkeypatch.setenv("DEMO_ACCESS_CODE", "test-pass")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "synthetic")
    app = start()
    app.segmented_control[0].set_value("YouTube Recipes").run()
    app.text_input[0].set_value("test-pass")
    click(app, "Unlock Gemini")
    access = app.session_state["kitchen"].access
    assert access.allowed() and access.submit("video")
    assert not start().session_state["kitchen"].access.allowed()
    click(app, "Reset session")
    new = app.session_state["kitchen"].access
    assert not new.allowed() and new.counts["video"] == 1

def test_failed_video_attempts_count(monkeypatch):
    import httpx
    monkeypatch.setenv("DEMO_ACCESS_CODE", "test-pass")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "synthetic")
    send = Mock(side_effect=httpx.ReadTimeout("simulated"))
    monkeypatch.setattr(httpx.Client, "send", send)
    access = demo.Access()
    assert access.unlock("test-pass")
    outcomes = [youtube.extract("https://youtu.be/abcdefghijk", access).status for _ in range(4)]
    assert outcomes == ["timeout"]*3 + ["limit"]
    assert send.call_count == len(demo._attempts) == 3
    demo._attempts.extend([demo.monotonic()]*47)
    other = demo.Access()
    assert other.unlock("test-pass")
    assert youtube.extract("https://youtu.be/abcdefghijk", other).status == "limit"
    assert send.call_count == 3

def test_conversation_recovery_and_temporary_stock():
    k = Kitchen()
    original = k.session.snapshot()
    k.ask("Maybe?")
    assert k.session.context_snapshot().task["unresolved"]
    k.ask("I have paneer, onion, tomato, rice and turmeric. What can I cook within 30 minutes?")
    assert k.cards and k.events[-1]["provider_state"] == "disabled"
    assert k.events[-1]["attempts"] == 0 and k.search_service.mode == "structured"
    assert k.session.context_snapshot().task["constraints"]["max_cooking_time_mins"] == 30
    k.ask("Recommend a vegetarian dinner within 30 minutes.")
    assert k.cards
    k.ask("Show me the recipe for Paneer Bhurji.")
    assert k.detail.recipe.name == "Paneer Bhurji" and k.detail.unknown
    assert k.session.snapshot() == original and not k.session.pending_update()
    assert not Kitchen().session.context_snapshot().task
    k.ask("new task dinner")
    assert not k.cards and "ingredients" not in k.session.context_snapshot().task


def test_selected_followups_and_scaling():
    k = Kitchen()
    for item in [dict(name="paneer", quantity=1, unit="g"), dict(name="onion", quantity=1, unit="ml")]:
        k.stock(None, item)
        k.decide(k.session.pending_update(), True)
    k.discover("", "structured", False)
    d = next(d for d,_ in k.cards if d.recipe.name == "Paneer Bhurji")
    k.select(d.reference_id, d.internal_id)
    for msg in ("What ingredients am I missing for Paneer Bhurji?",
                "Show me the complete recipe for Paneer Bhurji with cooking instructions.",
                "What ingredients am I missing?", "How do I prepare this?", "Show me the complete recipe for Paneer Bhurji."):
        k.ask(msg, enabled=True)
        assert k.detail == d and k.events[-1]["action"] == "get_recipe_details"
    assert d.unknown and d.insufficient and d.missing
    k.ask("Can I make this for four people?")
    assert k.detail.requested_servings == 4 and k.session.snapshot().profile.servings is None
    assert k.detail.insufficient[0].required == d.insufficient[0].required * 4 / d.recipe.servings
    k.ask("Show me the second recipe.")
    assert k.detail == k.cards[1][0]
    k.ask("Show me R999")
    assert "outside" in k.messages[-1][1] and not demo._attempts


def test_clarification_and_restrictions():
    k = Kitchen()
    k.ask("help")
    k.ask("Recommend a vegetarian dinner within 30 minutes.")
    assert not k.session.context_snapshot().task.get("unresolved")
    k.ask("I have paneer and no peanuts. What can I cook?")
    assert not k.cards and "ingredients" not in k.session.context_snapshot().task
    k = Kitchen()
    k.propose({"allergies":["milk"]})
    k.decide(k.session.pending_update(), True)
    k.ask("I have paneer, onion and tomato. What can I cook?")
    assert not k.cards and k.session.snapshot().profile.allergies == ["milk"]


def test_navigation_and_history(monkeypatch):
    monkeypatch.setenv("DEMO_ACCESS_CODE", "test-pass")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "synthetic")
    app = start()
    k = app.session_state["kitchen"]
    assert k.access.unlock("test-pass")

    def nav(view):
        app.segmented_control[0].set_value(view).run()
        assert not app.exception

    nav("Assistant")
    app.toggle[0].set_value(True).run()
    nav("My Pantry")
    next(x for x in app.text_input if x.label == "Ingredient").set_value("paneer")
    click(app, "Review addition")
    click(app, "Confirm changes")
    nav("Assistant")
    assert app.toggle[0].value and k.access.allowed()
    app.toggle[0].set_value(False).run()
    nav("Analytics")
    nav("Assistant")
    assert not app.toggle[0].value
    for text in ("Recommend dinner", "How do I prepare this?", "Recommend lunch"):
        app.chat_input[0].set_value(text).run()
        assert not app.exception and k.cards
    assert len(k.history) == 3 and len(app.expander) >= 2
    n = len(k.events)
    app.run()
    assert len(k.events) == n and len(k.messages) == 6 and not demo._attempts
    k.propose({"servings":4})
    app.run()
    click(app,"Confirm changes")
    assert not k.cards and any("pantry or profile changed" in w.value for w in app.caption)
    assert not any(b.label == "View recipe" for b in app.button)
    click(app, "Reset session")
    assert not app.session_state["kitchen"].history


def test_cost_803(monkeypatch):
    from app.agent import TokenUsage
    from app.ui_metrics import estimate_cost, reconcile, rates
    monkeypatch.setenv("PANTRY_RATE_DATE","2026-12-26")
    monkeypatch.setenv("PANTRY_INPUT_PER_MILLION","0.75")
    monkeypatch.setenv("PANTRY_GENERATED_PER_MILLION","3.75")
    for output, thinking in [(39,141),(180,141),(39,None)]:
        row = reconcile(TokenUsage(623,output,thinking,803))
        assert row["generated"] == 180
        assert estimate_cost([row],rates()) == pytest.approx(.00114225)
    assert estimate_cost([reconcile(TokenUsage())],rates()) is None

def test_temporary_recommendation_one_native_request(monkeypatch):
    from app.agent import ModelReply, TokenUsage
    from app.ui_metrics import summarize
    from test_agent import Script, SEARCH

    monkeypatch.setenv("DEMO_ACCESS_CODE", "test-pass")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "synthetic")
    k = Kitchen()
    assert k.access.unlock("test-pass")
    before = k.session.snapshot()
    model = Script(ModelReply(calls=(SEARCH,), usage=TokenUsage(642,34,114,790)))
    k.ask("I have paneer, onion, tomato, rice and turmeric. What can I cook within 30 minutes?",
          enabled=True, model=model)
    assert len(model.requests) == 1 and model.requests[0][0].allowed_tools == ("search_recipes",)
    assert k.cards and k.search_service.mode == "structured"
    assert all(d.recipe.prep_time_mins + d.recipe.cook_time_mins <= 30 for d,_ in k.cards)
    audit = summarize(k.events)
    assert audit["attempts"] == audit["native"] == 1
    assert audit["internal"] == len(k.cards) and audit["dispatched"] == len(k.cards)+1
    assert audit["totals"] == dict(prompt=642,output=34,thinking=114,total=790)
    k.ask("What ingredients am I missing for Paneer Bhurji?", enabled=True, model=model)
    assert k.detail.recipe.name == "Paneer Bhurji" and k.detail.unknown
    assert k.session.snapshot() == before and not k.session.pending_update()
    assert len(model.requests) == k.access.counts["chat"] == 1


def test_conversation_panels_and_context():
    app = start()
    app.segmented_control[0].set_value("Assistant").run()
    k = app.session_state["kitchen"]

    def ask(prompt):
        app.chat_input[0].set_value(prompt).run()
        assert not app.exception
        return [t.value for t in app.text]

    ask("I have paneer, onion, tomato, rice and turmeric. What can I cook within 30 minutes?")
    assert len(k.cards) == 3
    before = len(k.events)
    click(app, "View recipe")
    first = k.detail.reference_id
    assert app.session_state["open_recipe"] == ("chat-1", first)
    click(app, "View recipe")
    assert k.detail.reference_id != first
    assert sum(b.label == "Hide recipe" for b in app.button) == 1
    click(app, "Hide recipe")
    assert app.session_state["open_recipe"] is None
    assert len(k.events) == before
    click(app, "View recipe")
    assert "Pantry check" in ask("What ingredients am I missing for Paneer Bhurji?")
    assert app.session_state["open_recipe"] is None
    assert [x.label for x in app.expander].count("Previous recommendations (3 recipes)") == 1
    assert not any(b.label == "View recipe" for b in app.button)
    answer = ask("How do I prepare this?")
    assert "Cooking instructions" in answer and any(x.startswith("1.  Heat oil") for x in answer)
    assert not any("shortfalls below" in x for x in answer)
    assert "Complete recipe" in ask("Show me the complete recipe")
    assert "Required quantities for 4 servings" in ask("Can I make this for four people?")
    assert not k.session.snapshot().profile.servings
    app.segmented_control[0].set_value("Discover").run()
    click(app, "Find recipes")
    app.segmented_control[0].set_value("Assistant").run()
    assert k.cards and sum(b.label == "View recipe" for b in app.button) == len(k.cards)
    assert not demo._attempts


def test_labels_and_comparisons():
    from app.ui_format import count, human, label, preference
    from app.ui_recipes import table_row
    from app.schemas import UserProfile
    assert human(["vegetarian", "vegan"]) == "Vegetarian, Vegan"
    assert preference("max_cooking_time_mins", 30) == "Up to 30 min"
    assert count(1, "video request") == "1 video request"
    assert "_" not in label("deterministic_fallback")
    recipe = youtube.Draft(title="Salad", cuisine=None, servings=2, prep_time_mins=10,
                           cook_time_mins=0, difficulty=None, dietary_classification=None,
                           allergens=[], equipment=[], steps=["Mix."], uncertainties=[],
                           ingredients=[dict(name=n, quantity=q, unit=u) for n,q,u in [
                               ("paneer",250,"g"), ("oil",15,"ml"), ("tomato",4,"count"),
                               ("salt",None,"to taste"), ("onions",2,"medium sized")]])
    profile = UserProfile(pantry=[dict(name=n, quantity=q, unit=u) for n,q,u in [
        ("paneer",200,"g"), ("oil",30,"ml"), ("tomato",20,"g"), ("salt",5,"g")]])
    lines, _ = recipe.compare("https://www.youtube.com/watch?v=abcdefghijk", profile)
    assert {table_row(line)[-1] for line in lines} == {
        "Available", "Missing", "Check quantity", "Incompatible units", "50 g short"}


def test_video_session_accounting(monkeypatch):
    from app.agent import TokenUsage
    monkeypatch.setenv("PANTRY_RATE_DATE", "2026-01-01")
    monkeypatch.setenv("PANTRY_INPUT_PER_MILLION", "0.75")
    monkeypatch.setenv("PANTRY_GENERATED_PER_MILLION", "3.75")
    app = start()
    k = app.session_state["kitchen"]
    k.video_events.append(("partial", 120, TokenUsage(623,39,None,803)))
    app.segmented_control[0].set_value("Analytics").run()

    def metrics():
        assert not app.exception
        return {m.label:m.value for m in app.metric}

    assert metrics()["Combined estimate"] == "$0.00114225"
    assert metrics()["Thinking tokens"] == "Unknown"
    k.video_events.append(("timeout", 500, TokenUsage()))
    app.run()
    assert metrics()["Provider attempts"] == "2"
    assert metrics()["Total tokens"] == "Unknown"
    assert metrics()["Combined estimate"] == "Unavailable"
