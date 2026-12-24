"""Synthetic adapter diagnostics. No historical task, provider, index or database."""

import asyncio
from contextlib import nullcontext
import json
from unittest.mock import AsyncMock, Mock

from google.genai import types
import pytest

from app.agent import ChefAgent, ModelReply
from app.gemini_adapter import GeminiAdapter, _decode
from app.schemas import StoredRecipe, UserProfile
from app.session import ChefSession
from app.tools import ToolDispatcher


REF = {"reference_id": "a" * 32, "internal_id": 73}
SELECT = json.dumps({"intent": "select", "reference_ids": [REF["reference_id"]]})


def response(*parts, reason="STOP"):
    return types.GenerateContentResponse(candidates=[types.Candidate(
        finish_reason=reason, content=types.Content(role="model", parts=list(parts)))])


def call(name, **args):
    return types.Part(function_call=types.FunctionCall(id="synthetic", name=name, args=args))


def text(value):
    return types.Part(text=value)


def simulate(*replies):
    book = Mock()
    book.get_stored_by_source.return_value = StoredRecipe(
        internal_id=73, allergen_absence_confirmed=False, recipe={
            "id": "D073", "name": "Diagnostic Pear", "servings": 1,
            "source": {"source_type": "pdf", "source_name": "Diagnostic"},
            "ingredients": [{"name": "pear", "quantity": 1, "unit": "count"}],
            "steps": [{"step_number": 1, "instruction": "Slice pear."}]})
    profile = UserProfile(pantry=[{"name": "pear", "quantity": 1, "unit": "count"}])
    session = ChefSession("diagnostic", profile)
    session._publish(1, 0, profile, {REF["reference_id"]: (73, "D073")})
    session._task["selected"] = REF.copy()
    before = session.context_snapshot()
    tools = ToolDispatcher(session, lambda: nullcontext(book))
    client = Mock()
    api = client.aio.models.generate_content = AsyncMock(side_effect=replies)
    adapter = GeminiAdapter(client, "synthetic")
    result = asyncio.run(ChefAgent(adapter, tools, historical_protocol=True).run_turn("Show details"))
    assert api.await_count == len(replies)
    assert before == session.context_snapshot()
    assert not book.list_stored_recipes.called
    return result


DETAIL = response(call("get_recipe_details", **REF))
SEARCH = response(call("search_recipes", query="pear"))
EMPTY = types.GenerateContentResponse()
MISSING = types.GenerateContentResponse(candidates=[types.Candidate(finish_reason="STOP")])
TWO = types.GenerateContentResponse(candidates=[types.Candidate(), types.Candidate()])
CASES = [
    ("valid", response(text(SELECT)), "STOP", "success"),
    ("split_text", response(text(SELECT[:7]), text(SELECT[7:])), "STOP", "success"),
    ("no_reason", response(text(SELECT), reason=None), None, "success"),
    ("explicit_limit", response(text(SELECT), reason="MAX_TOKENS"), "MAX_TOKENS", "malformed_reply"),
    ("limit_no_parts", response(reason="MAX_TOKENS"), "MAX_TOKENS", "malformed_reply"),
    ("incomplete_json", response(text(SELECT[:-1])), "STOP", "malformed_reply"),
    ("complete_bad_syntax", response(text('{"intent":"select",}')), "STOP", "malformed_reply"),
    ("wrong_schema", response(text('{"intent":"render"}')), "STOP", "malformed_reply"),
    ("extra_field", response(text('{"intent":"no_match","info":1}')), "STOP", "malformed_reply"),
    ("empty_envelope", EMPTY, "INVALID", "malformed_reply"),
    ("multiple_candidates", TWO, "INVALID", "malformed_reply"),
    ("missing_content", MISSING, "STOP", "malformed_reply"),
    ("empty_parts", response(), "STOP", "malformed_reply"),
    ("empty_text", response(text("")), "STOP", "malformed_reply"),
    ("thought_only", response(types.Part(text="hidden", thought=True)), "STOP", "malformed_reply"),
    ("safety_finish", response(reason="SAFETY"), "SAFETY", "malformed_reply"),
    ("nameless_call", response(call("")), "INVALID", "malformed_reply"),
    ("search_after_detail", SEARCH, "STOP", "unexpected_search"),
    ("mixed_text_and_search", response(text(SELECT), call("search_recipes")), "STOP", "unexpected_search"),
    ("empty_selection", response(text('{"intent":"select"}')), "STOP", "invalid_reference"),
]


@pytest.mark.parametrize("label,reply,finish,reason", CASES, ids=[case[0] for case in CASES])
def test_native_detail_followup(label, reply, finish, reason):
    assert _decode(reply).finish_reason == finish
    answer = simulate(DETAIL, reply)
    assert answer.metrics.successful_tool_calls == 1
    assert answer.metrics.termination_reason == reason
    assert bool(answer.recipes) == (reason == "success")
    assert answer.metrics.retrieval_calls == 0


def test_search_instead_of_details():
    answer = simulate(SEARCH)
    assert answer.metrics.termination_reason == "unexpected_search"
    assert answer.metrics.rejected_tool_calls == 1 and answer.metrics.retrieval_calls == 0


def test_missing_sdk_response_becomes_model_error_and_fallback():
    answer = simulate(None)
    assert answer.metrics.termination_reason == "deterministic_fallback"
    assert answer.recipes[0].external_id == "D073"


@pytest.mark.parametrize("bad", [None, ModelReply(usage=None), ModelReply(calls=[]), ModelReply(text=17)])
def test_invalid_port_shapes(bad, monkeypatch):
    monkeypatch.setattr(GeminiAdapter, "generate", AsyncMock(return_value=bad))
    result = asyncio.run(ChefAgent(GeminiAdapter(Mock(), "synthetic"),
                                   ToolDispatcher(ChefSession("isolated"), lambda: nullcontext(Mock())))
                         .run_turn("Show my profile"))
    assert result.metrics.termination_reason == "malformed_reply"
