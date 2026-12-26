"""Offline-only Streamlit rehearsal. Requires the existing read-only local cookbook."""
import argparse
import asyncio
from datetime import date
from decimal import Decimal
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

import httpx

from evaluation.smoke_journal import Journal, recover


def local_only(event, args):
    if event == "socket.connect" and isinstance(args[1], tuple) and args[1][0] not in ("127.0.0.1", "localhost", "::1"):
        raise PermissionError("Rehearsal is local only")


class CheckFailed(RuntimeError):
    pass


def require(value):
    if not value:
        raise CheckFailed("Smoke check did not pass")


class ScriptedTransport(httpx.AsyncBaseTransport):
    """No network transport. Verify the actual SDK request before scripted dispatch."""

    def __init__(self, journal):
        self.journal = journal
        self.sent = 0

    async def handle_async_request(self, request):
        from scripts.gemini_smoke import HOST, MODEL, _correlated
        body = json.loads(request.content)
        require(request.method == "POST" and request.url.host == HOST and
                request.url.path == f"/v1beta/models/{MODEL}:generateContent")
        g = body["generationConfig"]
        require(g["maxOutputTokens"] == 1024 and g["temperature"] == 0 and g["candidateCount"] == 1
                and g["thinkingConfig"]["thinking_level"] == "LOW" and _correlated(body["contents"]))
        names = [f["name"] for tool in body.get("tools", []) for f in tool["functionDeclarations"]]
        expected = ("search_recipes", "get_recipe_details", "get_recipe_details",
                    "propose_profile_update", "propose_profile_update")
        require(self.sent < len(expected) and names == [expected[self.sent]])

        async def send():
            attempts = recover(self.journal.path)["attempts"]
            require(len(attempts) == self.sent + 1 and attempts[-1]["state"] == "unknown")
            self.sent += 1
            if self.sent == 1:
                part = dict(functionCall=dict(name="search_recipes", args=dict(mode="hybrid", query="avocado toast")))
            elif self.sent <= 3:
                data = body["contents"][-1]["parts"][0]["functionResponse"]["response"]["data"]
                if self.sent == 2:
                    hit = data["candidates"][0]
                    args = {k: hit[k] for k in ("reference_id", "internal_id")}
                    part = dict(functionCall=dict(name="get_recipe_details", args=args))
                else:
                    part = dict(text=json.dumps(dict(intent="select", reference_ids=[data["reference_id"]])))
            else:
                part = dict(functionCall=dict(name="propose_profile_update", args=dict(changes=dict(servings=4))))
            #Synthetic counters include one absent thinking field. Generated tokens are billed once.
            usage = dict(promptTokenCount=1000, candidatesTokenCount=20, totalTokenCount=1030)
            if self.sent != 3:
                usage["thoughtsTokenCount"] = 10
            candidate = dict(finishReason="STOP", content=dict(role="model", parts=[part]))
            return httpx.Response(200, json=dict(candidates=[candidate], usageMetadata=usage))

        return await self.journal.request(len(request.content), send)


def rehearse(root):
    from google import genai
    from streamlit.testing.v1 import AppTest
    from app import config
    from app.tools import ToolDispatcher, readonly_repository
    from app.ui_metrics import summarize, rates
    from evaluation.smoke_capture import capture
    from scripts.migrate_json_to_mysql import DIGEST

    config.validate_database_config()
    require(config.DB_HOST in ("127.0.0.1", "localhost") and config.DB_NAME == "pantry_chef"
            and config.DB_USER.lower() != "root" and config.GEMINI_MODEL == "gemini-3.8-flash")
    require(rates() == (date(2026, 12, 25), .75, 3.75))
    journal = Journal(root, rates())
    print("Offline execution", journal.execution, flush=True)
    wire = ScriptedTransport(journal)
    original = genai.Client
    dispatch = ToolDispatcher.dispatch
    clients = []

    def fake_client(**kw):
        require(kw["api_key"] == "synthetic" and kw["http_options"].retry_options.attempts == 1)
        http = httpx.AsyncClient(transport=wire, follow_redirects=False, trust_env=False)
        clients.append(http)
        kw["http_options"].httpx_async_client = http
        return original(**kw)

    def counted(self, name, args):
        response = dispatch(self, name, args)
        journal.dispatch(name, response.ok)
        return response

    def start():
        page = AppTest.from_file(str(Path("streamlit_app.py").resolve()), default_timeout=180).run()
        require(not page.exception)
        return page

    def click(label):
        next(b for b in app.button if b.label == label).click().run()
        require(not app.exception)

    def nav(view):
        app.segmented_control[0].set_value(view).run()
        require(not app.exception)

    def ask(prompt):
        app.chat_input[0].set_value(prompt).run()
        require(not app.exception and not journal.blocked and not journal.stopped)

    app = start()
    kitchen = app.session_state["kitchen"]
    session = kitchen.session
    with patch.object(config, "GEMINI_API_KEY", "synthetic"), patch.object(genai, "Client", fake_client), \
            patch.object(ToolDispatcher, "dispatch", counted):
        try:
            journal.begin("A")
            require(len(kitchen.tools._registry) == 4 and not kitchen.tools.offline_substitutions)
            nav("My Pantry")
            for name, quantity, unit in [("avocado", 1, "count"), ("whole wheat bread", 2, "slice"),
                                         ("lemon juice", 1, "tbsp"), ("salt", 1, "tsp")]:
                for widgets, label, value in [(app.text_input, "Ingredient", name),
                                               (app.number_input, "Quantity", float(quantity)),
                                               (app.text_input, "Unit", unit)]:
                    next(w for w in widgets if w.label == label).set_value(value)
                click("Review addition")
                click("Confirm changes")
            baseline = session.snapshot()
            nav("Discover")
            app.text_input(key="query").set_value("avocado toast").run()
            app.selectbox(key="ranking").select("Structured").run()
            nav("Assistant")
            require(not app.toggle[0].value)
            app.toggle[0].set_value(True).run()
            ask("Recommend avocado toast")
            old = kitchen.detail
            with readonly_repository() as repo:
                canonical = repo.get_stored_by_source(DIGEST, "R019")
                require(old and old.recipe == canonical.recipe and old.internal_id == canonical.internal_id
                        and old.fully_feasible and kitchen.search_service.mode == "hybrid"
                        and session.snapshot() == baseline and wire.sent == 3)
            journal.outcome(True)

            journal.begin("B")
            ask("Show details for R019")
            require(old == kitchen.detail and wire.sent == 3 and session.snapshot() == baseline)
            journal.outcome(True)
            journal.capture("chef", lambda: capture(app, "chef"))

            journal.begin("C")
            for decision in ("Reject changes", "Confirm changes"):
                if not app.toggle[0].value:
                    app.toggle[0].set_value(True).run()
                ask("Set my servings to 4")
                expected = baseline.profile.model_copy(update={"servings": 4})
                require(session.pending_update().proposed_profile == expected and session.snapshot() == baseline)
                other = start().session_state["kitchen"]
                require(not other.session.pending_update() and not other.session.snapshot().profile.pantry
                        and not other.cards and not other.events)
                click(decision)
                require(not session.pending_update())
                if decision == "Reject changes":
                    require(session.snapshot() == baseline and not app.toggle[0].value)
            require(session.snapshot().profile == expected and not kitchen.cards and not kitchen.detail)
            from app.session import SessionError
            try:
                session.resolve_reference(old.reference_id, old.internal_id)
            except SessionError as exc:
                require(str(exc) in ("INVALID_REFERENCE", "STALE_REFERENCE"))
            else:
                raise CheckFailed("Reference retained")
            nav("Discover")
            require(app.text_input(key="query").value == "avocado toast"
                    and app.selectbox(key="ranking").value == "Structured")
            click("Find recipes")
            click("View recipe")
            require(kitchen.detail.recipe == canonical.recipe and kitchen.detail.requested_servings == 4
                    and {x.name: x.shortfall for x in kitchen.detail.requirements}
                    == {"whole wheat bread": 2, "avocado": 1, "lemon juice": 15, "salt": 0})
            journal.outcome(True)

            journal.begin("D")
            nav("Assistant")
            app.toggle[0].set_value(True).run()
            ask("Show details for R999")
            require("outside" in kitchen.messages[-1][1] and session.snapshot().profile == expected)
            nav("Analytics")
            count = len(kitchen.events)
            app.run()
            audit = summarize(kitchen.events)
            partial = recover(journal.path)
            require(not app.exception and len(kitchen.events) == count and wire.sent == audit["attempts"] == 5
                    and audit["dispatched"] == len(partial["dispatches"]) and audit["native"] == 4
                    and audit["internal"] == audit["dispatched"] - 4 and audit["totals"]["thinking"] is None
                    and audit["rows"][2]["residual"] == 10 and session.snapshot().profile == expected)
            journal.outcome(True)
            journal.capture("analytics", lambda: capture(app, "analytics"))
            journal.finish()
            report = journal.export()
            require(report == json.loads((journal.directory/"summary.json").read_bytes()) == recover(journal.path)
                    and report["tokens"] == audit["totals"] and not report["issues"]
                    and abs(Decimal(report["estimated_usd"]) - Decimal(str(audit["estimate"]))) < Decimal("1e-12")
                    and set(report["screenshots"].values()) == {"verified"})
            print("Mock only", report["scenarios"], report["tokens"], report["estimated_usd"])
        except CheckFailed:
            if journal.active and not journal.stopped and not journal.blocked:
                journal.outcome(False)
            raise
        finally:
            kitchen.search_service.close()
            for client in clients:
                if not client.is_closed:
                    asyncio.run(client.aclose())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mock", required=True, action="store_true")
    parser.parse_args()
    sys.addaudithook(local_only)
    os.environ.update(GEMINI_API_KEY="synthetic", PANTRY_CHEF_DEMO="0", HF_HUB_OFFLINE="1",
                      HF_HUB_DISABLE_TELEMETRY="1", TRANSFORMERS_OFFLINE="1", ANONYMIZED_TELEMETRY="False",
                      PANTRY_RATE_DATE="2026-12-25", PANTRY_INPUT_PER_MILLION="0.75",
                      PANTRY_GENERATED_PER_MILLION="3.75")
    rehearse(Path("reports/5A-mock"))
