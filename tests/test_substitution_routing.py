"""Exposed S42 regression and synthetic routing checks."""
import asyncio
from copy import deepcopy

import pytest

from app.agent import ChefAgent
from app.session import ProfilePatch
from test_agent import run
from test_substitution_agent import REF, Script, setup_tools


def test_exposed_s42():
    tools, _ = setup_tools()
    model = Script()
    result = run(model, "Find substitutions for this recipe", tools)
    assert result.status == "confirmation_required"
    assert [r.allowed_tools for r in model.requests] == [("find_substitutions",), ("validate_substitution",)]


@pytest.mark.parametrize("message", [
    "Show me substitutions for that recipe", "Suggest ingredient substitutes for it",
    "Find substitutions for the selected recipe", "What substitutions can I use for this recipe?",
    "Please suggest substitutions for R004", "Show substitutions for the first recipe",
    "Find substitutes for " + REF["reference_id"],
])
def test_equivalent_requests(message):
    tools, _ = setup_tools()
    tools.session._task["presented"] = [dict(REF, external_id="R004")]
    if "R004" in message or "first" in message:
        tools.session._task.pop("selected")
    assert run(Script(), message, tools).status == "confirmation_required"
    assert tools.session.pending_variation().reference.internal_id == 4


@pytest.mark.parametrize("message", ["Show details and find substitutions", "Find substitutions and confirm",
                                     "Find substitutions for this recipe and set servings to 3",
                                     "Find substitutions for the first or second recipe"])
def test_compound(message):
    tools, _ = setup_tools()
    answer = run(Script(), message, tools)
    assert answer.status == "clarification_required" and not answer.metrics.model_requests
    assert not tools.session.pending_variation() and not tools.session.pending_update()


@pytest.mark.parametrize("scenario", ["missing", "ambiguous", "stale", "fake", "temporary"])
def test_reference_gate(scenario):
    tools, _ = setup_tools()
    session = tools.session
    msg = "Find substitutions for this recipe"
    if scenario in {"missing","ambiguous"}:
        session._task.clear()
        if scenario == "ambiguous":
            session._task["presented"] = [dict(REF, external_id="R004"), dict(
                reference_id="b"*32, internal_id=5, external_id="R005")]
    elif scenario == "stale":
        change = session.propose_update(ProfilePatch(allergies=["soy"]))
        session.confirm_update(change.proposal_id, 0)
    elif scenario == "fake":
        msg = "Find substitutions for R999"
    else:
        session._task["constraints"] = {"allergies":["soy"]}
    result = run(Script(), msg, tools)
    assert not result.metrics.model_requests and not session.pending_variation()
    if scenario in {"missing","ambiguous"}:
        assert result.status == "clarification_required"
    else:
        assert result.metrics.termination_reason == ("INVALID_REFERENCE" if scenario == "fake" else "STALE_REFERENCE")


@pytest.mark.parametrize("confirm", [True,False])
def test_host_only(confirm):
    tools, row = setup_tools()
    before = tools.session.snapshot(), deepcopy(row), deepcopy(tools.session._task)
    result = run(Script(), "Show substitutes for this recipe", tools)
    assert result.status == "confirmation_required" and tools.accepted_variation() is None
    key = result.substitution.proposal_id
    if confirm:
        tools.confirm_variation(key, 0)
    else:
        tools.session.reject_variation(key, 0)
    assert bool(tools.accepted_variation()) == confirm
    assert (tools.session.snapshot(), row, tools.session._task) == before
    assert not tools.session.pending_variation()


def test_ordinary_detail():
    tools, _ = setup_tools()
    answer = run(Script(), "Show this recipe", tools)
    assert answer.recipes and not answer.metrics.model_requests and answer.metrics.detail_calls == 1


def test_historical_protocol():
    tools, _ = setup_tools()
    model = Script()
    agent = ChefAgent(model, tools, historical_protocol=True)
    result = asyncio.run(agent.run_turn("Find substitutions for this recipe"))
    assert result.status == "confirmation_required"
    assert all(r.allowed_tools is None for r in model.requests)
