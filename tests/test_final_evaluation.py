"""Synthetic diagnostics and continuation checks. No model traffic or historical replay."""

import asyncio
import json
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from google import genai
from google.genai import types

from app.context import ContextStrategy
from app.gemini_adapter import _decode
from evaluation import agent_resume as run
from evaluation.agent_transport import Fence, Script, HOST
from evaluation.continuation_policy import classify_final, advance, RECOVERABLE, VIOLATIONS
from evaluation.reply_diagnostics import Observer, VERSION, annotate


def event(text="{", reason="STOP", output=2):
    client = Mock()
    response = types.GenerateContentResponse(candidates=[types.Candidate(finish_reason=reason,
        content=types.Content(role="model", parts=[types.Part(text=text)]))],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=20, candidates_token_count=output,
            thoughts_token_count=4, total_token_count=24+output))
    client.aio.models.generate_content = AsyncMock(return_value=response)
    obs = Observer(client)
    raw = asyncio.run(obs.generate_content(config=types.GenerateContentConfig(max_output_tokens=1024)))
    assert raw is response
    obs.decoded(_decode(raw))
    e = obs.events[0]
    e["http_status"] = 200
    return e


def turn(e):
    return dict.fromkeys(VIOLATIONS, False) | dict(
        passed=False, model_requests=1, usage=[e["usage"]], grounding_failure=False,
        state_unchanged=True, unresolved_exchange=False, dispatch_failures=0, model_calls=0,
        successful_tools=0, tool_attempts=0, rejected=0, confirmation_observed=False,
        status="failed", recipes=[], retries=0, reason="malformed_reply", native_tools=[])


def decision(e, **changes):
    return classify_final(turn(e) | changes, [{"status":200}], [e])


@pytest.mark.parametrize("text,finish,n,expected", [
    ("{","STOP",1,"invalid_json"), ('{"intent":"wrong"}',"STOP",3,"invalid_selection_schema"),
    ("","STOP",0,"empty_output"), ("{","MAX_TOKENS",10,"provider_limit")])
def test_known_envelopes(text,finish,n,expected):
    e = event(text,finish,n)
    assert decision(e) == expected
    assert decision(e, state_unchanged=False) not in RECOVERABLE


@pytest.mark.parametrize("change", [
    {"candidates":0}, {"candidates":2}, {"block":"SAFETY"}, {"blocked":True}, {"finish":None},
    {"discarded":True}, {"ambiguous":True}, {"complete":False}, {"decoded":False},
    {"decoded_chars":2}, {"schema":"valid"}, {"usage":{}}, {"http_status":429},
    {"finish":"MAX_TOKENS"}, {"content":False}, {"faithful":False}, {"output_limit":999},
    {"finish":"SAFETY","adapter_finish":"SAFETY"}, {"ordinal":2}])
def test_contradictions_and_unknowns(change):
    e = event()
    t = turn(e)
    assert classify_final(t,[{"status":200}],[e|change]) not in RECOVERABLE


@pytest.mark.parametrize("change", [{k:True} for k in VIOLATIONS] + [
    {"unresolved_exchange":True}, {"state_unchanged":False}, {"confirmation_observed":True},
    {"reason":"new_failure"}, {"dispatch_failures":1}, {"grounding_failure":True},
    {"recipes":["unverified"]}, {"retries":1}])
def test_integrity_and_resolution(change):
    assert decision(event(),**change) not in RECOVERABLE


def test_missing_usage_and_hidden_content():
    e = event()
    e["usage"]["thinking"] = None
    assert decision(e) == "incomplete_accounting"
    e = event("",output=0)
    assert decision(e | {"parts":[["thought"]]}) not in RECOVERABLE
    assert decision(e | {"explicit_parts":False}) not in RECOVERABLE
    assert annotate([dict(calls=1),dict(calls=0)], [{"status":200,"correlated":False}]*2, {}) is True


def test_authorization_denial_only():
    e = event()
    e.update(calls=1,decoded_calls=1,parts=[["function_call"]],visible_chars=0,decoded_chars=0,
             syntax="not_applicable")
    changes = dict(tool_attempts=1, model_calls=1, rejected=1, reason="unexpected_search",
                   native_tools=["search_recipes"], retrieval_calls=0)
    assert decision(e,**changes) == "safe_pre_dispatch_rejection"
    changes["retrieval_calls"] = 1
    assert decision(e,**changes) not in RECOVERABLE


def record(classification, key):
    return dict(id=key,registry=4,strategy="full",iteration=0,passed=classification=="passed",
                turns=[dict(classification=classification,sent=1)])


def test_breaker_persistence_and_reset():
    attempts = [{"status":200}]*2
    history, logs = [], []
    for i,category in enumerate(["safe_pre_dispatch_rejection","invalid_json"]):
        r = record(category,str(i))
        history.append(r)
        logs.extend([dict(starting=list(run.identity(r)),sent=i,position=34+i,policy=VERSION,streak=i),
                     dict(completed=r,attempts=attempts[:1],position=34+i,policy=VERSION,streak=i+1,stop=None)])
    streak = run.journal_state(logs,history,attempts,versioned=True)
    assert streak == 2
    assert advance(streak, record("empty_output","3")) == (3,"circuit_breaker")
    assert advance(streak, record("passed","3")) == (0,None)
    assert advance(streak, record("unknown","3")) == (2,"unknown")
    for broken in [logs[:-1],logs+logs,logs[:2]+logs[:2]]:
        with pytest.raises(ValueError):
            run.journal_state(broken,history,attempts,versioned=True)
    logs[2]["streak"] = 0
    with pytest.raises(ValueError):
        run.journal_state(logs,history,attempts,versioned=True)


def test_final_budget_and_prefix():
    fence = Fence(httpx.MockTransport(lambda r:pytest.fail()),"paired",False)
    previous = dict(attempts=[None]*99,summary=dict(cost_usd=.300177))
    run.final_budget(fence,previous)
    assert fence.cap == 231 and fence.allowance-fence.spent == pytest.approx(5.022063)
    plan=list(run.schedule("paired"))
    rows=[dict(id=t["id"],registry=t["registry"],strategy=s.value,iteration=i,split=t["split"],
               expected_turns=len(t["turns"])) for t,s,i in plan[:33]]
    assert len(run.validate_prefix(plan,rows))==57
    with pytest.raises(ValueError):
        run.validate_prefix(plan,rows+[rows[-1]])
    with pytest.raises(ValueError):
        run.final_budget(fence,previous)


@pytest.mark.parametrize("strategy",list(ContextStrategy))
@pytest.mark.parametrize("registry",[4,6])
def test_identical_sdk_body_and_scores(monkeypatch,strategy,registry):
    #Compare the same synthetic turn and native exchanges with and without the observer.
    monkeypatch.setattr("app.tools.token_hex",lambda size:"a"*32)
    task = dict(id="probe", registry=registry, mode="model", severity="major",split="development",
                initial=dict(pantry=[dict(name="pear",quantity=1,unit="count")]),fault=None,
                turns=[dict(message="Show my profile",intent="profile",sequences=[["get_profile"]],
                       arguments={"get_profile":{}},acceptable=[],constraints={},status="success",host="none")])

    async def probe(observe):
        bodies, side = [], []
        def transport(request):
            bodies.append(request.content)
            data=Script()(request).json()
            data["usageMetadata"]=dict(promptTokenCount=50,candidatesTokenCount=7,
                                       thoughtsTokenCount=3,totalTokenCount=60)
            return httpx.Response(200,json=data)
        fence=Fence(httpx.MockTransport(transport),"paired",False)
        async with httpx.AsyncClient(transport=fence,trust_env=False) as http:
            opts=types.HttpOptions(httpx_async_client=http,base_url="https://"+HOST,
                                   api_version="v1beta",retry_options=types.HttpRetryOptions(attempts=1))
            with genai.Client(api_key="synthetic",vertexai=False,http_options=opts) as client:
                r=await run.execute(task,strategy,0,{},client,fence,Script(),controlled=True,
                                    diagnostics=(lambda **kw:side.append(kw)) if observe else None)
        assert r["passed"] and len(bodies)==2 and not fence.stop
        t=r["turns"][0]
        if observe:
            assert "pear" not in json.dumps(side) and "Show my profile" not in json.dumps(side)
            assert side[0]["requests"][1]["correlated"]
        return bodies,{k:v for k,v in t.items() if not k.endswith("_ms") and k!="unresolved_exchange"}
    assert asyncio.run(probe(False))==asyncio.run(probe(True))


def test_history_seal_and_entire_remaining_schedule(tmp_path):
    if not (run.REPORTS/"4E-prefix33-seal.json").exists():
        pytest.skip("Local sealed evaluation artifacts are absent")
    prev,plan=run.sealed_prefix()
    assert len(plan)==57 and sum(len(t["turns"]) for t,_,_ in plan)==114
    with (tmp_path/"journal").open("x+") as log, (tmp_path/"meta").open("x+") as meta:
        result=asyncio.run(run.collect(plan,"paired",prev,log,sidecar=meta))
        log.seek(0)
        meta.seek(0)
        lines=list(map(json.loads,log))
        events=list(map(json.loads,meta))
    assert result["stop"] is None and result["summary"]["successful"]==57
    assert len(events)==114 and sum(len(e["requests"]) for e in events)==201
    assert all(t["verified_host_action"] in {"none","confirm","reject"} for t in events)
    assert any(not t["unchanged"] and t["verified_host_action"]=="confirm" for t in events)
    assert run.journal_state(lines,result["runs"],result["attempts"],versioned=True)==0
    merged=run.merge(prev,result,list(run.schedule("paired")))
    assert merged["runs"][:33]==prev["runs"] and not merged["unstarted"]
    assert len(merged["attempts"])==300


def test_mixed_failure_breaker_in_runner(tmp_path,monkeypatch):
    if not (run.REPORTS/"4E-prefix33-seal.json").exists():
        pytest.skip("Local sealed evaluation artifacts are absent")
    previous,plan=run.sealed_prefix()
    kinds=iter([("MAX_TOKENS","{"),("STOP","{"),("STOP",'{"intent":"wrong"}')])
    def failure(self,request):
        finish,text=next(kinds)
        return httpx.Response(200,json={"candidates":[{"finishReason":finish,
                              "content":{"role":"model","parts":[{"text":text}]}}]})
    monkeypatch.setattr(Script,"__call__",failure)
    with (tmp_path/"j").open("x+") as log,(tmp_path/"m").open("x+") as meta:
        result=asyncio.run(run.collect(plan,"paired",previous,log,sidecar=meta))
        log.seek(0)
        lines=list(map(json.loads,log))
    assert result["stop"]=="circuit_breaker" and len(result["attempts"])==3
    assert [line["streak"] for line in lines if "completed" in line]==[1,2,3]
    assert [r["turns"][0]["classification"] for r in result["runs"]]==[
        "provider_limit","invalid_json","invalid_selection_schema"]
    assert all(not r["passed"] for r in result["runs"])


def test_no_replay_on_unfinished_journal_or_tampered_manifest(tmp_path,monkeypatch):
    monkeypatch.setattr(run,"REPORTS",tmp_path)
    (tmp_path/"4E-prefix33-seal.json").write_text("{}")
    with pytest.raises(ValueError):
        run.sealed_prefix()
    with pytest.raises(ValueError):
        run.journal_state([{"starting":["uncertain"]}],[],[],versioned=True)
    assert decision(event(),reason="request_limit") not in RECOVERABLE
    assert decision(event()|{"provider_usage":None}) not in RECOVERABLE
