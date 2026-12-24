"""Metadata only. Observe the SDK envelope before the existing adapter decodes it."""

from time import monotonic
from types import SimpleNamespace

from google.genai import types
from pydantic import ValidationError

from app.agent import Selection


VERSION = "4E.2"
KNOWN = {"text", "function_call", "thought", "thought_signature"}


def category(value):
    if value is None:
        return None
    name = getattr(value, "name", None)
    return name if name in {"STOP", "MAX_TOKENS", "SAFETY", "RECITATION", "LANGUAGE",
                            "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "MALFORMED_FUNCTION_CALL",
                            "UNEXPECTED_TOOL_CALL", "IMAGE_SAFETY", "MODEL_ARMOR", "OTHER"} else "OTHER"


def inspect_response(response):
    feedback = response.prompt_feedback
    candidates = response.candidates or []
    one = candidates[0] if len(candidates) == 1 else None
    content = one.content if one else None
    parts = content.parts or [] if content else []
    finish = category(one.finish_reason) if one else None
    calls = [p.function_call for p in parts if p.function_call is not None]
    complete = all(c.name and not c.partial_args and not c.will_continue for c in calls)
    visible = [p.text for p in parts if p.text and not p.thought]
    ambiguous = bool(one and (one.continuation_token or one.model_extra)) or bool(response.model_extra)
    ambiguous |= bool(feedback and (feedback.model_extra or feedback.block_reason_message))
    kinds = []
    for p in parts:
        fields = {k for k in types.Part.model_fields if getattr(p, k, None) is not None}
        other = fields - KNOWN
        kinds.append(sorted(other | ({"function_call"} if p.function_call else set())
                            | ({"thought"} if p.thought else {"text"} if p.text is not None else set())))
        ambiguous |= bool(other or p.model_extra or (p.thought and p.function_call)
                          or (p.function_call and p.function_call.model_extra))
    ambiguous |= bool(calls and visible) or bool(content and (content.model_extra or content.role not in ("model", None)))
    discarded = ambiguous or not complete or len(candidates) != 1 or bool(
        parts and finish not in (None, "STOP"))
    counts = response.usage_metadata
    usage = dict(prompt=counts.prompt_token_count, output=counts.candidates_token_count,
                 thinking=counts.thoughts_token_count, total=counts.total_token_count) if counts else None
    return dict(provider_usage=usage, finish=finish, block=category(feedback.block_reason) if feedback else None,
                blocked=any(r.blocked for c in candidates for r in c.safety_ratings or [])
                or bool(feedback and any(r.blocked for r in feedback.safety_ratings or [])),
                candidates=len(candidates), content=content is not None, parts=kinds,
                explicit_parts=content is not None and content.parts is not None,
                visible_chars=sum(map(len, visible)), calls=len(calls), complete=complete,
                ambiguous=ambiguous, discarded=discarded)


class Observer:
    """Wrap only the evaluation client's asynchronous generation method."""

    def __init__(self, client):
        self.send = client.aio.models.generate_content
        self.client = SimpleNamespace(aio=SimpleNamespace(models=self))
        self.events = []

    async def generate_content(self, **kwargs):
        event = dict(ordinal=len(self.events)+1, output_limit=kwargs["config"].max_output_tokens,
                     syntax="not_applicable", schema="not_applicable", decoded=False)
        self.events.append(event)
        start = monotonic()
        try:
            response = await self.send(**kwargs)
            event.update(inspect_response(response))
            return response
        finally:
            event["latency_ms"] = (monotonic()-start)*1000

    def decoded(self, reply):
        event = self.events[-1]
        event.update(decoded=True, adapter_finish=reply.finish_reason if reply.finish_reason in
                     {event["finish"], "INVALID", None} else "OTHER", usage=vars(reply.usage),
                     decoded_calls=len(reply.calls), decoded_chars=len(reply.text or ""))
        if reply.finish_reason == "STOP" and reply.provider_content is not None:
            expected = "".join(p.text for p in reply.provider_content.parts if p.text and not p.thought)
            event["faithful"] = expected == (reply.text or "")
        else:
            event["faithful"] = False
        if reply.calls or reply.finish_reason not in (None, "STOP"):
            return
        if not reply.text:
            event["syntax"] = "empty"
            return
        try:
            Selection.model_validate_json(reply.text)
        except ValidationError as exc:
            errors = exc.errors(include_input=False, include_context=False, include_url=False)
            if any(e["type"] == "json_invalid" for e in errors):
                event["syntax"] = "invalid"
            else:
                event.update(syntax="valid", schema="invalid",
                             schema_errors=sorted({e["type"] for e in errors}))
        else:
            event.update(syntax="valid", schema="valid")


def annotate(events, attempts, score):
    for e, a in zip(events, attempts):
        e.update(http_status=a["status"], correlated=a["correlated"])
    #Prior native calls must have a correlated response in the next POST.
    pending = any(e.get("calls", 0) and not nxt.get("correlated")
                  for e, nxt in zip(events, events[1:]))
    last = events[-1].get("calls", 0) if events else 0
    #Only one denied terminal call or a verified application terminal action closes locally.
    if last:
        pending |= not (last == 1 and (score["rejected"] == 1 or
                        (score["passed"] and score["status"] in {"confirmation_required", "no_match"})))
    return pending
