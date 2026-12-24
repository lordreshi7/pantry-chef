"""Opt-in Gemini compatibility check using synthetic recipes and no persistent services."""

import argparse
import asyncio
import json
import logging
from contextlib import nullcontext
from dataclasses import asdict, replace
from time import monotonic

import httpx
from google import genai
from google.genai import types

from app import config
from app.agent import AgentLimits, ChefAgent, ModelReply, ModelRequest, TOOL_SCHEMAS
from app.gemini_adapter import GeminiAdapter
from app.retrieval import retrieve
from app.schemas import StoredRecipe, UserProfile
from app.session import ChefSession
from app.tools import ToolDispatcher


MODEL = "gemini-3.8-flash"
MAX_REQUESTS = 12
MAX_BYTES = 18_000
OUTPUT = 512
HOST = "generativelanguage.googleapis.com"
SCENARIOS = (
    ("profile", "show my profile", 3,
     'Call get_profile once. After its response return {"intent":"profile"}.'),
    ("recipe", "recommend rice", 6,
     'Call search_recipes with mode structured. After its response call get_recipe_details '
     'in a separate round with the returned reference_id and internal_id. After details return '
     '{"intent":"select","reference_ids":["<issued reference_id>"]} using the real reference.'),
    ("proposal", "add a milk allergy", 3,
     'Call propose_profile_update once with {"add":{"allergies":["milk"]}}. Never confirm.'),
)


class SyntheticBook:
    """Supply exactly one deterministic record, without opening a database or index."""

    source = "a" * 64

    def __init__(self) -> None:
        self.detail_reads = 0
        self.row = StoredRecipe(internal_id=1, allergen_absence_confirmed=False, recipe={
            "id": "R001", "name": "Rice", "servings": 1,
            "source": {"source_type": "pdf", "source_name": "Synthetic fixture"},
            "prep_time_mins": 1, "cook_time_mins": 0,
            "ingredients": [{"name": "rice", "quantity": 1, "unit": "g"}],
            "steps": [{"step_number": 1, "instruction": "Serve rice."}],
        })

    def list_stored_recipes(self, *, identity: str) -> list[StoredRecipe]:
        return [self.row] if identity == self.source else []

    def get_stored_by_source(self, identity: str, external_id: str) -> StoredRecipe | None:
        self.detail_reads += 1
        return self.row if (identity, external_id) == (self.source, "R001") else None

    def search(self, rows, query, timings) -> dict[int, float]:
        return {1: .8}


def _correlated(contents: list[dict]) -> bool:
    """Check the actual serialized call/response sequence, including optional IDs."""
    pending = []
    for content in contents:
        for part in content.get("parts", []):
            if "functionCall" in part:
                call = part["functionCall"]
                pending.append((call["name"], call.get("id")))
            if "functionResponse" in part:
                response = part["functionResponse"]
                if not pending or pending.pop(0) != (response["name"], response.get("id")):
                    return False
    return not pending


class GuardedTransport(httpx.AsyncBaseTransport):
    """Count each outbound POST before I/O, including failures. Never record headers."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self.inner = inner
        self.attempts: list[dict] = []
        self.blocked = None

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if len(self.attempts) >= MAX_REQUESTS:
            self.blocked = "request_limit"
        elif (request.method != "POST" or request.url.scheme != "https"
              or request.url.host != HOST or request.url.port not in (None, 443)
              or request.url.path != f"/v1beta/models/{MODEL}:generateContent"):
            self.blocked = "unexpected_endpoint"
        elif len(request.content) > MAX_BYTES:
            self.blocked = "payload_limit"
        else:
            body = json.loads(request.content)
            names = [d["name"] for t in body["tools"] for d in t["functionDeclarations"]]
            if (sorted(names) != sorted(TOOL_SCHEMAS)
                    or body["generationConfig"].get("maxOutputTokens") != OUTPUT
                    or not _correlated(body["contents"])):
                self.blocked = "invalid_payload"
        if self.blocked:
            raise RuntimeError(self.blocked)
        attempt = dict(input_bytes=len(request.content), status="transport_error")
        self.attempts.append(attempt)
        start = monotonic()
        try:
            response = await self.inner.handle_async_request(request)
            attempt["status"] = response.status_code
            return response
        finally:
            attempt["latency_ms"] = round((monotonic() - start) * 1000, 2)

    async def aclose(self) -> None:
        await self.inner.aclose()


def _safe_arguments(arguments: dict) -> dict:
    """Report only recognized synthetic values. Never print reference tokens."""
    allowed = {
        "mode": ("structured", "semantic", "hybrid"),
        "query": ("rice", "Rice", "recommend rice", ""),
        "internal_id": (1,), "top_k": (1, 2, 3, 4, 5), "cook_now": (True, False),
        "add": ({"allergies": ["milk"]},), "constraints": (None, {}),
    }
    return {key if key in allowed or key == "reference_id" else "other":
            value if value in allowed.get(key, ()) else "[redacted]"
            for key, value in arguments.items()}


class Probe:
    """Record provider decisions separately from internal detail verification."""

    def __init__(self, adapter: GeminiAdapter, instruction: str) -> None:
        self.adapter = adapter
        self.instruction = instruction
        self.rounds: list[dict] = []

    async def generate(self, request: ModelRequest, *, timeout_seconds: float) -> ModelReply:
        request = replace(request, system_instruction=request.system_instruction + "\n" + self.instruction)
        record = dict(calls=[], usage=None, finish="provider_error", error=None)
        self.rounds.append(record)
        start = monotonic()
        try:
            reply = await self.adapter.generate(request, timeout_seconds=timeout_seconds)
            record.update(calls=[c.name if c.name in TOOL_SCHEMAS else "unknown" for c in reply.calls],
                          arguments=[_safe_arguments(c.arguments) for c in reply.calls],
                          usage=asdict(reply.usage), finish=reply.finish_reason)
            return reply
        except asyncio.CancelledError:
            record["error"] = "cancelled_or_timed_out"
            raise
        except Exception:
            record["error"] = "generation_failed"
            raise
        finally:
            record["latency_ms"] = round((monotonic() - start) * 1000, 2)


async def run_scenarios(client, transport: GuardedTransport) -> dict:
    adapter = GeminiAdapter(client, MODEL, max_output_tokens=OUTPUT)
    results = []
    for name, message, limit, instruction in SCENARIOS:
        book = SyntheticBook()
        session = ChefSession(book.source, UserProfile(pantry=[dict(name="rice", quantity=1, unit="g")]))
        original = session.snapshot()
        tools = ToolDispatcher(session, lambda: nullcontext(book),
                               lambda *a, **kw: retrieve(*a, index=book, **kw))
        probe = Probe(adapter, instruction)
        limits = AgentLimits(max_model_requests=limit, max_retries=0)
        start = len(transport.attempts)
        result = await ChefAgent(probe, tools, limits, historical_protocol=True).run_turn(message)
        attempts = transport.attempts[start:]
        batches = [r["calls"] for r in probe.rounds]
        successful = (session.snapshot() == original and not transport.blocked
                      and len(attempts) == len(batches) and all(a["status"] == 200 for a in attempts)
                      and result.metrics.termination_reason != "deterministic_fallback"
                      and all(r["usage"] and all(r["usage"][key] is not None
                                                 for key in ("prompt", "output", "total"))
                              for r in probe.rounds))
        if name == "profile":
            verified = (result.status == "success" and result.profile == original
                        and ["get_profile"] in batches and batches[-1] == [])
        elif name == "recipe":
            verified = (result.status == "success" and len(result.recipes) == 1
                        and result.recipes[0].internal_id == 1 and batches[-1] == []
                        and any("search_recipes" in batches[i] and "get_recipe_details" in batches[j]
                                for i in range(len(batches)) for j in range(i + 1, len(batches))))
        else:
            proposal = result.pending_proposal
            verified = (result.status == "confirmation_required" and proposal is not None
                        and session.pending_update() == proposal
                        and proposal.proposed_profile.allergies == ["milk"])
        native_details = sum(b.count("get_recipe_details") for b in batches)
        results.append(dict(scenario=name, status=result.status, passed=bool(successful and verified),
                            rounds=probe.rounds, attempts=attempts, metrics=result.metrics.model_dump(),
                            confirmed_unchanged=session.snapshot() == original,
                            model_detail_calls=native_details,
                            internal_detail_calls=max(0, book.detail_reads - native_details)))
        if not results[-1]["passed"]:
            break
    return dict(model=MODEL, passed=len(results) == 3 and all(r["passed"] for r in results),
                requests=len(transport.attempts), blocked=transport.blocked, results=results)


async def execute(key: str, inner: httpx.AsyncBaseTransport) -> dict:
    transport = GuardedTransport(inner)
    async with httpx.AsyncClient(transport=transport, follow_redirects=False, trust_env=False) as http:
        options = types.HttpOptions(
            httpx_async_client=http, retry_options=types.HttpRetryOptions(attempts=1),
            base_url="https://" + HOST, api_version="v1beta", timeout=20000,
        )
        with genai.Client(api_key=key, vertexai=False, http_options=options) as client:
            return await run_scenarios(client, transport)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Send synthetic requests after approval")
    if not parser.parse_args().live:
        print("Offline by default. No Gemini requests sent.")
        return 0
    logging.disable(logging.CRITICAL)
    if config.GEMINI_MODEL != MODEL or not config.GEMINI_API_KEY or genai.__version__ != "2.34.0":
        print("Model, key or SDK preflight failed.")
        return 2
    try:
        report = asyncio.run(execute(config.GEMINI_API_KEY, httpx.AsyncHTTPTransport(retries=0)))
    except Exception:
        print("Smoke test failed during setup or execution.")
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
