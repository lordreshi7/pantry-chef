"""Development regressions only. All provider responses and recipe reads are synthetic."""

from unittest.mock import AsyncMock, Mock

import pytest
from google.genai import types

from app.agent import ModelError, ModelReply
from app.gemini_adapter import GeminiAdapter
from app.session import ProfilePatch, SessionError
from test_agent import ADD, FINAL, PROFILE, SEARCH, Script, call, calls, choose, make_tools, run
from test_context import fixture
from test_substitution_agent import Script as Substitutions, setup_tools


@pytest.mark.parametrize("operation", [SEARCH, PROFILE, call("search_recipes", query="other")])
def test_final_request_never_dispatches_read(operation):
    tools, repo = make_tools()
    result = run(Script(calls(operation)), "dinner", tools, max_model_requests=1)
    assert result.status == "failed" and result.metrics.termination_reason == "request_limit"
    assert result.metrics.tool_calls == 0 and result.metrics.model_requests == 1
    assert result.metrics.rejected_tool_calls == 1 and not tools.session._references
    repo.list_stored_recipes.assert_not_called()


def test_final_detail_request_is_declined_and_draft_is_discarded():
    tools, repo = make_tools()

    def detail(req):
        item = req.history[0].responses[0]["data"]["candidates"][0]
        return calls(call("get_recipe_details", reference_id=item["reference_id"], internal_id=1))

    result = run(Script(calls(SEARCH), detail), "rice", tools, max_model_requests=2)
    assert result.metrics.termination_reason == "request_limit"
    assert result.metrics.detail_calls == 0 and result.metrics.retrieval_calls == 1
    assert not tools.session._references
    repo.get_stored_by_source.assert_not_called()


@pytest.mark.parametrize("again", [SEARCH, call("search_recipes", query="rice please", top_k=2),
                                  call("search_recipes", query="Rice", mode="structured")])
def test_single_search_per_user_turn(again):
    tools, _ = make_tools()
    result = run(Script(calls(SEARCH), calls(again)), "rice", tools)
    assert result.metrics.termination_reason == "repeated_call"
    assert result.metrics.retrieval_calls == 1 and result.metrics.model_requests == 2
    assert not tools.session._references
    assert run(Script(calls(SEARCH), choose), "dinner within 8 minutes", tools).recipes
    refined = run(Script(calls(SEARCH)), "change time limit to 3 minutes", tools)
    assert refined.status == "no_match" and refined.metrics.model_requests == 1


@pytest.mark.parametrize("message", ["show details", "show the previous recipe", "show that recipe",
                                     "show me the first recipe", "select R001", "how do I make it?",
                                     "show details for R001", "R001"])
def test_details_need_no_model_or_search(message):
    tools, repo = make_tools()
    run(Script(calls(SEARCH), choose), "vegan dinner within 8 minutes", tools)
    repo.reset_mock()
    model = Script(calls(SEARCH))
    result = run(model, message, tools)
    assert result.status == "success" and "Mix rice." in result.explanation
    assert "1.0 g" in result.explanation and result.recipes[0].fully_feasible
    assert not model.requests and result.metrics.total_tokens == result.metrics.model_requests == 0
    assert result.metrics.detail_calls == 1 and result.metrics.tool_latency_ms > 0
    repo.get_stored_by_source.assert_called_once_with("a" * 64, "R001")
    repo.list_stored_recipes.assert_not_called()


def test_multiple_results_require_selection():
    tools, _, _ = fixture()
    first = run(Script(ModelError()), "dinner", tools)
    assert len(first.recipes) == 2
    assert run(Script(), "show details", tools).status == "clarification_required"
    selected = run(Script(), "show the second one", tools)
    assert selected.recipes[0].internal_id == first.recipes[1].internal_id
    assert run(Script(), "details for " + first.recipes[0].reference_id, tools).recipes[0] == first.recipes[0]


@pytest.mark.parametrize("change", ["expired", "profile", "source", "unknown", "excluded", "temporary"])
def test_detail_revalidates_authority_and_constraints(change):
    tools, repo = make_tools()
    session = tools.session
    message = "show details"
    run(Script(calls(SEARCH), choose), "vegan dinner within 8 minutes", tools)
    if change == "expired":
        tools.dispatch("search_recipes", {"mode": "structured"})
    elif change == "profile":
        edit = session.propose_update(ProfilePatch(allergies=["milk"]))
        session.confirm_update(edit.proposal_id, 0)
    elif change == "source":
        session._source = "foreign"
    elif change == "unknown":
        message = "show details for " + "f" * 32
    elif change == "excluded":
        repo.get_stored_by_source.return_value.recipe.prep_time_mins = 12
    else:
        session._task["constraints"]["max_cooking_time_mins"] = 3
    result = run(Script(calls(SEARCH)), message, tools)
    assert result.status == "failed" and not result.recipes
    assert result.metrics.termination_reason in {"STALE_REFERENCE", "INVALID_REFERENCE", "RECIPE_INELIGIBLE"}
    assert result.metrics.retrieval_calls == result.metrics.model_requests == 0


def test_no_profile_probe_or_silent_filter_relaxation():
    tools, _ = make_tools()
    assert run(Script(calls(PROFILE)), "dinner", tools).metrics.termination_reason == "unexpected_profile"
    proposal = tools.session.propose_update(ProfilePatch(allergies=["milk"]))
    tools.session.confirm_update(proposal.proposal_id, 0)
    result = run(Script(calls(SEARCH)), "vegan dinner within 9 minutes", tools)
    assert result.status == "no_match" and result.metrics.model_requests == 1
    assert tools.session.snapshot().profile.allergies == ["milk"]
    assert tools.session._task["constraints"]["dietary_preference"] == ["vegan"]


def test_authorized_terminal_profile_and_confirmation_gate():
    tools, _ = make_tools()
    script = Script(calls(ADD))
    answer = run(script, "add a milk allergy", tools, max_model_requests=1)
    assert script.requests[0][0].allowed_tools == ("propose_profile_update",)
    assert answer.status == "confirmation_required" and not tools.session.snapshot().profile.allergies
    assert run(Script(), "show details", tools).status == "confirmation_required"
    assert tools.session.confirm_update(answer.pending_proposal.proposal_id, 0).profile.allergies == ["milk"]


@pytest.mark.parametrize("accept", [True, False])
def test_substitution_terminal_requires_verified_plan_and_host(accept):
    tools, _ = setup_tools()
    script = Substitutions()
    result = run(script, "find substitutions", tools, max_model_requests=2)
    assert [r.allowed_tools for r in script.requests] == [("find_substitutions",), ("validate_substitution",)]
    assert result.status == "confirmation_required" and not tools.accepted_variation()
    key = result.substitution.proposal_id
    before = tools.session.snapshot()
    if accept:
        assert tools.confirm_variation(key, 0) == tools.accepted_variation()
    else:
        tools.session.reject_variation(key, 0)
        with pytest.raises(SessionError):
            tools.confirm_variation(key, 0)
    assert before == tools.session.snapshot()


def test_no_final_discovery_or_unverified_substitution():
    tools, _ = setup_tools()
    assert run(Substitutions(), "find substitutions", tools, max_model_requests=1).metrics.tool_calls == 0
    answer = run(Substitutions("SUB999"), "find substitutions", tools, max_model_requests=2)
    assert answer.metrics.termination_reason == "unverified_plan"
    assert not tools.session.pending_variation()


def test_dynamic_exposure_and_instruction_consistency():
    model = Script(calls(SEARCH), choose)
    assert run(model, "rice").recipes
    search, detail = [r for r, _ in model.requests]
    assert search.allowed_tools == ("search_recipes",)
    assert detail.allowed_tools == ("get_recipe_details",)
    assert "four declared" not in detail.system_instruction
    assert "Do not search again" in detail.system_instruction
    assert detail.history[0].reply.calls == (SEARCH,)


@pytest.mark.parametrize("reply,reason", [
    (ModelReply(finish_reason="MAX_TOKENS", calls=(SEARCH,)), "provider_limit"),
    (ModelReply(text="  "), "empty_response"),
    (ModelReply(text="{"), "invalid_json"),
    (ModelReply(text='{"intent":"bad"}'), "invalid_selection"),
    (ModelReply(text='{"intent":"select","reference_ids":["fake"]}'), "invalid_reference"),
])
def test_generation_failure_after_verified_search_does_not_invent_success(reply, reason):
    tools, _ = make_tools()
    result = run(Script(calls(SEARCH), reply), "rice", tools)
    assert result.status == "failed" and result.metrics.termination_reason == reason
    assert not result.recipes and not tools.session._references
    assert result.metrics.model_requests == 2 and result.metrics.retrieval_calls == 1


def test_transient_failure_does_not_trigger_paid_retry():
    result = run(Script(ModelError(True), calls(PROFILE), FINAL))
    assert result.status == "fallback" and result.metrics.model_requests == 1
    assert result.metrics.retries == 0 and result.metrics.total_tokens is None


def native(part, reason="STOP"):
    return types.GenerateContentResponse(
        candidates=[types.Candidate(finish_reason=reason, content=types.Content(role="model", parts=[part]))],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=45, candidates_token_count=10, thoughts_token_count=5, total_token_count=60))


def test_native_correlation_budget_and_accounting():
    client = Mock()
    first = native(types.Part(function_call=types.FunctionCall(name="get_profile", id="a", args={})))
    api = client.aio.models.generate_content = AsyncMock(side_effect=[first, native(types.Part(text=FINAL.text))])
    result = run(GeminiAdapter(client, "gemini-3.8-flash"))
    assert result.status == "success"
    one, two = [a.kwargs for a in api.await_args_list]
    config = one["config"]
    assert [d.name for d in config.tools[0].function_declarations] == ["get_profile"]
    assert config.thinking_config.thinking_level == types.ThinkingLevel.LOW
    assert config.temperature == 0 and config.max_output_tokens == 1024
    assert two["config"].tools is None
    assert two["contents"][-1].parts[0].function_response.id == "a"
    m = result.metrics
    assert (m.prompt_tokens, m.output_tokens, m.thinking_tokens, m.total_tokens) == (90, 20, 10, 120)
    assert m.model_requests == len(m.requests) == 2 and m.model_latency_ms == sum(x.latency_ms for x in m.requests)
    assert m.total_latency_ms >= m.model_latency_ms + m.tool_latency_ms > 0
    assert m.serialized_bytes == sum(x.serialized_bytes for x in m.requests)
    assert [r.native_calls for r in m.requests] == [1, 0]


@pytest.mark.parametrize("envelope,reason", [
    (None, "empty_response"), (types.GenerateContentResponse(), "empty_response"),
    (native(types.Part(text="private"), "MAX_TOKENS"), "provider_limit"),
    (native(types.Part(text="")), "empty_response"),
])
def test_sanitized_native_generation_evidence(envelope, reason):
    client = Mock()
    client.aio.models.generate_content = AsyncMock(return_value=envelope)
    result = run(GeminiAdapter(client, "gemini-3.8-flash"))
    assert result.metrics.termination_reason == reason and result.status == "failed"
    assert result.metrics.requests[0].candidate_count in {0, 1}
    assert "private" not in result.model_dump_json()


def test_native_retry_is_disabled_even_with_explicit_synthetic_retry_policy():
    client = Mock()
    api = client.aio.models.generate_content = AsyncMock(side_effect=TimeoutError())
    result = run(GeminiAdapter(client, "gemini-3.8-flash"), max_retries=1)
    assert result.status == "fallback" and result.metrics.retries == 0
    assert api.await_count == 1


def test_final_round_has_no_read_declarations():
    model = Script(calls(SEARCH), choose)
    assert run(model, "dinner", max_model_requests=2).recipes
    assert model.requests[-1][0].allowed_tools == ()


def test_profile_confirmation_invalidates_subsequent_detail():
    tools, _ = make_tools()
    run(Script(calls(SEARCH), choose), "rice", tools)
    change = run(Script(calls(ADD)), "add a milk allergy", tools)
    tools.session.confirm_update(change.pending_proposal.proposal_id, 0)
    result = run(Script(), "show that recipe", tools)
    assert result.metrics.termination_reason == "STALE_REFERENCE"
    assert not result.recipes and not result.metrics.model_requests


def test_incomplete_or_blocked_candidate_cannot_trigger_fallback():
    client = Mock()
    api = client.aio.models.generate_content = AsyncMock(side_effect=[
        types.GenerateContentResponse(candidates=[types.Candidate()]),
        types.GenerateContentResponse(prompt_feedback=types.GenerateContentResponsePromptFeedback(
            block_reason="SAFETY")),
    ])
    for reason in ("empty_response", "provider_block"):
        answer = run(GeminiAdapter(client, "gemini-3.8-flash"))
        assert answer.status == "failed" and answer.metrics.termination_reason == reason
    assert api.await_count == 2


def test_holdout_is_sealed_without_running_cases():
    from hashlib import sha256
    from pathlib import Path

    raw = (Path(__file__).resolve().parents[1] / "evaluation/reliability_holdout.json").read_bytes()
    assert sha256(raw.replace(b"\\r\\n", b"\\n")).hexdigest() == (
        "3325cf16cc8bdfb76df8745ac59f021b29c7ad62f110a1874a2669de1bd46550")

@pytest.mark.parametrize("reply,reason", [
    (ModelReply(text="{",finish_reason="STOP"), "invalid_json"),
    (ModelReply(text="",finish_reason="STOP"), "empty_response"),
    (ModelReply(candidate_count=0), "empty_response"),
    (ModelReply(text="{",finish_reason="MAX_TOKENS"), "provider_limit"),
    (ModelReply(text='{"intent":"invent"}'), "invalid_selection"),
])
def test_verified_detail_survives_format_failure(reply, reason, monkeypatch):
    from dataclasses import replace
    from app.agent import TokenUsage
    from app.ui_metrics import summarize

    def details(request):
        row = request.history[-1].responses[0]["data"]["candidates"][0]
        return ModelReply(calls=(call("get_recipe_details", reference_id=row["reference_id"],
                                      internal_id=row["internal_id"]),), usage=TokenUsage(1767,50,155,1972))

    model = Script(ModelReply(calls=(SEARCH,),usage=TokenUsage(642,34,114,790)), details,
                   replace(reply,usage=TokenUsage(2840,40,979,3859)))
    tools, repo = make_tools()
    result = run(model, "recommend rice", tools)
    assert result.recipes[0].recipe.name == "Rice" and result.warnings
    assert result.metrics.termination_reason == reason and repo.get_stored_by_source.call_count == 1
    assert result.metrics.retries == 0 and result.metrics.model_requests == 3
    monkeypatch.setenv("PANTRY_RATE_DATE","2026-12-26")
    monkeypatch.setenv("PANTRY_INPUT_PER_MILLION","0.75")
    monkeypatch.setenv("PANTRY_GENERATED_PER_MILLION","3.75")
    audit = summarize([dict(metrics=result.metrics, attempts=3, ms=1)])
    assert audit["totals"] == dict(prompt=5249,output=124,thinking=1248,total=6621)
    assert audit["estimate"] == pytest.approx((5249*.75+1372*3.75)/1e6)
    assert audit["native"] == audit["dispatched"] == 2 and audit["internal"] == 0
    assert run(Script(), "show details", tools).recipes[0].recipe.name == "Rice"
