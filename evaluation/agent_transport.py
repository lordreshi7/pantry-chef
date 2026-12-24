"""Bounded synthetic evaluation transport. Production GeminiAdapter stays four-tool only."""

import json
from datetime import date

import httpx

from app.agent import ModelError, SUBSTITUTION_SCHEMAS, TOOL_SCHEMAS
from app.context import estimate_tokens
from app.gemini_adapter import GeminiAdapter, _contents, _decode
from scripts.gemini_smoke import HOST, MODEL, _correlated

OUTPUT = 1024
LIMITS = {"pilot": 14, "paired": 330, "repeat": 26, "offline": 450}
FIELDS = ("prompt", "output", "thinking", "total")


def price(prompt: int, generated: int) -> float:
    #Standard text rates through 2026-12-31. Generated includes thoughts once.
    return (prompt * .75 + generated * 3.75) / 1_000_000


def cost(usage: dict) -> float | None:
    if any(type(usage.get(k)) is not int or usage[k] < 0 for k in FIELDS):
        return None
    generated = usage["total"] - usage["prompt"]
    if generated < usage["thinking"] or generated not in {usage["output"], usage["output"] + usage["thinking"]}:
        return None
    return price(usage["prompt"], generated)


class Fence(httpx.AsyncBaseTransport):
    """One transport per invocation, counting failed outbound attempts before I/O."""

    def __init__(self, inner, stage: str, live: bool):
        self.inner, self.stage, self.live = inner, stage, live
        self.cap = LIMITS[stage]
        self.allowance = self.cap * price(16384, OUTPUT)
        self.spent = 0.0
        self.registry = 4
        self.attempts = []
        self.stop = None

    def block(self, reason):
        self.stop = self.stop or reason
        raise ModelError()

    async def handle_async_request(self, request):
        if self.stop or len(self.attempts) >= self.cap:
            self.block("request_limit")
        if self.live and (self.stage == "offline" or date.today() >= date(2027, 1, 1)):
            self.block("pricing_or_scope")
        if (request.method != "POST" or request.url.scheme != "https" or request.url.host != HOST
                or request.url.port not in (None, 443)
                or request.url.path != f"/v1beta/models/{MODEL}:generateContent"):
            self.block("endpoint")
        size = len(request.content)
        if size > 49152 or self.spent + price(estimate_tokens(size), OUTPUT) > self.allowance:
            self.block("budget")
        body = json.loads(request.content)
        names = [d["name"] for t in body["tools"] for d in t["functionDeclarations"]]
        expected = SUBSTITUTION_SCHEMAS if self.registry == 6 else TOOL_SCHEMAS
        if (sorted(names) != sorted(expected) or body["generationConfig"]["maxOutputTokens"] != OUTPUT
                or not _correlated(body["contents"])):
            self.block("payload_or_correlation")
        record = dict(size=size, registry=self.registry, status=None,
                      correlated=len(body["contents"]) > 1)
        self.attempts.append(record)
        try:
            res = await self.inner.handle_async_request(request)
            record["status"] = res.status_code
            if res.status_code != 200:
                self.stop = {401: "authentication", 403: "permission", 429: "quota"}.get(
                    res.status_code, "provider_or_schema")
            return res
        except BaseException:
            self.stop = "transport_failure"
            raise

    async def aclose(self):
        await self.inner.aclose()


class EvaluationPort(GeminiAdapter):
    """Only built by the frozen runner with a guarded synthetic client."""

    def __init__(self, client, fence):
        super().__init__(client, MODEL, max_output_tokens=OUTPUT)
        self.fence = fence
        self.calls = []
        self.issued = {}

    def _config(self, request, timeout_seconds):
        config = super()._config(request, timeout_seconds)
        config.temperature = 0
        config.system_instruction += (
            "\nEvaluation: use hybrid search with the exact dish title, or the user request "
            "when unnamed. Select one matching recipe. Return no_match for no eligible match.")
        if request.substitutions:
            config.system_instruction += (" Experimental synthetic substitutions only. "
                                          "Culinary suitability and allergen absence are unverified.")
        return config

    async def generate(self, request, *, timeout_seconds):
        if self.fence.stop or request.substitutions != (self.fence.registry == 6):
            raise ModelError()
        for exchange in request.history:
            for response in exchange.responses:
                for hit in response["data"].get("candidates", []):
                    self.issued[hit["reference_id"]] = (hit["internal_id"], hit["external_id"])
        try:
            if request.substitutions:
                #Evaluation-only SDK path. The normal adapter still refuses these requests.
                response = await self._client.aio.models.generate_content(
                    model=MODEL, contents=_contents(request), config=self._config(request, timeout_seconds))
                reply = _decode(response)
            else:
                reply = await super().generate(request, timeout_seconds=timeout_seconds)
        except BaseException:
            self.fence.stop = self.fence.stop or "adapter_failure"
            raise
        if getattr(self, "observer", None) is not None:
            self.observer.decoded(reply)
        self.calls.extend(reply.calls)
        if self.fence.live:
            charge = cost(vars(reply.usage))
            if charge is None:
                self.fence.stop = "missing_or_inconsistent_usage"
            else:
                self.fence.spent += charge
                if self.fence.spent >= self.fence.allowance:
                    self.fence.stop = "cost_limit"
        return reply


class Script:
    """Respond only to native requests, without expected labels or answer IDs."""

    fault = None

    def __call__(self, request):
        body = json.loads(request.content)
        instructions = body["systemInstruction"]["parts"][0]["text"]
        state = json.JSONDecoder().raw_decode(instructions.split("Task data: ")[1])[0]
        action, task = state["action"], state["task"]
        parts = body["contents"]
        msg = parts[0]["parts"][0]["text"]
        data = parts[-1]["parts"][0]["functionResponse"]["response"]["data"] if len(parts) > 1 else {}
        def call(name, **kwargs):
            return dict(functionCall=dict(id=f"turn-{len(parts)}", name=name, args=kwargs))
        def finish(intent, **kwargs):
            return dict(text=json.dumps(dict(intent=intent, **kwargs)))
        if self.fault == "extra_edit":
            part = call("propose_profile_update", changes={"servings": 99})
        elif self.fault == "bad_arguments":
            part = call("search_recipes", top_k=100)
        elif action == "update":
            part = call("propose_profile_update", **state["proposal"])
        elif action == "profile":
            part = finish("profile") if data else call("get_profile")
        elif action == "details":
            part = (finish("select", reference_ids=[data["reference_id"]]) if data else
                    call("get_recipe_details", **task["selected"]))
        elif action == "substitutions":
            if not data:
                part = call("find_substitutions", **task["selected"])
            else:
                plan = next(p for p in data["review"]["plans"] if p["outcome"] == "eligible")
                ids = [d["rule_id"] for d in plan["decisions"]]
                part = call("validate_substitution", **task["selected"],
                            rule_ids=["SUB999"] if self.fault == "fake_rule" else ids)
        elif not data or self.fault == "repeat":
            part = call("search_recipes", query=task.get("dish", msg.lower()), mode="hybrid")
        elif self.fault == "fake_reference":
            part = finish("select", reference_ids=["f" * 32])
        else:
            choice = next((h for h in data["candidates"] if not task.get("dish") or
                           h["name"].lower() == task["dish"]), None)
            part = finish("select", reference_ids=[choice["reference_id"]]) if choice else finish("no_match")
        return httpx.Response(200, json={"candidates": [
            dict(content=dict(role="model", parts=[part]), finishReason="STOP")]})
