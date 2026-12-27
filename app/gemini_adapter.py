"""Native google-genai translation. The host supplies a configured client."""

import json
from dataclasses import replace
from types import SimpleNamespace

import httpx
from google.genai import _common, errors, models, types

from app.agent import (
    SUBSTITUTION_SCHEMAS, TOOL_SCHEMAS, MealSearch, ModelError, ModelReply, ModelRequest, ModelToolCall, TokenUsage,
)


_DESCRIPTIONS = {
    "find_substitutions": "Inspect offline alternatives for the selected recipe.",
    "validate_substitution": "Check an exact plan. Only the application can confirm.",
    "get_profile": "Read the confirmed session profile.",
    "propose_profile_update": "Propose one add or changes operation. Never confirm it.",
    "search_recipes": "Rank candidates under confirmed and temporary restrictions.",
    "get_recipe_details": "Use an issued reference and its internal ID for canonical details.",
}


def _declaration(name: str, meal_search: bool = False) -> types.FunctionDeclaration:
    contract = MealSearch if meal_search and name == "search_recipes" else SUBSTITUTION_SCHEMAS[name]
    schema = contract.model_json_schema(mode="validation")
    return types.FunctionDeclaration(
        name=name, description=_DESCRIPTIONS[name], parameters_json_schema=schema,
    )


def _contents(request: ModelRequest) -> list[types.Content]:
    contents = [types.Content(role="user", parts=[types.Part(text=request.message)])]
    for exchange in request.history:
        #Keep all original parts, signatures and metadata in their original order.
        native = exchange.reply.provider_content
        if not isinstance(native, types.Content):
            raise ModelError()
        contents.append(native)
        parts = [
            types.Part(function_response=types.FunctionResponse(
                id=call.call_id, name=call.name, response=data,
            ))
            for call, data in zip(exchange.reply.calls, exchange.responses, strict=True)
        ]
        contents.append(types.Content(role="user", parts=parts))
    return contents


def _decode(response: types.GenerateContentResponse) -> ModelReply:
    reply = _decode_candidate(response)
    candidates = response.candidates or []
    content = candidates[0].content if len(candidates) == 1 else None
    return replace(reply, candidate_count=len(candidates), part_count=len(content.parts or []) if content else 0,
                   blocked=bool(response.prompt_feedback and response.prompt_feedback.block_reason))


def _decode_candidate(response: types.GenerateContentResponse) -> ModelReply:
    counts = response.usage_metadata or types.GenerateContentResponseUsageMetadata()
    usage = TokenUsage(counts.prompt_token_count, counts.candidates_token_count,
                       counts.thoughts_token_count, counts.total_token_count)
    if not response.candidates or len(response.candidates) != 1:
        return ModelReply(usage=usage, finish_reason="INVALID")
    candidate = response.candidates[0]
    content = candidate.content
    reason = candidate.finish_reason.value if candidate.finish_reason else None
    if not content or not content.parts or reason not in (None, "STOP"):
        return ModelReply(usage=usage, finish_reason=reason or "INVALID")
    calls, words = [], []
    for part in content.parts:
        call = part.function_call
        if call is not None:
            if not call.name or call.partial_args or call.will_continue:
                return ModelReply(usage=usage, finish_reason="INVALID")
            calls.append(ModelToolCall(call.id, call.name, call.args if call.args is not None else {}))
        elif part.text and not part.thought:
            words.append(part.text)
    return ModelReply("".join(words) or None, tuple(calls), content, usage, reason)


class GeminiAdapter:
    """Make exactly one SDK generation request per invocation."""

    paid_provider = True

    def __init__(self, client, model_name: str, *, max_output_tokens: int | None = None) -> None:
        self._max_output_tokens = max_output_tokens
        self._client = client
        self._model = model_name
        self._tools = types.Tool(function_declarations=[_declaration(name) for name in TOOL_SCHEMAS])

    def _config(self, request: ModelRequest, timeout_seconds: float) -> types.GenerateContentConfig:
        if request.allowed_tools is None:
            tools = (types.Tool(function_declarations=[_declaration(n) for n in SUBSTITUTION_SCHEMAS])
                     if request.substitutions else self._tools)
        else:
            registry = SUBSTITUTION_SCHEMAS if request.substitutions else TOOL_SCHEMAS
            if any(n not in registry for n in request.allowed_tools):
                raise ModelError()
            tools = (types.Tool(function_declarations=[_declaration(n, request.meal_search) for n in request.allowed_tools])
                     if request.allowed_tools else None)
        caps = [n for n in (self._max_output_tokens, request.max_output_tokens) if n is not None]
        scoped = request.allowed_tools is not None
        thinking = None
        if scoped and self._model == "gemini-3.8-flash":
            thinking = types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW, include_thoughts=False)
        return types.GenerateContentConfig(
            thinking_config=thinking, temperature=0 if scoped else None,
            system_instruction=request.system_instruction, tools=[tools] if tools else None,
            max_output_tokens=min(caps) if caps else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            automatic_continuation=False, candidate_count=1,
            http_options=types.HttpOptions(
                timeout=int(1000 * min(20, timeout_seconds)),
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )

    def serialized_size(self, request: ModelRequest) -> int:
        """Mirror the pinned SDK Developer API JSON body without creating a connection."""
        params = types._GenerateContentParameters(
            model=self._model, contents=_contents(request), config=self._config(request, 20),
        )
        body = models._GenerateContentParameters_to_mldev(
            SimpleNamespace(vertexai=False), params, None, params,
        )
        body.pop("config", None)
        data = _common.encode_unserializable_types(_common.convert_to_dict(body))
        return len(json.dumps({k: v for k, v in data.items() if not k.startswith("_")}).encode())

    async def generate(self, request: ModelRequest, *, timeout_seconds: float) -> ModelReply:
        if request.substitutions:
            #The current catalog is approved only for offline scripted evaluation.
            raise ModelError()
        if timeout_seconds < .001:
            raise TimeoutError()
        try:
            config = self._config(request, timeout_seconds)
            response = await self._client.aio.models.generate_content(
                model=self._model, contents=_contents(request), config=config,
            )
            if request.allowed_tools is not None:
                if response is None:
                    return ModelReply(candidate_count=0, part_count=0)
                try:
                    return _decode(response)
                except (AttributeError, TypeError, ValueError):
                    return ModelReply(finish_reason="INVALID")
            return _decode(response)
        except errors.APIError as exc:
            raise ModelError(exc.code in {408, 429, 500, 502, 503, 504}) from None
        except (TimeoutError, ConnectionError, httpx.TransportError):
            raise ModelError(transient=True) from None
        except Exception:
            raise ModelError() from None
