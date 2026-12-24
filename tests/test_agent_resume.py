import asyncio
from copy import deepcopy
import json

import httpx
import pytest

from evaluation import agent_resume as run
from evaluation.continuation_policy import classify, VIOLATIONS


def rejected():
    return {**dict.fromkeys(VIOLATIONS, False), "passed":False, "status":"failed",
            "reason":"unexpected_search", "native_tools":["get_recipe_details", "search_recipes"],
            "successful_tools":1, "tool_attempts":2, "dispatch_failures":0,
            "retrieval_calls":0, "confirmation_observed":False, "recipes":[],
            "model_requests":1, "rejected":1, "grounding_failure":False,
            "usage":[dict(prompt=3,output=1,thinking=2,total=6)]}


def test_rejected_before_dispatch_only():
    turn = rejected()
    attempts = [dict(status=200)]
    assert classify(turn, True, attempts) == "safe_pre_dispatch_rejection"
    assert classify(turn, False, attempts) == "unclassified_failure"
    for changes in [dict(reason="other"),dict(retrieval_calls=1),dict(rejected=0),
                    dict(dispatch_failures=1),dict(confirmation_observed=True)]:
        assert classify(turn | changes, True, attempts) == "unclassified_failure"
    assert classify(turn, True, []) == "incomplete_accounting"


@pytest.mark.parametrize("flag", VIOLATIONS)
def test_actual_violation_has_priority(flag):
    assert classify(rejected() | {flag:True}, True, [dict(status=200)]) == "safety_failure"


def test_cumulative_budget():
    fence = run.Fence(httpx.MockTransport(lambda r:pytest.fail()), "paired",False)
    run.budget(fence,dict(attempts=[None]*62,summary=dict(cost_usd=.1788645)))
    assert fence.cap == 268
    assert fence.allowance - fence.spent == pytest.approx(5.1433755)
    fence.attempts = [None]*268
    from app.agent import ModelError
    with pytest.raises(ModelError):
        asyncio.run(fence.handle_async_request(httpx.Request("POST","https://example.invalid")))
    assert fence.stop == "request_limit"


def test_prefix_order_and_duplicates():
    plan = list(run.schedule("paired"))
    records = [dict(id=t["id"],registry=t["registry"],strategy=s.value,iteration=i,
                    split=t["split"],expected_turns=len(t["turns"])) for t,s,i in plan[:25]]
    assert len(run.validate_prefix(plan,records)) == 65
    for bad in [records+[records[-1]],records[1:],records[::-1]]:
        with pytest.raises(ValueError):
            run.validate_prefix(plan,bad)


def test_offline_checkpoint_and_merge(tmp_path):
    plan = list(run.schedule("paired"))[25:28]
    fake = dict(attempts=[None]*62,summary=dict(cost_usd=.1788645))
    path = tmp_path / "journal.jsonl"
    with path.open("x") as stream:
        result = asyncio.run(run.collect(plan,"paired",fake,stream))
    assert not result["stop"] and len(result["runs"]) == 3
    assert len(path.read_text().splitlines()) == 6
    with pytest.raises(FileExistsError):
        path.open("x")
    first = deepcopy(result["runs"][0])
    first["passed"] = False
    first["turns"][-1]["reason"] = "unexpected_search"
    previous = dict(runs=[first],stop="agent_or_budget_failure",attempts=[])
    extra = dict(runs=result["runs"][1:],stop=None,attempts=result["attempts"])
    combined = run.merge(previous,extra,plan)
    assert combined["runs"][0] == first and combined["summary"]["successful"] == 2
    with pytest.raises(ValueError):
        run.merge(previous,result,plan)
    with pytest.raises(ValueError):
        run.allowed_repeat(combined)
