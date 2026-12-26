"""Append-only smoke evidence and read-only recovery. Standard library only."""
import argparse
from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
from threading import Lock
from time import monotonic_ns
from uuid import uuid4

SCENARIOS = ("A", "B", "C", "D")
SHOTS = ("chef", "analytics")
FIELDS = ("prompt", "output", "thinking", "total")
TOOLS = ("search_recipes", "get_recipe_details", "get_profile", "propose_profile_update")
LIMIT = 12


def encode(data):
    def iso(value):
        if type(value) is date:
            return value.isoformat()
        raise TypeError("Unsupported evidence type")

    return json.dumps(data, sort_keys=True, allow_nan=False, default=iso, separators=(",", ":")).encode()


def write_synced(file, data):
    if file.write(data) != len(data):
        raise OSError("Short evidence write")
    file.flush()
    os.fsync(file.fileno())


def no_fault(point):
    pass


class Journal:
    """One owner per execution. No reopen, append-to-prior or resume mode."""

    def __init__(self, root, rates, *, fault=no_fault):
        self.execution = uuid4().hex
        self.directory = Path(root) / self.execution
        self.directory.mkdir(parents=True, exist_ok=False)
        self.path = self.directory / "events.jsonl"
        self.path.touch(exist_ok=False)
        self.seq = self.count = 0
        self.lock = Lock()
        self.active = None
        self.stopped = self.blocked = False
        self.fault = fault
        day, prompt, generated = rates
        self._append("start", mode="mock", pricing_date=day, input_rate=prompt, generated_rate=generated)

    def _append(self, kind, **values):
        with self.lock:
            if self.stopped:
                raise RuntimeError("Evidence stream stopped")
            event = dict(execution=self.execution, seq=self.seq + 1, kind=kind, scenario=self.active, **values)
            try:
                event["digest"] = sha256(encode(event)).hexdigest()
                line = encode(event) + b"\n"
                with self.path.open("ab") as file:
                    write_synced(file, line)
                self.seq += 1
            except BaseException:
                self.stopped = True
                raise

    def begin(self, name):
        if self.active or name not in SCENARIOS:
            raise ValueError("Unexpected scenario")
        self.active = name
        self._append("begin")

    def outcome(self, passed):
        if not self.active or type(passed) is not bool:
            raise ValueError("Invalid outcome")
        self._append("outcome", passed=passed)
        self.active = None
        self.fault("between_scenarios")

    def dispatch(self, name, ok):
        self._append("tool", tool=name if name in TOOLS else "unknown", ok=bool(ok))

    async def request(self, size, send):
        #The harness has a single sequential loop and shares this counter across clients.
        with self.lock:
            if self.stopped or self.blocked or self.active not in ("A", "C") or self.count >= LIMIT or not 0 < size <= 49152:
                raise RuntimeError("Request not authorized")
            self.count += 1
            number = self.count
        try:
            self.fault("before_attempt")
            self._append("attempt", number=number, size=size)
            self.fault("before_dispatch")
            start = monotonic_ns()
            try:
                response = await send()
            except Exception:
                self._append("failure", number=number, duration_us=(monotonic_ns()-start)//1000)
                raise
            self.fault("before_response")
            status = response.status_code
            body = {}
            try:
                body = response.json()
                usage = body.get("usageMetadata") or {}
                values = [usage.get(key) for key in ("promptTokenCount", "candidatesTokenCount",
                                                     "thoughtsTokenCount", "totalTokenCount")]
            except (ValueError, AttributeError):
                values = [None] * 4
            tokens = {key: v if type(v) is int and v >= 0 else None for key, v in zip(FIELDS, values)}
            try:
                parts = body["candidates"][0]["content"]["parts"]
                native = [part["functionCall"]["name"] for part in parts if "functionCall" in part]
                native = [name if name in TOOLS else "unknown" for name in native]
            except (KeyError, TypeError, IndexError):
                native = None
            self._append("response", number=number, status=status, tokens=tokens, native=native,
                         duration_us=(monotonic_ns()-start)//1000)
            self.fault("after_response")
            if status != 200:
                raise RuntimeError("Provider error")
            return response
        except BaseException:
            self.blocked = True
            raise

    def capture(self, name, take):
        if name not in SHOTS:
            raise ValueError("Unknown view")
        try:
            self.fault("screenshot")
            png = take()
            if not png.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError("Expected PNG")
            with (self.directory / (name + ".png")).open("xb") as file:
                write_synced(file, png)
        except Exception:
            self._append("capture_failed", view=name)
            raise
        self._append("capture", view=name, sha256=sha256(png).hexdigest())

    def finish(self):
        self._append("finish")
        self.stopped = True

    def export(self):
        summary = recover(self.path)
        self.fault("serialize")
        data = encode(summary) + b"\n"
        temp = self.directory / "summary.tmp"
        with temp.open("xb") as file:
            self.fault("write_report")
            write_synced(file, data)
        temp.replace(self.directory / "summary.json")
        return summary


def accounting(attempts, pricing, complete_log):
    totals = {k: 0 for k in FIELDS}
    known = Decimal(0)
    priced = 0
    for item in attempts:
        usage = item["tokens"]
        for k in FIELDS:
            if usage[k] is None:
                totals[k] = None
            elif totals[k] is not None:
                totals[k] += usage[k]
        p, o, t, total = (usage[k] for k in FIELDS)
        generated = total - p if p is not None and total is not None else None
        residual = generated - o if o is not None and generated is not None else None
        item["residual"] = residual
        item["estimated_usd"] = None
        if generated is None or pricing is None:
            continue
        if (generated < 0 or (t is not None and t > generated)
                or (residual is not None and (residual < 0 or t is not None and residual not in (0, t)))):
            item["inconsistent"] = True
            continue
        cost = (p * Decimal(str(pricing["input_rate"])) +
                generated * Decimal(str(pricing["generated_rate"]))) / 1_000_000
        item["estimated_usd"] = str(cost)
        known += cost
        priced += 1
    complete = complete_log and priced == len(attempts)
    if not complete_log:
        totals = dict.fromkeys(FIELDS)
    return dict(tokens=totals, priced_attempts=priced, known_estimated_usd=str(known) if priced else None,
                estimated_usd=str(known) if complete else None, expenditure_complete=complete)


def recover(path):
    """Read a verified prefix only. Never import the client or execute application code."""
    path = Path(path)
    scenarios = dict.fromkeys(SCENARIOS, "unstarted")
    shots = dict.fromkeys(SHOTS, "missing")
    attempts, seen, issues, dispatches = {}, {}, [], []
    pricing = execution = active = None
    finished = False
    duplicates = 0
    lines = path.read_bytes().splitlines(keepends=True)
    for line_no, line in enumerate(lines, 1):
        if not line.endswith(b"\n"):
            issues.append(f"incomplete line {line_no}")
            break
        try:
            event = json.loads(line)
            digest = event.pop("digest")
            if sha256(encode(event)).hexdigest() != digest:
                raise ValueError
            seq = event["seq"]
            if seen.get(seq) == digest:
                duplicates += 1
                continue
            if type(seq) is not int or seq != len(seen)+1 or finished:
                raise ValueError
            name, kind = event["scenario"], event["kind"]
            if seq == 1:
                if kind != "start" or name is not None or event["mode"] != "mock":
                    raise ValueError
                date.fromisoformat(event["pricing_date"])
                pricing = {k: event[k] for k in ("pricing_date", "input_rate", "generated_rate")}
                execution = uuid4_hex(event["execution"])
            elif event["execution"] != execution:
                raise ValueError
            elif kind == "begin":
                if active or name not in scenarios or scenarios[name] != "unstarted":
                    raise ValueError
                active = name
                scenarios[name] = "interrupted"
            elif name != active:
                raise ValueError
            elif kind == "outcome" and active and type(event["passed"]) is bool:
                scenarios[name] = "passed" if event["passed"] else "failed"
                active = None
            elif kind == "attempt" and active in ("A", "C"):
                n = event["number"]
                if n != len(attempts)+1 or n > LIMIT:
                    raise ValueError
                attempts[n] = dict(number=n, scenario=name, state="unknown", size=event["size"],
                                   tokens=dict.fromkeys(FIELDS))
            elif kind in ("failure", "response"):
                item = attempts[event["number"]]
                if item["state"] != "unknown" or item["scenario"] != active:
                    raise ValueError
                status = event.get("status")
                tokens = event.get("tokens", dict.fromkeys(FIELDS))
                if set(tokens) != set(FIELDS) or any(
                        v is not None and (type(v) is not int or v < 0) for v in tokens.values()):
                    raise ValueError
                item.update(state="completed" if status == 200 else "failed", status=status,
                            duration_us=event["duration_us"], tokens=tokens, native=event.get("native"))
            elif kind == "tool" and event["tool"] in (*TOOLS, "unknown"):
                dispatches.append(dict(scenario=name, tool=event["tool"], ok=event["ok"]))
            elif kind in ("capture", "capture_failed") and event["view"] in SHOTS:
                view = event["view"]
                image = path.parent / (view + ".png")
                if kind == "capture_failed":
                    shots[view] = "capture_failed"
                elif image.is_file() and not image.is_symlink():
                    shots[view] = "verified" if sha256(image.read_bytes()).hexdigest() == event["sha256"] else "damaged"
            elif kind == "finish" and not active:
                finished = True
            else:
                raise ValueError
            seen[seq] = digest
        except (ValueError, KeyError, TypeError, AttributeError, OSError, IndexError):
            issues.append(f"invalid, conflicting or missing record at line {line_no}")
            break
    if issues:
        scenarios = {k: 'unknown' if v == 'unstarted' else v for k, v in scenarios.items()}
    if not finished:
        issues.append("missing finish")
    if execution is None:
        scenarios = dict.fromkeys(SCENARIOS, "unknown")
    items = list(attempts.values())
    return dict(execution=execution, mode="mock" if execution else None, events=len(seen), issues=issues,
                duplicate_events=duplicates, scenarios=scenarios, screenshots=shots, attempts=items,
                dispatches=dispatches, pricing=pricing, **accounting(items, pricing, not issues))


def uuid4_hex(value):
    if len(value) != 32 or any(ch not in "0123456789abcdef" for ch in value):
        raise ValueError
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Inspect a smoke journal offline")
    parser.add_argument("journal", type=Path)
    print(json.dumps(recover(parser.parse_args().journal), indent=2))
