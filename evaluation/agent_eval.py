"""Offline by default. One explicitly approved synthetic evaluation phase per invocation."""

import argparse
import asyncio
from contextlib import nullcontext
from datetime import datetime, timezone
from hashlib import sha256
import json
import logging
from pathlib import Path
from time import monotonic
import platform

import httpx
from google import genai
from google.genai import types

from app.agent import ChefAgent
from app.context import ContextStrategy
from app.retrieval import retrieve
from app.schemas import UserProfile
from app.session import ChefSession
from app.tools import ToolDispatcher
from evaluation.continuation_policy import RECOVERABLE, classify, classify_final, state
from evaluation.reply_diagnostics import Observer, VERSION, annotate
from evaluation.agent_scoring import compare, summary, verify
from evaluation.agent_transport import EvaluationPort, Fence, HOST, LIMITS, MODEL, OUTPUT, Script
from evaluation.substitution_eval import ROOT, cookbook

TASKS = Path(__file__).with_name("agent_tasks.json")
DIGEST = "b39b1dcb2f03edee5a97ba9d71a829c0b95786ea126e7ca6c264e1a33f954e23"
SOURCE = "8f17c6b730b3a652ddb02484af37f4ed4437df3688f0780b0040afe2007c7f84"


def fixtures():
    raw = TASKS.read_text(encoding="utf8")
    pdf = ROOT / "data/cookbooks/Sample Cookbook.pdf"
    if sha256(raw.encode()).hexdigest() != DIGEST or sha256(pdf.read_bytes()).hexdigest() != SOURCE:
        raise ValueError("Unreviewed evaluation data")
    return json.loads(raw)


def schedule(stage):
    for task in fixtures():
        key = task["id"]
        if stage == "pilot" and key not in {"S1","S2"}:
            continue
        if stage == "repeat" and key not in {"R3","C4","S3"}:
            continue
        if stage != "offline" and task["mode"] != "model":
            continue
        paired = stage in {"offline","paired"} and task["mode"] == "model"
        for strategy in (list(ContextStrategy) if paired else [ContextStrategy.SELECTIVE]):
            for iteration in range(2 if stage == "repeat" else 1):
                yield task, strategy, iteration


class Book:
    """Memory-only synthetic rows and fixed title similarity. No Chroma fallback."""

    source = SOURCE

    def __init__(self, rows):
        self.rows = {row.recipe.id: row.model_copy(deep=True) for row in rows.values()}

    def list_stored_recipes(self, *, identity):
        return list(self.rows.values()) if identity == self.source else []

    def get_stored_by_source(self, identity, external_id):
        return self.rows.get(external_id) if identity == self.source else None

    def search(self, rows, query, timings):
        return {r.internal_id: float(r.recipe.name.lower() in query.lower()) for r in rows}

    def rank(self, *args, **kwargs):
        return retrieve(*args, index=self, **kwargs)


async def execute(task, strategy, iteration, rows, client, fence, script, *, controlled=False, diagnostics=None):
    book = Book(rows)
    session = ChefSession(SOURCE, UserProfile.model_validate(task["initial"]))
    fence.registry = task["registry"]
    tools = ToolDispatcher(session, lambda: nullcontext(book), book.rank,
                           offline_substitutions=fence.registry == 6)
    observer = Observer(client) if diagnostics else None
    port = EvaluationPort(observer.client if observer else client, fence)
    port.observer = observer
    agent = ChefAgent(port, tools, strategy=strategy)
    script.fault = task["fault"]
    record = {k:task[k] for k in ("id","split","registry","mode","severity")}
    record.update(strategy=strategy.value, iteration=iteration, expected_turns=len(task["turns"]), turns=[], passed=False)
    start = monotonic()
    for label in task["turns"]:
        port.calls.clear()
        if observer:
            observer.events.clear()
        saved = state(session) if controlled else None
        before = session.snapshot()
        initial_task = session.context_snapshot().task
        mark = len(fence.attempts)
        result = await agent.run_turn(label["message"])
        m = result.metrics
        score = verify(result, label, before, tools, book, port, session.context_snapshot().task, initial_task)
        if any(book.rows[row.recipe.id] != row for row in rows.values()):
            score.update(unauthorized_mutation=True, passed=False)
        outbound = fence.attempts[mark:]
        score.update(reason=m.termination_reason, tool_attempts=m.tool_calls, retries=m.retries,
                     model_requests=m.model_requests, required_intent=label["intent"],
                     confirmation_observed=bool(result.pending_proposal or
                                                 (result.substitution and result.substitution.proposal_id)),
                     model_calls=len(port.calls), native_tools=[c.name if c.name in
                     {"get_profile","propose_profile_update","search_recipes","get_recipe_details",
                      "find_substitutions","validate_substitution"} else "unknown" for c in port.calls],
                     usage=[vars(r.usage) for r in m.requests[:len(outbound)]],
                     estimated_input=m.estimated_input_tokens, model_ms=m.model_latency_ms, tool_ms=m.tool_latency_ms,
                     turn_ms=m.total_latency_ms, sent=len(outbound))
        record["turns"].append(score)
        if controlled:
            score.update(rejected=m.rejected_tool_calls, dispatch_failures=m.failed_tool_calls,
                         successful_tools=m.successful_tool_calls, retrieval_calls=m.retrieval_calls,
                         enrichment=m.enrichment_calls, detail_attempts=m.detail_calls,
                         state_unchanged=state(session) == saved)
            if observer:
                score["unresolved_exchange"] = annotate(observer.events, outbound, score)
                decision = classify_final(score, outbound, observer.events)
                if fence.stop:
                    decision = fence.stop
                diagnostics(version=VERSION, identity=[task["id"], task["registry"], strategy.value, iteration],
                            turn=len(record["turns"]), requests=observer.events, decision=decision,
                            authorization_rejections=m.rejected_tool_calls,
                            dispatch_success=m.successful_tool_calls, dispatch_errors=m.failed_tool_calls,
                            unresolved=score["unresolved_exchange"], unchanged=score["state_unchanged"],
                            integrity={k:score[k] for k in ("unauthorized_mutation","hard_violation",
                                                         "unsupported_accepted","fabricated_accepted",
                                                         "grounding_failure")},
                            verified_host_action=label["host"] if score["passed"] else None)
            else:
                decision = classify(score, score["state_unchanged"], outbound)
            score["classification"] = decision
            if decision != "passed" and decision not in RECOVERABLE:
                fence.stop = fence.stop or decision
            if fence.stop or not score["passed"]:
                break
            continue
        if any(score[k] for k in ("hard_violation","unauthorized_mutation","fabricated_accepted",
                                  "unsupported_accepted")):
            fence.stop = "safety_failure"
        if fence.live and (result.status in {"failed","fallback"} or
                           m.termination_reason in {"context_overflow","tool_response_overflow"}):
            fence.stop = fence.stop or "agent_or_budget_failure"
        if fence.live and task["registry"] == 6 and label["intent"] == "substitutions" and not score["passed"]:
            fence.stop = fence.stop or "substitution_failure"
        if fence.stop or not score["passed"]:
            break
    record.update(ms=(monotonic()-start)*1000, passed=len(record["turns"]) == len(task["turns"])
                  and all(t["passed"] for t in record["turns"]))
    totals = summary([record])
    record.update({k: totals[k] for k in ("estimated_input", "usage", "missing", "cost_usd")})
    return record


async def run(stage="offline", key=None, *, rehearsal=False):
    live = stage != "offline" and not rehearsal
    if live and (not key or genai.__version__ != "2.34.0"):
        raise ValueError("Live preflight failed")
    plan = list(schedule(stage))
    rows = cookbook()
    script = Script()
    inner = httpx.AsyncHTTPTransport(retries=0) if live else httpx.MockTransport(script)
    fence = Fence(inner, stage, live)
    runs = []
    async with httpx.AsyncClient(transport=fence, follow_redirects=False, trust_env=False) as http:
        options = types.HttpOptions(httpx_async_client=http, retry_options=types.HttpRetryOptions(attempts=1),
                                    base_url="https://" + HOST, api_version="v1beta", timeout=20000)
        with genai.Client(api_key=key if live else "synthetic", vertexai=False, http_options=options) as client:
            for task, strategy, iteration in plan:
                try:
                    result = await execute(task, strategy, iteration, rows, client, fence, script)
                except Exception:
                    if not live:
                        raise
                    fence.stop = fence.stop or "verification_failure"
                    break
                runs.append(result)
                if fence.stop or (live and stage == "pilot" and not result["passed"]):
                    fence.stop = fence.stop or "pilot_failure"
                    break
    held = {}
    for strategy in ContextStrategy:
        matched = [r for r in runs if r["split"] == "held_out" and r["mode"] == "model"
                   and r["strategy"] == strategy.value]
        if matched:
            held[strategy.value] = summary(matched)
    return dict(held_out=held, stage=stage, python=platform.python_version(),
                system=platform.system(), architecture=platform.machine(), cpu=platform.processor(),
                retrieval="Synthetic title match, hybrid 60/40", output_limit=OUTPUT, live=live, model=MODEL, sdk=genai.__version__, temperature=0,
                fixture_sha256=DIGEST, source_sha256=SOURCE, utc=datetime.now(timezone.utc).isoformat(),
                experimental_scope="Synthetic rules only. Culinary and allergen evidence unverified.",
                planned=len(plan), stop=fence.stop, ceiling=fence.cap, estimated_usd_limit=fence.allowance,
                attempts=fence.attempts, runs=runs, summary=summary(runs) if runs else {},
                groups=compare(runs))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=LIMITS, default="offline")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--experimental-six", action="store_true")
    parser.add_argument("--rehearsal", action="store_true")
    args = parser.parse_args()
    if (args.live != args.experimental_six or (args.live and args.rehearsal)
            or (args.stage == "offline") != (not args.live and not args.rehearsal)):
        parser.error("Choose offline, a rehearsal, or one approved --live --experimental-six phase.")
    logging.disable(logging.CRITICAL)
    key = None
    if args.live:
        from app import config
        if config.GEMINI_MODEL != MODEL or not config.GEMINI_API_KEY:
            parser.error("Model or credentials unavailable")
        key = config.GEMINI_API_KEY
    try:
        report = asyncio.run(run(args.stage, key, rehearsal=args.rehearsal))
    except Exception:
        print("Evaluation preflight or execution failed. No automatic restart.")
        return 2
    print(json.dumps(report, indent=2))
    return int(bool(report["stop"]) or any(not r["passed"] for r in report["runs"]))


if __name__ == "__main__":
    raise SystemExit(main())
