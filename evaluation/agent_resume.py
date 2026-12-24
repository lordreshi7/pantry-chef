"""One-shot continuation from the sealed 4E prefix. Live runs require explicit flags."""

import argparse
import asyncio
import json
import logging
import os
from copy import deepcopy
from hashlib import sha256

import httpx
from google import genai
from google.genai import types

from app.substitutions import offline_catalog
from evaluation.agent_eval import DIGEST, SOURCE, ROOT, cookbook, execute, schedule
from evaluation.agent_scoring import summary
from evaluation.agent_transport import Fence, HOST, MODEL, OUTPUT, Script, cost
from evaluation.continuation_policy import VIOLATIONS, advance
from evaluation.reply_diagnostics import VERSION

REPORTS = ROOT / "reports"
SEAL = "17dc2caca5ce2bc4cb412bf0a796aaefe67600a71be73e73421cd3e24221c676"


def require(ok):
    if not ok:
        raise ValueError("Evidence or execution invariant failed")


def identity(row):
    return tuple(row[k] for k in ("id", "registry", "strategy", "iteration"))


def validate_prefix(plan, records):
    expected = [(t["id"], t["registry"], s.value, i) for t, s, i in plan]
    actual = list(map(identity, records))
    require(len(set(expected)) == len(plan) and actual == expected[:len(actual)])
    for (t, _, _), row in zip(plan, records):
        require(row["split"] == t["split"] and row["expected_turns"] == len(t["turns"]))
    return plan[len(records):]


def original():
    manifest = (REPORTS / "4E-original-hashes.json").read_bytes()
    require(sha256(manifest).hexdigest() == SEAL)
    for name, digest in json.loads(manifest).items():
        require(sha256((REPORTS / name).read_bytes()).hexdigest() == digest)
    data = json.loads((REPORTS / "4E-paired.json").read_text(encoding="utf-8-sig"))
    offline_catalog()
    plan = list(schedule("paired"))
    remaining = validate_prefix(plan, data["runs"])
    require(data["live"] and data["model"] == MODEL and data["temperature"] == 0
            and data["output_limit"] == OUTPUT and data["sdk"] == genai.__version__ == "2.34.0"
            and data["fixture_sha256"] == DIGEST and data["source_sha256"] == SOURCE
            and len(plan) == 90 and len(remaining) == 65 and len(data["attempts"]) == 62)
    require(data["runs"][-1]["turns"][-1]["reason"] == "unexpected_search"
            and data["summary"]["successful"] == 24 and data["summary"]["cost_usd"] == .1788645)
    return data, remaining


def budget(fence, previous):
    require(len(previous["attempts"]) == 62 and fence.cap == 330)
    fence.cap -= len(previous["attempts"])
    fence.spent = previous["summary"]["cost_usd"]
    require(fence.cap == 268 and abs(fence.allowance - fence.spent - 5.1433755) < 1e-9)


def merge(previous, extra, plan):
    runs = deepcopy(previous["runs"] + extra["runs"])
    remaining = validate_prefix(plan, runs)
    attempts = previous["attempts"] + extra["attempts"]
    require(len(attempts) <= 330)
    return dict(runs=runs, attempts=attempts, stop=extra["stop"], unstarted=len(remaining),
                summary=summary(runs), fixture_sha256=DIGEST, source_sha256=SOURCE,
                original_stop=previous["stop"], original_runs=len(previous["runs"]))


SEAL33 = "9b4c185d633f3f2aaa9d177d0e6cf4310fe3b0844db777f56ddd2a36159611af"


def journal_state(entries, records, attempts, *, versioned=False, streak=0):
    require(len(entries) == 2*len(records) and 0 <= streak < 3)
    require(len(set(map(identity, records))) == len(records))
    offset = 0
    for i, record in enumerate(records):
        start, end = entries[2*i:2*i+2]
        require(start["starting"] == list(identity(record)) and start["sent"] == offset)
        size = sum(t["sent"] for t in record["turns"])
        require(size and end["completed"] == record and end["attempts"] == attempts[offset:offset+size])
        require(len(end["attempts"]) == size)
        offset += size
        if versioned:
            require(start["policy"] == end["policy"] == VERSION and start["streak"] == streak
                    and start["position"] == end["position"] == 34+i)
            streak, stop = advance(streak, record)
            require(end["streak"] == streak and not stop and not end["stop"])
        elif i < len(records)-1:
            require(not end["stop"])
    require(offset == len(attempts))
    return streak


def sealed_prefix():
    raw = (REPORTS / "4E-prefix33-seal.json").read_bytes()
    require(sha256(raw).hexdigest() == SEAL33)
    for name, digest in json.loads(raw).items():
        require(sha256((REPORTS / name).read_bytes()).hexdigest() == digest)
    first, _ = original()
    def read(name):
        return json.loads((REPORTS / name).read_text(encoding="utf-8-sig"))
    previous = read("4E-combined.json")
    extra = read("4E-continuation.json")
    journal = [json.loads(line) for line in (REPORTS / "4E-continuation.jsonl").read_text().splitlines()]
    journal_state(journal, extra["runs"], extra["attempts"])
    require(journal[-1]["stop"] == extra["stop"] == "unclassified_failure")
    plan = list(schedule("paired"))
    require(previous == merge(first, extra, plan))
    remaining = validate_prefix(plan, previous["runs"])
    usage = [u for r in previous["runs"] for t in r["turns"] for u in t["usage"]]
    require(len(remaining) == 57 and len(previous["runs"]) == 33
            and len(previous["attempts"]) == len(usage) == 99 and previous["summary"]["successful"] == 29
            and abs(sum(cost(u) for u in usage) - .300177) < 1e-10
            and previous["runs"][-1]["turns"][-1]["reason"] == "malformed_reply")
    #Execution 32 succeeded and 33 was unclassified. No historical recoverable streak.
    require(previous["runs"][-2]["passed"] and not previous["runs"][-1]["passed"])
    return previous, remaining


def final_budget(fence, previous):
    require(fence.cap == 330 and len(previous["attempts"]) == 99)
    fence.cap -= len(previous["attempts"])
    fence.spent = previous["summary"]["cost_usd"]
    require(fence.cap == 231 and abs(fence.allowance - fence.spent - 5.022063) < 1e-9)


def allowed_repeat(combined):
    require(not combined["unstarted"] and not combined["stop"] and len(combined["runs"]) == 90)
    turns = [t for r in combined["runs"] for t in r["turns"]]
    require(not any(t[k] for t in turns for k in VIOLATIONS))
    require(all(t["passed"] or t.get("classification") == "safe_pre_dispatch_rejection"
                or (i == 24 and t["reason"] == "unexpected_search")
                for i, r in enumerate(combined["runs"]) for t in r["turns"]))
    require(all(cost(u) is not None for t in turns for u in t["usage"])
            and sum(len(t["usage"]) for t in turns) == len(combined["attempts"]))


def save(path, data):
    with path.open("x", encoding="utf8") as f:
        json.dump(data, f, indent=2)


def checkpoint(stream, **values):
    stream.write(json.dumps(values) + "\n")
    stream.flush()
    os.fsync(stream.fileno())


async def collect(plan, stage, previous, stream, key=None, *, sidecar=None, streak=0):
    final = sidecar is not None
    if final:
        require(stage == "paired" and 0 <= streak < 3 and stream.tell() == sidecar.tell() == 0)
        require(plan == validate_prefix(list(schedule("paired")), previous["runs"]))
        require(len(plan) == 57)
    def observe(**fields):
        checkpoint(sidecar, **fields)
    live = bool(key)
    script = Script()
    rows = cookbook()
    def simulated(request):
        body = script(request).json()
        body["usageMetadata"] = dict(promptTokenCount=100, candidatesTokenCount=20,
                                     thoughtsTokenCount=5, totalTokenCount=125)
        return httpx.Response(200, json=body)
    inner = httpx.AsyncHTTPTransport(retries=0) if live else httpx.MockTransport(simulated)
    fence = Fence(inner, stage, live)
    if stage == "paired":
        (final_budget if final else budget)(fence, previous)
    runs = []
    async with httpx.AsyncClient(transport=fence, follow_redirects=False, trust_env=False) as http:
        options = types.HttpOptions(httpx_async_client=http, retry_options=types.HttpRetryOptions(attempts=1),
                                    base_url="https://" + HOST, api_version="v1beta", timeout=20000)
        with genai.Client(api_key=key or "synthetic", vertexai=False, http_options=options) as client:
            for task, strategy, iteration in plan:
                token = [task["id"], task["registry"], strategy.value, iteration]
                mark = len(fence.attempts)
                metadata = dict(policy=VERSION, streak=streak, position=34+len(runs)) if final else {}
                checkpoint(stream, starting=token, sent=mark, **metadata)
                try:
                    record = await execute(task, strategy, iteration, rows, client, fence, script, controlled=True,
                                           diagnostics=observe if final else None)
                    require(list(identity(record)) == token)
                except Exception:
                    if not live:
                        raise
                    fence.stop = fence.stop or "verification_failure"
                    checkpoint(stream, error=fence.stop, attempts=fence.attempts[mark:])
                    break
                runs.append(record)
                if final:
                    streak, breaker = advance(streak, record)
                    metadata["streak"] = streak
                    fence.stop = fence.stop or breaker
                    if len(fence.attempts) >= fence.cap or fence.spent >= fence.allowance:
                        fence.stop = fence.stop or "budget_exhausted"
                checkpoint(stream, completed=record, attempts=fence.attempts[mark:], stop=fence.stop, **metadata)
                if fence.stop:
                    break
    return dict(stage=stage, model=MODEL, temperature=0, output_limit=OUTPUT, live=live,
                **(dict(policy=VERSION, first_execution=34, streak=streak) if final else {}),
                fixture_sha256=DIGEST, source_sha256=SOURCE, runs=runs, attempts=fence.attempts,
                ceiling=fence.cap, stop=fence.stop, planned=len(plan), summary=summary(runs) if runs else {})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=["continuation", "variability", "final"], required=True)
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument("--experimental-six", action="store_true", required=True)
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    final = args.stage == "final"
    previous, plan = sealed_prefix() if final else original()
    stage = "paired"
    combined = REPORTS / ("4E-final-combined.json" if final else "4E-combined.json")
    if args.stage == "variability":
        stage = "repeat"
        paired = json.loads(combined.read_text())
        require(paired["runs"][:25] == previous["runs"])
        validate_prefix(list(schedule("paired")), paired["runs"])
        allowed_repeat(paired)
        plan = list(schedule(stage))
        require(len(plan) == 6 and not (REPORTS / "4E-repeat.json").exists())
    else:
        require(not combined.exists())
    from app import config
    require(config.GEMINI_MODEL == MODEL and config.GEMINI_API_KEY)
    target = REPORTS / f"4E-{args.stage}.json"
    require(not target.exists())
    #Exclusive creation prevents a second invocation, even after a crash.
    with target.with_suffix(".jsonl").open("x", encoding="utf8") as stream:
        if final:
            with (REPORTS / "4E-final-diagnostics.jsonl").open("x", encoding="utf8") as sidecar:
                result = asyncio.run(collect(plan, stage, previous, stream, config.GEMINI_API_KEY, sidecar=sidecar))
        else:
            result = asyncio.run(collect(plan, stage, previous, stream, config.GEMINI_API_KEY))
    save(target, result)
    if stage == "paired":
        merged = merge(previous, result, list(schedule(stage)))
        if final:
            merged.update(policy=VERSION, first_execution=34, streak=result["streak"], prefix_sha256=SEAL33)
        save(combined, merged)
    print(len(result["runs"]), len(result["attempts"]), result["stop"] or "recorded")
    return int(bool(result["stop"]))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        raise SystemExit("Continuation halted. Inspect checkpoint without retrying.") from None
