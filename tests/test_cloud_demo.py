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
