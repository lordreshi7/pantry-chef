"""Presentation-only accounting. Never infer a provider-reported thinking value."""
from datetime import date
from math import isfinite
import os

from app.agent import TokenUsage


def rates():
    try:
        day = date.fromisoformat(os.environ["PANTRY_RATE_DATE"])
        prices = tuple(float(os.environ["PANTRY_" + key + "_PER_MILLION"]) for key in ("INPUT","GENERATED"))
        if day <= date.today() and all(isfinite(x) and x >= 0 for x in prices):
            return day, *prices
    except (ValueError, KeyError):
        pass
    return None


def reconcile(raw: TokenUsage):
    reported = vars(raw)
    missing = [k for k,v in reported.items() if v is None]
    result = dict(reported=reported, missing=missing, residual=None, generated=None,
                  state="incomplete" if missing else "reported")
    if any(v is not None and (type(v) is not int or v < 0) for v in reported.values()):
        result["state"] = "inconsistent"
    elif raw.total is not None and raw.prompt is not None:
        generated = raw.total - raw.prompt
        residual = generated - raw.output if raw.output is not None else None
        if (generated < 0 or (raw.thinking is not None and raw.thinking > generated)
                or (residual is not None and (residual < 0 or
                    (raw.thinking is not None and residual not in (0, raw.thinking))))):
            result["state"] = "inconsistent"
        else:
            result.update(residual=residual, generated=generated)
    return result


def estimate_cost(rows, price):
    #Total minus input already includes any reported thinking tokens.
    if price and all(r["generated"] is not None for r in rows):
        return sum((r["reported"]["prompt"]*price[1]+r["generated"]*price[2])/1e6 for r in rows)
    return None


def summarize(events):
    rows = []
    internal = native = dispatched = attempts = 0
    model_ms = tool_ms = 0.0
    unknown_internal = unknown_dispatch = unknown_native = False
    missing_model_time = missing_tool_time = False
    for event in events:
        direct = event.get("internal", 0)
        internal += direct
        dispatched += direct
        if "metrics" not in event:
            tool_ms += event["ms"] if direct else 0
            continue
        m = event["metrics"]
        attempts += event["attempts"]
        requests = m.requests[:event["attempts"]]
        incomplete = len(requests) < event["attempts"]
        unknown_native |= incomplete or any("native_calls" not in r.model_fields_set for r in requests)
        missing_model_time |= incomplete or any("latency_ms" not in r.model_fields_set for r in requests)
        calls = sum(r.native_calls for r in requests)
        native += calls
        tool_ms += m.tool_latency_ms
        #A rejected batch may contain calls that never reached the dispatcher.
        outcomes = m.successful_tool_calls + m.failed_tool_calls
        dispatched += outcomes
        if outcomes and "tool_latency_ms" not in m.model_fields_set:
            missing_tool_time = True
        if not m.rejected_tool_calls and outcomes != m.tool_calls:
            unknown_dispatch = True
        if m.failed_tool_calls and m.termination_reason in {"deadline", "workers_busy", "internal_error"}:
            unknown_dispatch = unknown_internal = True
        if m.rejected_tool_calls or calls > m.tool_calls:
            unknown_internal = True
        else:
            internal += m.tool_calls - calls
        for n in range(event["attempts"]):
            request = m.requests[n] if n < len(m.requests) else None
            rows.append(reconcile(request.usage if request else TokenUsage()))
            if request:
                model_ms += request.latency_ms
    totals = {}
    for field in ("prompt", "output", "thinking", "total"):
        values = [r["reported"][field] for r in rows]
        totals[field] = None if None in values else sum(values)
    price = rates()
    estimate = estimate_cost(rows, price)
    latest = next((e for e in reversed(events) if e.get("mode")), {})
    return dict(rows=rows, totals=totals, attempts=attempts,
                model_ms=None if missing_model_time else model_ms, tool_ms=None if missing_tool_time else tool_ms,
                internal=None if unknown_internal or unknown_native else internal,
                dispatched=None if unknown_dispatch else dispatched, fallback=latest.get("fallback"),
                native=None if unknown_native else native, estimate=estimate, rates=price,
                errors=[e["error"] for e in events if e.get("error")],
                latency=sum(e["ms"] for e in events),
                mode=latest.get("mode"))
