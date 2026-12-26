"""Offline durability tests. No credentials, model, database or network required."""
import asyncio
from datetime import date
from decimal import Decimal
import json
import socket

import httpx
import pytest

from evaluation import smoke_journal as evidence

RATES = (date(2026, 12, 25), 0.75, 3.75)
PNG = b"\x89PNG\r\n\x1a\nsynthetic"


def interrupt(target):
    def check(point):
        if point == target:
            raise OSError("Injected interruption")
    return check


def request(journal, sent, *, status=200, thoughts=10):
    async def send():
        assert evidence.recover(journal.path)["attempts"][-1]["state"] == "unknown"
        sent.append(1)
        if status is None:
            raise ConnectionError("synthetic-private")
        usage = dict(promptTokenCount=1000, candidatesTokenCount=20, totalTokenCount=1030)
        if thoughts is not None:
            usage["thoughtsTokenCount"] = thoughts
        return httpx.Response(status, json={"usageMetadata": usage, "private": "synthetic-private"}
                              if status == 200 else {})
    asyncio.run(journal.request(100, send))


@pytest.mark.parametrize("point,state,dispatched", [
    ("before_attempt", None, 0),
    ("before_dispatch", "unknown", 0),
    ("before_response", "unknown", 1),
    ("after_response", "completed", 1),
])
def test_boundaries(tmp_path, point, state, dispatched):
    j = evidence.Journal(tmp_path, RATES, fault=interrupt(point))
    j.begin("A")
    sent = []
    with pytest.raises(OSError):
        request(j, sent)
    with pytest.raises(RuntimeError):
        request(j, sent)
    assert len(sent) == dispatched
    result = evidence.recover(j.path)
    assert result["scenarios"] == dict(A="interrupted", B="unstarted", C="unstarted", D="unstarted")
    assert [a["state"] for a in result["attempts"]] == ([state] if state else [])
    assert result["estimated_usd"] is None
    if state == "completed":
        assert result["attempts"][0]["tokens"]["total"] == 1030
        assert Decimal(result["known_estimated_usd"]) == Decimal("0.0008625")
    else:
        assert result["known_estimated_usd"] is None


def test_write_error(tmp_path, monkeypatch):
    j = evidence.Journal(tmp_path, RATES)
    j.begin("A")
    sent = []
    def fail(file, data):
        file.write(data[:20])
        raise OSError
    monkeypatch.setattr(evidence, "write_synced", fail)
    with pytest.raises(OSError):
        request(j, sent)
    assert not sent and j.stopped
    assert "incomplete line 3" in evidence.recover(j.path)["issues"]


@pytest.mark.parametrize("status", [None, 429])
def test_failed_attempt(tmp_path, status):
    j = evidence.Journal(tmp_path, RATES)
    j.begin("A")
    sent = []
    request(j, sent)
    with pytest.raises((RuntimeError, ConnectionError)):
        request(j, sent, status=status)
    j.outcome(False)
    j.finish()
    result = j.export()
    assert result["scenarios"]["A"] == "failed"
    assert result["attempts"][1]["state"] == "failed"
    assert all(v is None for v in result["attempts"][1]["tokens"].values())
    assert Decimal(result["known_estimated_usd"]) == Decimal("0.0008625")
    assert not result["expenditure_complete"] and result["estimated_usd"] is None
    assert b"synthetic-private" not in j.path.read_bytes()


def test_between_scenarios(tmp_path):
    j = evidence.Journal(tmp_path, RATES, fault=interrupt("between_scenarios"))
    j.begin("A")
    with pytest.raises(OSError):
        j.outcome(True)
    assert evidence.recover(j.path)["scenarios"] == dict(A="passed", B="unstarted", C="unstarted", D="unstarted")


def test_capture_failure(tmp_path):
    j = evidence.Journal(tmp_path, RATES)
    j.begin("A")
    j.outcome(True)
    j.capture("chef", lambda: PNG)
    j.fault = interrupt("screenshot")
    with pytest.raises(OSError):
        j.capture("analytics", lambda: PNG)
    result = evidence.recover(j.path)
    assert result["scenarios"]["A"] == "passed"
    assert result["screenshots"] == dict(chef="verified", analytics="capture_failed")
    shot = j.directory / "chef.png"
    assert shot.read_bytes() == PNG
    shot.unlink()
    assert evidence.recover(j.path)["screenshots"]["chef"] == "missing"

@pytest.mark.parametrize("point", ["serialize", "write_report"])
def test_final_export_loss(tmp_path, point, monkeypatch):
    from app.ui_metrics import summarize
    monkeypatch.setenv("PANTRY_RATE_DATE", RATES[0].isoformat())
    monkeypatch.setenv("PANTRY_INPUT_PER_MILLION", "0.75")
    monkeypatch.setenv("PANTRY_GENERATED_PER_MILLION", "3.75")
    analytics = summarize([])
    assert analytics["rates"] == RATES
    assert date.fromisoformat(json.loads(evidence.encode(analytics))["rates"][0]) == RATES[0]
    j = evidence.Journal(tmp_path, RATES)
    j.begin("A")
    request(j, [])
    j.outcome(True)
    j.capture("chef", lambda: PNG)
    j.finish()
    expected = evidence.recover(j.path)
    original = j.path.read_bytes()

    def defect(boundary):
        if boundary == point:
            if point == "serialize":
                json.dumps(analytics)
            raise OSError

    j.fault = defect
    with pytest.raises(TypeError if point == "serialize" else OSError) as error:
        j.export()
    if point == "serialize":
        assert "date is not JSON serializable" in str(error.value)
    assert not (j.directory / "summary.json").exists()
    assert evidence.recover(j.path) == expected
    assert j.path.read_bytes() == original
    assert expected["screenshots"]["chef"] == "verified"
    assert expected["scenarios"]["A"] == "passed"
    assert expected["attempts"][0]["tokens"]["total"] == 1030


def test_limit_and_reconciliation(tmp_path, monkeypatch):
    j = evidence.Journal(tmp_path, RATES)
    sent = []
    for name in "ABC":
        j.begin(name)
        if name != "B":
            for _ in range(6):
                request(j, sent, thoughts=None if len(sent) == 2 else 10)
        if name == "C":
            with pytest.raises(RuntimeError):
                request(j, sent)
        j.outcome(True)
    j.finish()
    report = j.export()
    assert date.fromisoformat(report["pricing"]["pricing_date"]) == RATES[0]
    assert len(sent) == len(report["attempts"]) == report["priced_attempts"] == 12
    assert report["expenditure_complete"] and Decimal(report["estimated_usd"]) == Decimal("0.01035")
    assert report["tokens"] == dict(prompt=12000, output=240, thinking=None, total=12360)
    assert report["attempts"][2]["tokens"]["thinking"] is None
    assert report["attempts"][2]["residual"] == 10
    assert report == json.loads((j.directory / "summary.json").read_bytes())
    original = j.path.read_bytes()
    monkeypatch.setattr(socket, "socket", lambda *args: pytest.fail("Network access"))
    monkeypatch.setattr(evidence.Journal, "request", lambda *args: pytest.fail("Dispatch"))
    assert evidence.recover(j.path) == evidence.recover(j.path) == report
    assert j.path.read_bytes() == original


@pytest.mark.parametrize("damage", ["duplicate", "partial", "gap", "tamper"])
def test_damaged_journal(tmp_path, damage):
    j = evidence.Journal(tmp_path, RATES)
    j.begin("A")
    request(j, [])
    j.outcome(True)
    j.begin("B")
    j.outcome(False)
    j.finish()
    lines = j.path.read_bytes().splitlines(keepends=True)
    if damage == "duplicate":
        lines[4:4] = lines[2:4]
    elif damage == "partial":
        lines[-1] = lines[-1][:25]
    elif damage == "gap":
        del lines[6]
    else:
        lines[6] = lines[6].replace(b"false", b"true")
    data = b"".join(lines)
    j.path.write_bytes(data)
    r = evidence.recover(j.path)
    assert data == j.path.read_bytes()
    assert r["scenarios"]["A"] == "passed" and len(r["attempts"]) == 1
    assert r["attempts"][0]["tokens"]["total"] == 1030
    assert Decimal(r["known_estimated_usd"]) == Decimal("0.0008625")
    if damage == "duplicate":
        assert r["duplicate_events"] == 2 and r["tokens"]["total"] == 1030
        assert r["expenditure_complete"]
    elif damage == "partial":
        assert "incomplete line 8" in r["issues"] and r["scenarios"]["B"] == "failed"
    else:
        assert r["issues"] and r["scenarios"]["B"] == "interrupted"

@pytest.mark.parametrize("output,thinking,total,cost", [
    (30, 10, 1030, "0.0008625"),
    (20, 10, 1030, "0.0008625"),
    (20, 10, None, None),
    (20, 30, 1020, None),
])
def test_pricing(output, thinking, total, cost):
    rows = [dict(tokens=dict(prompt=1000, output=output, thinking=thinking, total=total))]
    result = evidence.accounting(rows, dict(input_rate=.75, generated_rate=3.75), True)
    assert result["estimated_usd"] == cost
    assert result["expenditure_complete"] == (cost is not None)
