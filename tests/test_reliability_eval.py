"""Transport and stop-policy checks with synthetic development probes only."""
import asyncio
import json

import httpx
import pytest

from evaluation import reliability_eval as ev


def probe():
    return dict(id="development", messages=["Recommend Vegetable Pulao within 42 minutes"],
                request_caps=[3], initial={"pantry":[dict(name="basmati rice",quantity=1,unit="g")]},
                scoring=dict(outcomes=["partial_match:R001"],host=None))


def test_frozen_protocol_and_failed_gate():
    tasks, hashes = ev.preflight()
    assert len(tasks) == 12 and len(hashes) > 7
    with pytest.raises(ValueError):
        ev.verify_proof(dict(files=hashes,fixture=ev.DIGEST,passed=11),tasks,hashes)


def test_wire_isolation_and_correlation(tmp_path):
    seen = []
    def mock(req):
        body = json.loads(req.content)
        assert not any(x in req.content for x in (b"scoring",b"partial_match:R001",b"request_caps"))
        seen.append([d["name"] for tool in body.get("tools",[]) for d in tool["functionDeclarations"]])
        return ev.MockProvider()(req)
    path = tmp_path / "journal"
    with path.open("x") as stream:
        result = asyncio.run(ev.run([probe()],ev.Journal(stream),mock=mock))
    assert seen == [[ev.SEARCH],[ev.DETAIL]]
    assert result["attempts"][1]["correlated"] and result["requests"] == 2
    assert result["estimated_expenditure_usd"] == 0 and result["slots"] == 1
    assert [json.loads(l)["event"] for l in path.read_text().splitlines()].count("attempt") == 2
    with pytest.raises(FileExistsError):
        path.open("x")


@pytest.mark.parametrize("code,stop", [(401,"authentication"),(429,"quota"),(400,"provider_or_schema")])
def test_provider_errors_latch(code,stop):
    data = asyncio.run(ev.run([probe()]*2,ev.Journal(),mock=lambda r:httpx.Response(code,json={})))
    assert data["stop"] == stop and data["requests"] == 1 and data["missing"] == 1


def test_missing_usage_stops_without_dispatch():
    data = asyncio.run(ev.run([probe()]*2,ev.Journal(),mock=ev.Script()))
    assert data["stop"] == "incomplete_usage" and data["requests"] == 1
    assert not data["runs"][0]["turns"][0]["successful_dispatches"]


def test_search_denial_and_breaker():
    data = asyncio.run(ev.run([probe()]*4,ev.Journal(),mock=ev.MockProvider("repeat")))
    assert data["stop"] == "circuit_breaker" and data["requests"] == 6
    for r in data["runs"]:
        assert r["outcome"] == "model_repeated_call" and r["turns"][0]["retrieval_calls"] == 1
        assert r["turns"][0]["terminal"] == "denied_before_dispatch"


def test_attempt_limit_blocks_before_network():
    guard = ev.Guard(httpx.MockTransport(lambda r:pytest.fail("unexpected I/O")),ev.Journal())
    guard.allowed = ()
    guard.attempts = [{}]*36
    with pytest.raises(ValueError,match="budget"):
        asyncio.run(guard.handle_async_request(httpx.Request("POST","https://example.invalid")))
    assert len(guard.attempts) == 36


def test_unknown_fail_closed():
    assert ev.classify("invalid_json",True) == "model_invalid_json"
    assert ev.classify("invalid_json",False).startswith("stop_")
    assert ev.classify("other",True).startswith("stop_")
