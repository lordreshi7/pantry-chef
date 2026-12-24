"""No network, credentials, database, model downloads or persistent index."""

import asyncio
from collections import Counter

import httpx
import pytest

from app.agent import ModelError, ModelToolCall, SUBSTITUTION_SCHEMAS, TOOL_SCHEMAS
from evaluation import agent_eval as runner
from evaluation.agent_scoring import call_scores, cost
from evaluation.agent_transport import Fence, HOST, LIMITS, MODEL, OUTPUT, price
from evaluation.integration_check import verify


def test_frozen_tasks():
    cases = runner.fixtures()
    assert len({c["id"] for c in cases}) == 40
    assert Counter(c["id"][0] for c in cases) == dict(R=8,C=8,P=6,S=8,U=5,F=5)
    assert all(c["initial"]["pantry"] is not None and c["success"] for c in cases)
    assert all(c["id"].startswith("F") == bool(c["fault"]) for c in cases)


@pytest.mark.parametrize("stage,count,turns", [("pilot",2,4),("paired",90,156),("repeat",6,10)])
def test_live_plans_exclude_injection(stage,count,turns):
    scheduled = list(runner.schedule(stage))
    assert len(scheduled) == count and sum(len(c["turns"]) for c, _, _ in scheduled) == turns
    assert all(c["mode"] == "model" and not c["fault"] for c, _, _ in scheduled)


def test_offline_end_to_end():
    report = asyncio.run(runner.run())
    assert not report["stop"] and not report["live"]
    assert report["summary"]["successful"] == report["planned"] == 100
    assert report["summary"]["usage"]["prompt"] is report["summary"]["cost_usd"] is None
    assert len(report["attempts"]) == report["summary"]["requests"] == 295
    assert all(a["status"] == 200 for a in report["attempts"])
    assert {a["registry"] for a in report["attempts"] if a["correlated"]} == {4,6}
    assert report["groups"]["held_out/model/6/selective"]["vs_reference_4b_expanded"]["prompt"] is None
    assert all(v["tasks"] == 23 for v in report["held_out"].values())
    assert report["summary"]["attempts"] > report["summary"]["model_calls"]
    assert {r["turns"][-1]["reason"] for r in report["runs"] if r["mode"] == "fault"} == {
        "invalid_reference", "unauthorized_update", "invalid_arguments", "repeated_call", "unverified_plan"}


def test_integration_flow_on_synthetic_doubles_only():
    book = runner.Book(runner.cookbook())
    assert verify(book,book)["host_confirmed"]


@pytest.mark.parametrize("output,thoughts,total,expected", [
    (10,3,113,price(100,13)),(13,3,113,price(100,13)),(10,None,110,None),(10,4,113,None)])
def test_cost_reconciliation(output,thoughts,total,expected):
    assert cost(dict(prompt=100,output=output,thinking=thoughts,total=total)) == expected


def test_missing_extra_and_invalid_argument_penalties():
    label = runner.fixtures()[0]["turns"][0]
    valid = ModelToolCall(None,"search_recipes",{"query":"miso tofu soup"})
    wrong = ModelToolCall(None,"search_recipes",{"query":"chocolate"})
    assert call_scores([],label,{})["slots"] == 1
    assert call_scores([wrong],label,{}) == dict(slots=1,correct_tools=1,correct_arguments=0)
    assert call_scores([valid,valid],label,{}) == dict(slots=2,correct_tools=1,correct_arguments=1)
    assert call_scores([valid],label,{})["correct_arguments"] == 1


def payload(registry=4):
    names = TOOL_SCHEMAS if registry == 4 else SUBSTITUTION_SCHEMAS
    return dict(tools=[dict(functionDeclarations=[dict(name=n) for n in names])],
                contents=[],generationConfig=dict(maxOutputTokens=OUTPUT))


@pytest.mark.parametrize("bad", ["endpoint","limit","size","registry","correlation","output","cost"])
def test_block_before_io(bad):
    def forbidden(_):
        pytest.fail("Unexpected request")
    fence = Fence(httpx.MockTransport(forbidden),"pilot",False)
    url = f"https://{HOST}/v1beta/models/{MODEL}:generateContent"
    body = payload()
    if bad == "endpoint":
        url += "/wrong"
    if bad == "limit":
        fence.cap = 0
    if bad == "size":
        body["large"] = "x" * 49153
    if bad == "registry":
        body = payload(6)
    if bad == "correlation":
        body["contents"] = [dict(parts=[dict(functionResponse={"name":"unknown"})])]
    if bad == "output":
        body["generationConfig"]["maxOutputTokens"] = OUTPUT + 1
    if bad == "cost":
        fence.spent = fence.allowance
    with pytest.raises(ModelError):
        asyncio.run(fence.handle_async_request(httpx.Request("POST",url,json=body)))
    assert fence.stop and not fence.attempts


def test_quota_failure_is_counted_and_latched():
    fence = Fence(httpx.MockTransport(lambda _:httpx.Response(429)),"pilot",False)
    request = httpx.Request("POST",f"https://{HOST}/v1beta/models/{MODEL}:generateContent",json=payload())
    asyncio.run(fence.handle_async_request(request))
    with pytest.raises(ModelError):
        asyncio.run(fence.handle_async_request(request))
    assert fence.stop == "quota" and len(fence.attempts) == 1


@pytest.mark.parametrize("args",[["--live"],["--experimental-six"],["--stage","paired"],
                                  ["--live","--experimental-six","--stage","offline"]])
def test_no_implicit_live_execution(monkeypatch,args):
    monkeypatch.setattr("sys.argv",["agent_eval",*args])
    with pytest.raises(SystemExit):
        runner.main()
