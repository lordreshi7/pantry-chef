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


def summarize(events):
    rows = []
    internal = native = 0
    for event in events:
        internal += event.get("internal", 0)
        if "metrics" not in event:
            continue
        m = event["metrics"]
        calls = sum(r.native_calls for r in m.requests)
        native += calls
        internal += max(0, m.tool_calls - calls)
        for r in m.requests[:event["attempts"]]:
            rows.append(reconcile(r.usage))
    totals = {}
    for field in ("prompt", "output", "thinking", "total"):
        values = [r["reported"][field] for r in rows]
        totals[field] = None if None in values else sum(values)
    price = rates()
    estimate = None
    if price and all(r["generated"] is not None for r in rows):
        estimate = sum((r["reported"]["prompt"]*price[1]+r["generated"]*price[2])/1e6 for r in rows)
    return dict(rows=rows, totals=totals, internal=internal, native=native, estimate=estimate, rates=price,
                errors=[e["error"] for e in events if e.get("error")],
                latency=sum(e["ms"] for e in events),
                mode=next((e["mode"] for e in reversed(events) if e.get("mode")), None))
