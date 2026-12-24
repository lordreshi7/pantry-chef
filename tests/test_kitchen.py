import pytest
from streamlit.testing.v1 import AppTest

from app.agent import TokenUsage, ModelError
from app.kitchen import Kitchen
from app.session import SessionError
from app.ui_metrics import reconcile, summarize
from test_agent import make_tools


def test_startup_and_rerun(monkeypatch):
    from app.tools import ToolDispatcher
    monkeypatch.setattr(ToolDispatcher, "dispatch", lambda *a: (_ for _ in ()).throw(AssertionError()))
    app = AppTest.from_file("../streamlit_app.py", default_timeout=15).run()
    assert not app.exception
    first = app.session_state["kitchen"]
    app.run()
    assert first is app.session_state["kitchen"] and not first.events
    assert not app.exception


def test_isolated_sessions_and_consumed_ticket():
    a, b = Kitchen(), Kitchen()
    ticket = a.ticket
    for _ in range(2):
        a.submit(ticket, a.messages.append, ("user","once"))
    assert len(a.messages) == 1 and not b.messages
    assert a.session is not b.session

def test_review_edit_reject_and_delete():
    k = Kitchen()
    item = dict(name="rice", quantity=2., unit="g")
    k.stock(None, item)
    assert k.session.snapshot().profile.pantry is None
    k.decide(k.session.pending_update(), True)
    k.stock(0, dict(item, quantity=3.))
    k.decide(k.session.pending_update(), False)
    assert k.session.snapshot().profile.pantry[0].quantity == 2
    k.stock(0, None)
    k.decide(k.session.pending_update(), True)
    assert k.session.snapshot().profile.pantry == []
    with pytest.raises(SessionError):
        k.stock(None, dict(item, name=" "))


def test_search_and_authority():
    tools, repo = make_tools()
    k = Kitchen(tools)
    k.discover("", "hybrid", False)
    assert k.page.effective_mode == "structured" and k.page.fallback_reason == "empty_query"
    d = k.cards[0][0]
    k.select(d.reference_id, d.internal_id)
    assert k.detail.recipe == repo.get_stored_by_source.return_value.recipe
    with pytest.raises(SessionError):
        k.select("f"*32,1)
    tools.dispatch("search_recipes", {"mode":"structured"})
    with pytest.raises(SessionError):
        k.select(d.reference_id, 1)
    k.propose({"allergies":["milk"], "available_equipment":[]})
    k.decide(k.session.pending_update(), True)
    k.discover("", "structured", False)
    assert not k.cards and k.page.outcome == "hard_exclusions"
    assert all(e["internal"] == 1 for e in k.events)


def test_app_proposal_and_reset():
    app = AppTest.from_file("../streamlit_app.py", default_timeout=15).run()
    next(w for w in app.text_input if w.label == "Ingredient").set_value("rice")
    next(b for b in app.button if b.label == "Review addition").click().run()
    assert not app.exception and app.session_state["kitchen"].session.pending_update()
    next(b for b in app.button if b.label == "Confirm changes").click().run()
    assert app.session_state["kitchen"].session.snapshot().profile.pantry[0].name == "rice"
    next(b for b in app.button if b.label == "Reset session").click().run()
    assert app.session_state["kitchen"].session.snapshot().profile.pantry is None


def test_conversation_no_duplicate_and_local_selection():
    from test_agent import SEARCH, calls, Script, choose
    k = Kitchen(make_tools()[0])
    model = Script(calls(SEARCH), choose)
    old = k.ticket
    for _ in range(2):
        k.submit(old, k.ask, "rice", True, model)
    assert len(model.requests) == 2 and len(k.messages) == 2
    k.ask("What am I missing?", model=model)
    assert k.detail.external_id == "R001" and len(model.requests) == 2
    k.ask("Show the first recipe", model=model)
    assert len(model.requests) == 2


def test_no_provider_and_pending_agent():
    from test_agent import ADD, calls, Script
    k = Kitchen(make_tools()[0])
    k.ask("dinner")
    assert k.cards and k.events[-1]["attempts"] == 0
    k.ask("add a milk allergy", model=Script(calls(ADD)))
    assert k.session.pending_update() and not k.session.snapshot().profile.allergies
    k.decide(k.session.pending_update(), True)
    assert not k.cards and k.session.snapshot().profile.allergies == ["milk"]


@pytest.mark.parametrize("accept", [False, True])
def test_isolated_demo(accept):
    k = Kitchen()
    assert not k.tools.offline_substitutions
    before = k.session.snapshot()
    k.start_demo()
    assert k.demo.session is not k.session and k.demo.session.pending_variation()
    k.demo.decide(accept)
    assert bool(k.demo.tools.accepted_variation()) == accept
    assert k.session.snapshot() == before and not k.session.pending_variation()


def test_demo_disabled_and_chat_rerun(monkeypatch):
    monkeypatch.delenv("PANTRY_CHEF_DEMO", raising=False)
    app = AppTest.from_file("../streamlit_app.py", default_timeout=15).run()
    assert "Substitution demo" not in app.segmented_control[0].options
    app.segmented_control[0].set_value("Assistant").run()
    assert not app.exception
    app.chat_input[0].set_value("show my profile").run()
    k = app.session_state["kitchen"]
    assert not app.exception and k.events[-1]["attempts"] == 0
    app.run()
    assert len(k.messages) == 2 and len(k.events) == 1


def test_missing_thinking_and_cost(monkeypatch):
    raw = TokenUsage(621, 32, None, 653)
    audit = reconcile(raw)
    assert audit["reported"]["thinking"] is None and audit["residual"] == 0
    assert audit["missing"] == ["thinking"] and audit["state"] == "incomplete"
    from app.agent import RequestSize, TurnMetrics
    entry = RequestSize(serialized_bytes=100, estimated_input_tokens=38, reserved_output_tokens=1024,
                        provider_format=True,history_included=False,usage=raw,native_calls=1)
    events = [dict(ms=22, metrics=TurnMetrics(requests=[entry],tool_calls=2), attempts=1)]
    monkeypatch.delenv("PANTRY_RATE_DATE", raising=False)
    summary = summarize(events)
    assert summary["estimate"] is None and summary["totals"]["thinking"] is None
    assert summary["internal"] == summary["native"] == 1
    monkeypatch.setenv("PANTRY_RATE_DATE","2020-01-01")
    monkeypatch.setenv("PANTRY_INPUT_PER_MILLION","1")
    monkeypatch.setenv("PANTRY_GENERATED_PER_MILLION","2")
    assert summarize(events)["estimate"] == pytest.approx((621+64)/1e6)


@pytest.mark.parametrize("usage,status,residual", [
    (TokenUsage(10,5,3,18),"reported",3), (TokenUsage(10,5,3,15),"reported",0),
    (TokenUsage(10,5,None,18),"incomplete",3), (TokenUsage(10,5,None,None),"incomplete",None),
    (TokenUsage(10,5,3,16),"inconsistent",None), (TokenUsage(10,5,None,14),"inconsistent",None)])
def test_reconciliation(usage,status,residual):
    result = reconcile(usage)
    assert result["state"] == status and result["residual"] == residual


def test_failure_rendering_and_reset():
    app = AppTest.from_file("../streamlit_app.py",default_timeout=15).run()
    tools, repo = make_tools()
    from sqlalchemy.exc import SQLAlchemyError
    repo.list_stored_recipes.side_effect = SQLAlchemyError("fake_sensitive")
    app.session_state["kitchen"] = Kitchen(tools)
    next(b for b in app.button if b.label == "Find recipes").click().run()
    assert not app.exception and "MySQL" in app.error[0].value and "fake_sensitive" not in app.error[0].value
    repo.list_stored_recipes.side_effect = None
    repo.list_stored_recipes.return_value = []
    next(b for b in app.button if b.label == "Find recipes").click().run()
    assert not app.exception and "No records" in app.info[0].value


def test_missing_model_local_fallback():
    from test_agent import Script
    k = Kitchen(make_tools()[0])
    k.ask("rice", model=Script(ModelError(True)))
    assert k.events[-1]["error"] == "deterministic_fallback"
    assert "Model unavailable" in k.messages[-1][1]


def test_profile_no_equipment_and_pending_reset():
    app = AppTest.from_file("../streamlit_app.py",default_timeout=15).run()
    next(x for x in app.checkbox if x.label == "Specify available equipment").check()
    next(b for b in app.button if b.label == "Review profile").click().run()
    assert not app.exception
    proposal = app.session_state["kitchen"].session.pending_update()
    assert proposal.proposed_profile.available_equipment == []
    next(b for b in app.button if b.label == "Reset session").click().run()
    session = app.session_state["kitchen"].session
    assert not session.pending_update()
    with pytest.raises(SessionError):
        session.confirm_update(proposal.proposal_id, 0)


def test_card_render_and_details():
    app = AppTest.from_file("../streamlit_app.py",default_timeout=15).run()
    k = Kitchen(make_tools()[0])
    app.session_state["kitchen"] = k
    next(b for b in app.button if b.label == "Find recipes").click().run()
    assert not app.exception
    next(b for b in app.button if b.label == "View recipe").click().run()
    assert not app.exception and any("Mix rice." in t.value for t in app.text)
    assert all(e.get("attempts",0)==0 for e in k.events)


def test_optional_index_is_lazy_and_uses_disposable_copy(tmp_path, monkeypatch):
    from app import ui_services
    from app.tools import ToolDispatcher
    from contextlib import nullcontext
    from app.session import ChefSession
    from scripts.migrate_json_to_mysql import DIGEST
    tools, repo = make_tools()
    service = ui_services.LocalSearch()
    seen = []

    def unavailable(source, *, path):
        assert path != tmp_path and source == DIGEST
        seen.append(path)
        (path / "chroma.sqlite3").write_bytes(b"temporary")
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(ui_services, "ROOT", tmp_path)
    monkeypatch.setattr(ui_services, "open_index", unavailable)
    marker = tmp_path / "chroma.sqlite3"
    marker.write_bytes(b"original")
    session = ChefSession(DIGEST, tools.session.snapshot().profile)
    k = Kitchen(ToolDispatcher(session, lambda: nullcontext(repo), service.rank))
    k.discover("rice", "structured", False)
    assert not seen
    k.discover("rice", "semantic", False)
    assert len(seen) == 1 and marker.read_bytes() == b"original"
    assert k.page.effective_mode == "structured" and k.page.fallback_reason == "semantic_unavailable"


def test_serving_adjustments_and_cook_now():
    k = Kitchen(make_tools()[0])
    k.propose({"servings":4})
    k.decide(k.session.pending_update(), True)
    k.tools.dispatch("get_profile", {})
    k.discover("", "structured", False)
    assert k.cards[0][0].requested_servings == 4
    assert not k.cards[0][0].fully_feasible
    k.discover("", "structured", True)
    assert not k.cards


def test_provider_error_hidden_in_assistant(monkeypatch):
    from app import config
    from google import genai
    from unittest.mock import Mock, AsyncMock
    client = Mock()
    client.aio.models.generate_content = AsyncMock(side_effect=ConnectionError("fake_sensitive"))
    client.aio.aclose = AsyncMock()
    monkeypatch.setattr(config, "GEMINI_API_KEY", "synthetic")
    monkeypatch.setattr(config, "GEMINI_MODEL", "gemini-3.8-flash")
    monkeypatch.setattr(genai, "Client", Mock(return_value=client))
    k = Kitchen(make_tools()[0])
    k.ask("rice", enabled=True)
    assert client.aio.models.generate_content.await_count == 1
    assert "Model unavailable" in k.messages[-1][1] and "fake_sensitive" not in str(k.messages)
    assert summarize(k.events)["rows"][0]["state"] == "incomplete"


def test_temporary_time_crosses_into_direct_search():
    k = Kitchen(make_tools()[0])
    k.ask("dinner within 3 minutes")
    k.discover("", "structured", False)
    assert not k.cards and k.page.outcome == "hard_exclusions"
