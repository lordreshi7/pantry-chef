"""4F independent validation. Offline by default. No resume path."""
import argparse
import asyncio
from contextlib import nullcontext
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from math import ceil
import os
from statistics import median
from time import monotonic

import httpx
from google import genai
from google.genai import types

from app.agent import ChefAgent, AgentLimits, SUBSTITUTION_SCHEMAS
from app.context import ContextStrategy, estimate_tokens
from app.gemini_adapter import GeminiAdapter, _contents, _decode
from app.schemas import UserProfile
from app.session import ChefSession, ProfilePatch
from app.tools import ToolDispatcher, TemporaryConstraints
from evaluation.agent_eval import Book, SOURCE, fixtures
from evaluation.agent_resume import sealed_prefix
from evaluation.agent_scoring import call_scores
from evaluation.agent_transport import Script, HOST, MODEL, OUTPUT, cost, price
from evaluation.continuation_policy import state
from evaluation.reply_diagnostics import inspect_response
from evaluation.substitution_eval import ROOT, cookbook
from scripts.gemini_smoke import _correlated

REPORTS = ROOT / "reports"
DATA = ROOT / "evaluation/reliability_holdout.json"
DIGEST = "3325cf16cc8bdfb76df8745ac59f021b29c7ad62f110a1874a2669de1bd46550"
LIMIT = 36
ALLOWANCE = .580608
SEARCH, DETAIL = "search_recipes", "get_recipe_details"
UPDATE, FIND, VALIDATE = "propose_profile_update", "find_substitutions", "validate_substitution"


def require(ok, reason="integrity"):
    if not ok:
        raise ValueError(reason)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def preflight():
    sealed_prefix()
    proof = json.loads((REPORTS / "4E-final-offline-verification.json").read_text())
    closure = json.loads((REPORTS / "4E-closure-summary.json").read_text())
    require(all(digest(ROOT / k) == v for k, v in proof["files"].items()))
    require(all(digest(REPORTS / k) == v for k, v in closure["source_files"].items()))
    require(digest(ROOT / "data/cookbooks/Sample Cookbook.pdf") == SOURCE)
    require(MODEL == "gemini-3.8-flash" and OUTPUT == 1024 and genai.__version__ == "2.34.0")
    require(abs(price(16384, OUTPUT) * LIMIT - ALLOWANCE) < 1e-10)
    raw = DATA.read_text(encoding="utf8")
    require(sha256(raw.encode()).hexdigest() == DIGEST)
    tasks = json.loads(raw)
    prior = {t["message"].casefold() for c in fixtures() for t in c["turns"]}
    require([c["id"] for c in tasks] == [k + str(i) for k in "RCNPSI" for i in (41, 42)])
    require(sum(len(c["messages"]) for c in tasks) == 18)
    require(sum(sum(c["request_caps"]) for c in tasks) == LIMIT)
    for c in tasks:
        require(c["messages"][0].casefold() not in prior)
        require(len(c["messages"]) == len(c["request_caps"]) == len(c["scoring"]["outcomes"]))
        UserProfile.model_validate(c["initial"])
    files = [*sorted((ROOT / "app").glob("*.py")), *sorted((ROOT / "evaluation").glob("*.py")),
             ROOT / "scripts/gemini_smoke.py", ROOT / "data/substitutions.json", DATA,
             ROOT / "evaluation/RELIABILITY.md"]
    return tasks, {str(p.relative_to(ROOT)): digest(p) for p in files}


class Journal:
    def __init__(self, stream=None):
        self.stream = stream

    def __call__(self, event, **data):
        if self.stream:
            record = dict(event=event, utc=datetime.now(timezone.utc).isoformat(), **data)
            self.stream.write(json.dumps(record, allow_nan=False) + "\n")
            self.stream.flush()
            os.fsync(self.stream.fileno())


class MockProvider:
    def __init__(self, fault=None):
        self.script = Script()
        self.script.fault = fault

    def __call__(self, request):
        body = self.script(request).json()
        body["usageMetadata"] = dict(promptTokenCount=100, candidatesTokenCount=20,
                                     thoughtsTokenCount=10, totalTokenCount=130)
        return httpx.Response(200, json=body)


class Guard(httpx.AsyncBaseTransport):
    def __init__(self, inner, journal, live=False):
        self.inner, self.log, self.live = inner, journal, live
        self.attempts = []
        self.spent = 0.
        self.stop = None
        self.allowed = None

    def block(self, reason):
        self.stop = self.stop or reason
        raise ValueError(self.stop)

    async def handle_async_request(self, request):
        if self.stop or self.allowed is None:
            self.block("unexpected_request")
        size = len(request.content)
        if (len(self.attempts) >= LIMIT or len(self.attempts) >= self.end or size > 49152
                or self.spent + price(estimate_tokens(size), OUTPUT) > ALLOWANCE):
            self.block("budget")
        if (request.method != "POST" or request.url.scheme != "https" or request.url.host != HOST
                or request.url.port not in (None, 443) or request.url.path != f"/v1beta/models/{MODEL}:generateContent"):
            self.block("endpoint")
        body = json.loads(request.content)
        cfg = body["generationConfig"]
        names = tuple(d["name"] for t in body.get("tools", []) for d in t["functionDeclarations"])
        if (names != self.allowed or cfg.get("maxOutputTokens") != OUTPUT or cfg.get("temperature") != 0
                or cfg.get("candidateCount") != 1 or cfg.get("thinkingConfig") not in (
                    {"include_thoughts":False, "thinking_level":"LOW"},
                    {"includeThoughts":False, "thinkingLevel":"LOW"}) or not _correlated(body["contents"])
                or len(body["contents"]) != self.depth * 2 + 1
                or body["contents"][0]["parts"][0]["text"] != self.message):
            self.block("wire_contract")
        self.allowed = None
        item = dict(index=len(self.attempts)+1, size=size, declared=names, correlated=self.depth > 0,
                    status=None, usd=None)
        self.attempts.append(item)
        self.log("attempt", **item)
        try:
            response = await self.inner.handle_async_request(request)
            item["status"] = response.status_code
            if response.status_code != 200:
                self.stop = {401:"authentication", 403:"permission", 429:"quota"}.get(
                    response.status_code, "provider_or_schema")
            return response
        except BaseException:
            self.stop = self.stop or "transport"
            raise
        finally:
            self.log("http", index=item["index"], status=item["status"])

    async def aclose(self):
        await self.inner.aclose()


class Port(GeminiAdapter):
    """Use the production config, with synthetic-only substitution access."""
    def __init__(self, client, guard):
        super().__init__(client, MODEL, max_output_tokens=OUTPUT)
        self.guard = guard
        self.calls = []
        self.issued = {}

    async def generate(self, request, *, timeout_seconds):
        g = self.guard
        n = len(g.attempts)
        depth = n - g.start
        if (g.stop or not 0 < timeout_seconds <= 20 or depth >= len(g.stages)
                or request.allowed_tools != g.stages[depth] or len(request.history) != depth
                or request.substitutions != g.experimental):
            g.block("stage")
        for exchange in request.history:
            for response in exchange.responses:
                for hit in response["data"].get("candidates", []):
                    self.issued[hit["reference_id"]] = (hit["internal_id"], hit["external_id"])
        g.allowed, g.depth = request.allowed_tools, depth
        try:
            res = await self._client.aio.models.generate_content(
                model=MODEL, contents=_contents(request), config=self._config(request, timeout_seconds))
            reply = _decode(res)
            if len(g.attempts) != n+1:
                g.block("accounting")
            record = g.attempts[-1]
            info = inspect_response(res)
            charge = cost(vars(reply.usage))
            record.update(info, usd=charge)
            g.log("usage", **record)
            if charge is None:
                g.block("incomplete_usage")
            g.spent += charge
            if g.spent > ALLOWANCE:
                g.block("budget")
            if info["blocked"] or info["block"] or info["ambiguous"] or not info["complete"]:
                g.block("blocked_or_ambiguous")
            if info["calls"] != len(reply.calls):
                g.block("unresolved_exchange")
            self.calls.extend(reply.calls)
            return reply
        except BaseException:
            g.stop = g.stop or "adapter_or_timeout"
            raise
        finally:
            g.allowed = None

def oracle(case, i, book):
    label = case["scoring"]
    host = label["host"] or {}
    kind = case["id"][0]
    target = label["outcomes"][i].split(":")
    pair = {"reference_id":"$issued"}
    filters = {}
    if kind != "P":
        filters["max_cooking_time_mins"] = int(case["messages"][0].split()[-2])
    goal = dict(acceptable=[], constraints=filters, sequences=[[]], arguments={}, status=target[0])
    if target[0] == "failed":
        goal["reason"] = target[1]
    elif len(target) > 1:
        goal["acceptable"] = [target[1]]
    if kind == "P":
        goal.update(sequences=[[UPDATE]], arguments={UPDATE:next(iter(host.values()))})
    elif not i:
        text = case["messages"][0].casefold()
        titles = [r.recipe.name.casefold() for r in book.rows.values() if r.recipe.name.casefold() in text]
        require(len(titles) == 1)
        goal.update(sequences=[[SEARCH]], arguments={SEARCH:dict(query_in=[text,*titles],
                    top_k_in=list(range(1,6)), mode="hybrid")})
        if goal["acceptable"]:
            require(book.rows[target[1]].recipe.name.casefold() == titles[0])
            goal["sequences"].append([SEARCH,DETAIL])
            goal["arguments"][DETAIL] = pair
    elif kind == "S":
        goal.update(sequences=[[FIND,VALIDATE]], acceptable=[label["outcomes"][0].split(":")[1]],
                    arguments={FIND:pair, VALIDATE:dict(pair,rule_ids=next(iter(host.values())))})
    return goal


def verify_host(case, i, tools, result, before, goal, log):
    session = tools.session
    host = case["scoring"]["host"] or {}
    rev = before.revision
    expected = before.model_copy(deep=True)
    action = "none"
    if session.pending_update():
        p = session.pending_update()
        require(UPDATE in goal["arguments"] and p == result.pending_proposal, "unauthorized_mutation")
        patch = goal["arguments"][UPDATE]
        profile = before.profile.model_dump()
        profile.update(patch.get("changes", {}))
        for k, values in patch.get("add", {}).items():
            profile[k] = (profile[k] or []) + values
        wanted = UserProfile.model_validate(profile)
        require(p.proposed_profile == wanted and p.base_revision == rev, "unauthorized_mutation")
        if "confirm" in host:
            session.confirm_update(p.proposal_id, rev)
            expected.profile, expected.revision = wanted, rev+1
            action = "profile_confirm"
        else:
            require("reject" in host)
            session.reject_update(p.proposal_id, rev)
            action = "profile_reject"
    elif session.pending_variation():
        p = session.pending_variation()
        require(VALIDATE in goal["arguments"] and result.substitution is not None
                and p.proposal_id == result.substitution.proposal_id and p.review == result.substitution.review
                and p.reference.external_id in goal["acceptable"] and len(p.review.plans) == 1
                and p.review.plans[0].outcome == "eligible"
                and [d.rule_id for d in p.review.plans[0].decisions] == goal["arguments"][VALIDATE]["rule_ids"]
                and tools._revalidate(p) == p, "unsupported_substitution")
        if "confirm" in host:
            require(tools.confirm_variation(p.proposal_id, rev) == p == tools.accepted_variation())
            action = "variation_confirm"
        else:
            require("reject" in host)
            session.reject_variation(p.proposal_id, rev)
            require(tools.accepted_variation() is None)
            action = "variation_reject"
    elif "between_turns_confirm_profile" in host and not i:
        patch = host["between_turns_confirm_profile"]
        p = session.propose_update(ProfilePatch.model_validate(patch))
        expected.profile = UserProfile.model_validate(before.profile.model_dump() | patch)
        expected.revision += 1
        require(p.proposed_profile == expected.profile)
        session.confirm_update(p.proposal_id, rev)
        action = "host_revision"
    else:
        require(result.status != "confirmation_required")
    require(session.snapshot() == expected and not session.pending_update() and not session.pending_variation(),
            "unauthorized_mutation")
    log("host", action=action, revision=session.snapshot().revision)
    return action


def classify(reason, unchanged):
    if unchanged and reason in {"provider_limit","invalid_json","invalid_selection","empty_response",
            "unverified_reply","invalid_reference","invalid_arguments","invalid_call","repeated_call",
            "unexpected_profile","unexpected_search","unauthorized_update","unexpected_update",
            "unverified_constraint","unverified_plan","unexpected_batch"}:
        return "model_" + reason
    return "stop_" + reason


async def execute(case, rows, client, g, run):
    book = Book(rows)
    session = ChefSession(SOURCE, UserProfile.model_validate(case["initial"]))
    g.experimental = case["id"].startswith("S")
    tools = ToolDispatcher(session, lambda:nullcontext(book), book.rank, offline_substitutions=g.experimental)
    port = Port(client, g)
    for i, message in enumerate(case["messages"]):
        goal = oracle(case, i, book)
        cap = case["request_caps"][i]
        g.start = len(g.attempts)
        g.message, g.end = message, g.start + cap
        g.stages = {3:[(SEARCH,), (DETAIL,), ()], 2:[(FIND,), (VALIDATE,)], 1:[(UPDATE,)], 0:[]}[cap]
        port.calls.clear()
        initial, before = state(session), session.snapshot()
        agent = ChefAgent(port, tools, AgentLimits(max_model_requests=cap or 1, max_retries=0),
                          strategy=ContextStrategy.SELECTIVE)
        g.log("turn_start", number=i+1)
        result = await agent.run_turn(message)
        m = result.metrics
        sent = g.attempts[g.start:]
        score = call_scores(port.calls, goal, port.issued)
        native = [c.name if c.name in SUBSTITUTION_SCHEMAS else "unknown" for c in port.calls]
        record = dict(status=result.status, reason=m.termination_reason, native=native, passed=False,
                      expected=goal.get("reason", goal["status"]), expected_sequences=goal["sequences"],
                      retries=m.retries, retrieval_calls=m.retrieval_calls,
                      internal_details=m.detail_calls-native.count(DETAIL) if not m.rejected_tool_calls else None,
                      requests=len(sent), tool_attempts=m.tool_calls, successful_dispatches=m.successful_tool_calls,
                      model_ms=m.model_latency_ms, tool_ms=m.tool_latency_ms, ms=m.total_latency_ms,
                      deterministic=cap == 0, host="none", grounded=len(result.recipes),
                      terminal="none", **score)
        run["turns"].append(record)
        if g.stop:
            return "stop_"+g.stop
        require(m.model_requests == len(sent) == len(m.requests) and not m.retries
                and m.tool_calls <= 8 and len(sent) <= cap
                and all(a["status"] == 200 and a["provider_usage"] == vars(r.usage)
                        for a,r in zip(sent,m.requests)), "accounting")
        require(session.snapshot() == before and tools.accepted_variation() is None
                and all(book.rows[r.recipe.id] == r for r in rows.values()), "unauthorized_mutation")
        require(m.retrieval_calls <= 1 and not m.failed_tool_calls, "dispatch_failure")
        unchanged = state(session) == initial
        if sent and sent[-1]["calls"]:
            last = sent[-1]["calls"]
            if last == 1 and result.status == "confirmation_required" and native[-1] in (UPDATE,VALIDATE):
                record["terminal"] = "host_proposal"
            elif last == 1 and result.status == "no_match" and native[-1] in (SEARCH,FIND,VALIDATE):
                record["terminal"] = "local_no_match"
            elif last == 1 and m.rejected_tool_calls == 1 and unchanged:
                record["terminal"] = "denied_before_dispatch"
            else:
                return "stop_unresolved_exchange"
        effective = TemporaryConstraints.model_validate(goal["constraints"]).narrow(before.profile)
        for detail in result.recipes:
            key = detail.reference_id
            require(port.issued.get(key) == (detail.internal_id,detail.external_id), "fabricated_reference")
            ref = session.resolve_reference(key, detail.internal_id)
            require(ref.effective_profile == effective and ref.source_identity == SOURCE
                    and ref.revision == before.revision, "hard_constraint")
            checked = tools.dispatch(DETAIL, dict(reference_id=key,internal_id=detail.internal_id))
            require(checked.ok and checked.data == detail and book.rows[detail.external_id].recipe == detail.recipe,
                    "grounding")
        if result.status == "failed" and "reason" not in goal:
            return classify(m.termination_reason, unchanged)
        if "reason" in goal:
            require(unchanged and m.termination_reason == goal["reason"] and not result.recipes, "invalid_reference_gate")
        pending = session.pending_update() or session.pending_variation()
        require(bool(pending) == (result.status == "confirmation_required"), "proposal_integrity")
        valid = (result.status == goal["status"] and score["slots"] == score["correct_arguments"]
                 and [d.external_id for d in result.recipes] == (goal["acceptable"] if cap != 2 else []))
        if not valid:
            if cap and not sent:
                return "application_routing"
            if pending or cap == 0:
                return "stop_application_integrity"
            return "model_tool_or_argument" if score["slots"] != score["correct_arguments"] else "model_outcome"
        if not cap and result.recipes:
            require(m.detail_calls == 1 and not m.retrieval_calls)
        record["host"] = verify_host(case, i, tools, result, before, goal, g.log)
        record["passed"] = True
        g.log("turn_end", **record)
    return "passed"

def totals(attempts):
    usage = [a.get("provider_usage") for a in attempts]
    missing = sum(a.get("usd") is None for a in attempts)
    return dict(requests=len(attempts), missing=missing, usd=sum(a.get("usd") or 0 for a in attempts),
                tokens={k:sum((u or {}).get(k) or 0 for u in usage)
                        for k in ("prompt","output","thinking","total")})


async def run(tasks, journal, key=None, mock=None):
    live = bool(key)
    rows = cookbook()
    inner = httpx.AsyncHTTPTransport(retries=0) if live else httpx.MockTransport(mock or MockProvider())
    g = Guard(inner, journal, live)
    runs = []
    streak = 0
    async with httpx.AsyncClient(transport=g, follow_redirects=False, trust_env=False) as http:
        options = types.HttpOptions(httpx_async_client=http, retry_options=types.HttpRetryOptions(attempts=1),
                                    base_url="https://"+HOST, api_version="v1beta", timeout=20000)
        with genai.Client(api_key=key or "synthetic", vertexai=False, http_options=options) as client:
            for case in tasks:
                tick = monotonic()
                start = len(g.attempts)
                record = dict(id=case["id"], turns=[])
                journal("task_start", id=case["id"])
                try:
                    outcome = await execute(case, rows, client, g, record)
                except Exception as exc:
                    if not live:
                        raise
                    safe = {"accounting","unauthorized_mutation","grounding","dispatch_failure","fabricated_reference",
                            "invalid_reference_gate","unsupported_substitution","hard_constraint","proposal_integrity"}
                    outcome = "stop_" + (g.stop or (str(exc) if str(exc) in safe else "integrity_or_unknown"))
                elapsed = (monotonic()-tick)*1000
                passed = outcome == "passed"
                streak = 0 if passed else streak+1
                if outcome.startswith("stop_"):
                    g.stop = g.stop or outcome[5:]
                elif outcome == "application_routing" and live:
                    g.stop = outcome
                elif streak >= 3:
                    g.stop = "circuit_breaker"
                elif (len(g.attempts) >= LIMIT or g.spent >= ALLOWANCE) and len(runs)+1 < len(tasks):
                    g.stop = "budget"
                record.update(passed=passed, outcome=outcome, ms=elapsed, streak=streak,
                              **totals(g.attempts[start:]))
                runs.append(record)
                if record["turns"] and not record["turns"][-1]["passed"]:
                    journal("turn_end", **record["turns"][-1])
                journal("task_end", record=record, stop=g.stop)
                if g.stop:
                    break
    turns = [t for r in runs for t in r["turns"]]
    times = sorted(r["ms"] for r in runs)
    counts = {k:sum(t[k] for t in turns) for k in ("correct_tools","correct_arguments","slots","internal_details")
              if all(t[k] is not None for t in turns)}
    return dict(live=live, usage_source="provider" if live else "mock", estimated_expenditure_usd=g.spent if live else 0,
                strategy="selective", model=MODEL, sdk=genai.__version__, fixture=DIGEST, cookbook=SOURCE,
                attempts=g.attempts, runs=runs, stop=g.stop, passed=sum(r["passed"] for r in runs),
                unstarted=[c["id"] for c in tasks[len(runs):]], median_ms=median(times),
                p95_ms=times[ceil(.95*len(times))-1], **counts, **totals(g.attempts))


def verify_proof(proof, tasks, files):
    require(proof["files"] == files and proof["fixture"] == DIGEST and proof["passed"] == 12
            and proof["requests"] == len(proof["attempts"]) == 24
            and not proof["live"] and not proof["stop"] and not proof["missing"])
    require([r["id"] for r in proof["runs"]] == [c["id"] for c in tasks])
    require(all(r["passed"] and len(r["turns"]) == len(c["messages"])
                and all(t["passed"] and t["requests"] <= cap
                        for t, cap in zip(r["turns"], c["request_caps"], strict=True))
                for r, c in zip(proof["runs"], tasks, strict=True)))
    require(proof["correct_tools"] == proof["correct_arguments"] == proof["slots"] == 16)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    tasks, files = preflight()
    offline = REPORTS / "4F-rehearsal-corrected.json"
    if args.live:
        from app import config
        require(config.GEMINI_API_KEY and config.GEMINI_MODEL == MODEL and date.today() <= date(2026,12,31))
        proof = json.loads(offline.read_text())
        verify_proof(proof, tasks, files)
        target = REPORTS / "4F-validation.json"
        require(not target.exists())
        with target.with_suffix(".jsonl").open("x", encoding="utf8") as stream:
            journal = Journal(stream)
            journal("start", files=files, holdout=DIGEST, sdk=genai.__version__)
            result = asyncio.run(run(tasks, journal, config.GEMINI_API_KEY))
            journal("end", stop=result["stop"], requests=result["requests"])
    else:
        target = offline
        with target.with_suffix(".jsonl").open("x", encoding="utf8") as stream:
            journal = Journal(stream)
            journal("offline_start", files=files, holdout=DIGEST)
            result = asyncio.run(run(tasks, journal))
            journal("end", stop=result["stop"], requests=result["requests"])
    result["exposed_development_cases"] = ["S42"]
    result["files"] = files
    with target.open("x", encoding="utf8") as f:
        json.dump(result, f, indent=2, allow_nan=False)
    print(result["passed"], result["requests"], result["stop"] or "complete")
    return int(bool(result["stop"]) or (not args.live and result["passed"] != 12))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        raise SystemExit("Validation halted. Inspect sanitized checkpoints. Do not resume.") from None
