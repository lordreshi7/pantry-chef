import asyncio
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from google import genai
from google.genai import _common, models, types

from app.agent import Exchange, ModelError, ModelRequest, TokenUsage
from app.gemini_adapter import GeminiAdapter


def test_native_history_ids_and_execution_config():
    client = Mock()
    api = client.aio.models.generate_content = AsyncMock()
    calls = [types.Part(function_call=types.FunctionCall(name="propose_profile_update",
             id=str(i), args={"changes": patch})) for i, patch in enumerate([
                 {"pantry": []}, {"available_equipment": None}, {"servings": 2}])]
    content = types.Content(role="model", parts=[
        types.Part(text="hidden", thought=True, thought_signature=b"signature"), *calls,
    ])
    api.return_value = types.GenerateContentResponse(
        candidates=[types.Candidate(content=content, finish_reason="STOP")],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=10, candidates_token_count=3, total_token_count=15,
            thoughts_token_count=2,
        ),
    )
    adapter = GeminiAdapter(client, "configured")
    reply = asyncio.run(adapter.generate(ModelRequest("rules", "question"), timeout_seconds=2.5))
    assert reply.usage == TokenUsage(10, 3, 2, 15) and reply.text is None
    assert [c.arguments["changes"] for c in reply.calls] == [
        {"pantry": []}, {"available_equipment": None}, {"servings": 2}]
    config = api.call_args.kwargs["config"]
    assert config.automatic_function_calling.disable and config.automatic_continuation is False
    assert config.http_options.retry_options.attempts == 1 and config.http_options.timeout == 2500
    schemas = {d.name: d.parameters_json_schema for d in config.tools[0].function_declarations}
    assert set(schemas) == {"get_profile", "propose_profile_update", "search_recipes", "get_recipe_details"}
    assert schemas["search_recipes"]["properties"]["top_k"]["maximum"] == 5
    assert "confirm_update" not in config.model_dump_json()
    results = ({"pantry": []}, {"available_equipment": None}, {"servings": 2})
    request = ModelRequest("rules", "question", (Exchange(reply, results),))
    asyncio.run(adapter.generate(request, timeout_seconds=5))
    _, original, responses = api.call_args.kwargs["contents"]
    assert original is content and original.parts[0].thought_signature == b"signature"
    wire = responses.model_dump(exclude_none=True)["parts"]
    assert [p["function_response"]["id"] for p in wire] == ["0", "1", "2"]
    assert tuple(p["function_response"]["response"] for p in wire) == results


@pytest.mark.parametrize("error,transient", [(TimeoutError("private"), True), (ValueError("secret"), False)])
def test_errors_are_sanitized(error, transient):
    client = Mock()
    client.aio.models.generate_content = AsyncMock(side_effect=error)
    with pytest.raises(ModelError) as caught:
        asyncio.run(GeminiAdapter(client, "configured").generate(ModelRequest("", "q"), timeout_seconds=1))
    assert caught.value.transient == transient and str(caught.value) == "Model unavailable"


def test_incomplete_native_call_never_executes():
    client = Mock()
    part = types.Part(function_call=types.FunctionCall(name="get_profile", will_continue=True))
    client.aio.models.generate_content = AsyncMock(return_value=types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(parts=[part]))]))
    reply = asyncio.run(GeminiAdapter(client, "configured").generate(ModelRequest("", "q"), timeout_seconds=1))
    assert not reply.calls and reply.finish_reason == "INVALID" and reply.usage.total is None


def test_sdk_developer_api_request_serialization_without_transport():
    client = Mock()
    api = client.aio.models.generate_content = AsyncMock()
    native = types.Content(role="model", parts=[types.Part(
        thought_signature=b"metadata", function_call=types.FunctionCall(
            name="get_profile", args={}, id="native-id"))])
    api.return_value = types.GenerateContentResponse(candidates=[types.Candidate(content=native)])
    adapter = GeminiAdapter(client, "configured")
    reply = asyncio.run(adapter.generate(ModelRequest("rules", "q"), timeout_seconds=40))
    history = (Exchange(reply, ({"equipment": None, "pantry": []},)),)
    asyncio.run(adapter.generate(ModelRequest("rules", "q", history), timeout_seconds=40))
    params = types._GenerateContentParameters(**api.call_args.kwargs)
    wire = models._GenerateContentParameters_to_mldev(Mock(vertexai=False), params)
    data = _common.encode_unserializable_types(_common.convert_to_dict(wire))
    assert len(data["tools"][0]["functionDeclarations"]) == 4
    assert data["contents"][1]["parts"][0]["thoughtSignature"]
    response = data["contents"][2]["parts"][0]["functionResponse"]
    assert response["id"] == "native-id"
    assert response["response"] == {"equipment": None, "pantry": []}
    assert params.config.http_options.timeout == 20000


def test_measured_size_matches_sdk_http_bytes_with_native_history():
    async def scenario():
        sizes = []

        def respond(request):
            sizes.append(len(request.content))
            assert b'"maxOutputTokens": 256' in request.content
            return httpx.Response(200, json={"candidates": [{"finishReason": "STOP", "content": {
                "role": "model", "parts": [{"functionCall": {"name": "get_profile", "args": {},
                "id": "native"}, "thoughtSignature": "c2ln"}]}}]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            opts = types.HttpOptions(httpx_async_client=http)
            with genai.Client(api_key="synthetic", vertexai=False, http_options=opts) as client:
                adapter = GeminiAdapter(client, "gemini-3.8-flash", max_output_tokens=512)
                first = ModelRequest("system", "profile", max_output_tokens=256)
                reply = await adapter.generate(first, timeout_seconds=2)
                history = (Exchange(reply, ({"ok": True, "data": {"equipment": None}},)),)
                second = ModelRequest("system", "profile", history, max_output_tokens=256)
                expected = [adapter.serialized_size(r) for r in (first, second)]
                await adapter.generate(second, timeout_seconds=2)
                assert sizes == expected and sizes[1] > sizes[0]
                assert reply.provider_content.parts[0].thought_signature == b"sig"

    asyncio.run(scenario())
