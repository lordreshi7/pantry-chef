"""Exercise the real SDK serializer with an in-process HTTP transport only."""

import asyncio
import json

import httpx
import pytest

from scripts import gemini_smoke as smoke


def native(name, args):
    return {"functionCall": {"id": "id-" + name, "name": name, "args": args},
            "thoughtSignature": "c2ln"}


def scenario_transport(skip_details=False):
    def handle(request):
        body = json.loads(request.content)
        history = body["contents"]
        first = history[0]["parts"][0]["text"]
        if first == "show my profile":
            part = native("get_profile", {}) if len(history) == 1 else {"text": '{"intent":"profile"}'}
        elif first == "recommend rice":
            if len(history) == 1:
                part = native("search_recipes", {"mode": "structured"})
            else:
                candidate = history[2]["parts"][0]["functionResponse"]["response"]["data"]["candidates"][0]
                key = candidate["reference_id"]
                if len(history) == 3 and not skip_details:
                    part = native("get_recipe_details", {"reference_id": key, "internal_id": 1})
                else:
                    part = {"text": json.dumps({"intent": "select", "reference_ids": [key]})}
        else:
            part = native("propose_profile_update", {"add": {"allergies": ["milk"]}})
        for prior in history[1::2]:
            assert prior["parts"][0]["thoughtSignature"] == "c2ln"
        return httpx.Response(200, json={
            "candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 123, "candidatesTokenCount": 4, "totalTokenCount": 127},
        })
    return httpx.MockTransport(handle)


def test_offline_sdk_smoke():
    report = asyncio.run(smoke.execute("synthetic", scenario_transport()))
    assert report["passed"] and report["requests"] == 6, report
    assert [r["model_detail_calls"] for r in report["results"]] == [0, 1, 0]
    assert all(r["confirmed_unchanged"] for r in report["results"])
    assert "synthetic" not in json.dumps(report)


def test_internal_verification_does_not_count_as_native_detail():
    report = asyncio.run(smoke.execute("synthetic", scenario_transport(True)))
    assert not report["passed"]
    recipe = report["results"][-1]
    assert recipe["model_detail_calls"] == 0 and recipe["internal_detail_calls"] == 1


def test_failed_attempt_is_counted_and_never_retried():
    transport = httpx.MockTransport(lambda _: httpx.Response(503, json={
        "error": {"message": "private message", "code": 503}}))
    report = asyncio.run(smoke.execute("synthetic", transport))
    assert report["requests"] == 1 and not report["passed"]
    assert "private" not in json.dumps(report)


def test_transport_ceiling_and_correlation():
    guard = smoke.GuardedTransport(httpx.MockTransport(lambda _: httpx.Response(500)))
    body = {"tools": [{"functionDeclarations": [{"name": n} for n in smoke.TOOL_SCHEMAS]}],
            "contents": [], "generationConfig": {"maxOutputTokens": 512}}
    url = f"https://{smoke.HOST}/v1beta/models/{smoke.MODEL}:generateContent"
    req = httpx.Request("POST", url, json=body)
    for _ in range(12):
        asyncio.run(guard.handle_async_request(req))
    with pytest.raises(RuntimeError, match="request_limit"):
        asyncio.run(guard.handle_async_request(req))
    assert len(guard.attempts) == 12
    assert not smoke._correlated([{"parts": [native("get_profile", {}),
                                 {"functionResponse": {"name": "get_profile", "id": "wrong"}}]}])


def test_default_command_is_inert(monkeypatch):
    monkeypatch.setattr("sys.argv", ["gemini_smoke"])
    monkeypatch.setattr(smoke, "execute", lambda *args: pytest.fail("Unexpected execution"))
    assert smoke.main() == 0


@pytest.mark.parametrize("size,output,reason", [(18001, 512, "payload_limit"), (0, 513, "invalid_payload")])
def test_reject_oversized_request_before_io(size, output, reason):
    guard = smoke.GuardedTransport(httpx.MockTransport(lambda _: pytest.fail("Unexpected request")))
    body = {"tools": [{"functionDeclarations": [{"name": n} for n in smoke.TOOL_SCHEMAS]}],
            "contents": [], "generationConfig": {"maxOutputTokens": output}, "padding": "x" * size}
    url = f"https://{smoke.HOST}/v1beta/models/{smoke.MODEL}:generateContent"
    with pytest.raises(RuntimeError, match=reason):
        asyncio.run(guard.handle_async_request(httpx.Request("POST", url, json=body)))
    assert guard.attempts == []
