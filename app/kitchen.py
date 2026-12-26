"""Per-browser application state. No shared user objects or persistent writes."""
import asyncio
from secrets import token_hex
from time import monotonic

from app.agent import ChefAgent
from app.context import ContextStrategy
from app.prompts import detail_intent, no_cooking
from app.ui_services import ConversationPort, LocalSearch, VariationDemo

from app.session import ChefSession, SessionError
from app.tools import ToolDispatcher
from app.demo import DIGEST, Access, cloud, snapshot


class Kitchen:
    def __init__(self, tools=None):
        self.search_service = LocalSearch()
        self.access = Access()
        binding = {"repository_factory": snapshot} if cloud() else {}
        self.tools = tools or ToolDispatcher(ChefSession(DIGEST), retrieval_service=self.search_service.rank, **binding)
        self.session = self.tools.session
        self.ticket = token_hex(12)
        self.messages = []
        self.cards = []
        self.detail = None
        self.page = None
        self.notice = None
        self.events = []
        self.demo = None
        self.video = None
        self.video_events = []
        self.cook_now = False

    def dispatch(self, name, **args):
        start = monotonic()
        response = self.tools.dispatch(name, args)
        self.events.append(dict(action=name, ms=(monotonic()-start)*1000, internal=1,
                                error=None if response.ok else response.error.code,
                                mode=getattr(getattr(response, "data", None), "effective_mode", None),
                                fallback=getattr(getattr(response, "data", None), "fallback_reason", None)))
        if not response.ok:
            raise SessionError(response.error.code)
        return response.data

    def propose(self, changes):
        self.dispatch("propose_profile_update", changes=changes)

    def stock(self, index, item):
        pantry = list(self.session.snapshot().profile.model_dump()["pantry"] or [])
        if index is None:
            pantry.append(item)
        elif item is None:
            del pantry[index]
        else:
            pantry[index] = item
        self.propose({"pantry":pantry})

    def decide(self, proposal, accept):
        if accept:
            self.session.confirm_update(proposal.proposal_id, proposal.base_revision)
            self.clear_results()
            self.notice = ("success", "Kitchen updated. Search again for current matches.")
        else:
            self.session.reject_update(proposal.proposal_id, proposal.base_revision)
            self.notice = ("info", "Changes discarded. Your kitchen is unchanged.")

    def clear_results(self):
        self.detail = self.page = None
        self.cook_now = False
        self.cards = []

    def lookup(self, key, internal_id):
        data = self.dispatch("get_recipe_details", reference_id=key, internal_id=internal_id)
        task = self.session.context_snapshot().task
        if ((task.get("no_cook") and not no_cooking(data.recipe))
                or ((self.cook_now or task.get("cook_now")) and not data.fully_feasible)):
            raise SessionError("RECIPE_INELIGIBLE")
        return data

    def discover(self, query, mode, cook_now):
        if self.session.pending_update():
            raise SessionError("PENDING")
        self.clear_results()
        task = self.session.context_snapshot().task
        if task.get("unresolved"):
            raise SessionError("UNRESOLVED")
        page = self.dispatch("search_recipes", query=query, mode=mode, top_k=5,
                             cook_now=cook_now or task.get("cook_now", False),
                             constraints=task.get("constraints", {}))
        self.cook_now = cook_now
        cards = []
        for hit in page.candidates:
            try:
                detail = self.lookup(hit.reference_id, hit.internal_id)
            except SessionError as exc:
                if str(exc) == "RECIPE_INELIGIBLE":
                    continue
                raise
            cards.append((detail, hit.scores))
        self.page, self.cards = page, cards

    def select(self, key, internal_id):
        self.detail = None
        if self.session.pending_update():
            raise SessionError("PENDING")
        if not any(d.reference_id == key and d.internal_id == internal_id for d, _ in self.cards):
            raise SessionError("INVALID_REFERENCE")
        try:
            self.detail = self.lookup(key, internal_id)
        except SessionError:
            self.clear_results()
            raise

    def start_demo(self):
        self.demo = VariationDemo()

    def local_selection(self, text):
        if text.lower().strip(" .?!") in {"what am i missing", "what ingredients am i missing",
                                          "what do i need", "missing ingredients", "what's missing",
                                          "what ingredients do i need"}:
            text = "show details"
        elif not self.cards:
            return False
        choices = [d.model_dump(include={"reference_id", "internal_id", "external_id"}) for d, _ in self.cards]
        task = {"presented":choices}
        if self.detail or len(choices) == 1:
            task["selected"] = self.detail.model_dump(include={"reference_id","internal_id"}) if self.detail else choices[0]
        intent = detail_intent(text, task)
        if not intent or intent.action not in {"details", "ambiguous", "invalid_reference"}:
            return False
        if intent.action == "details":
            choice = task["selected"]
            self.select(choice["reference_id"], choice["internal_id"])
            answer = "See the current quantities and shortfalls below."
        elif intent.action == "invalid_reference":
            answer = "That reference is outside your current results."
        else:
            answer = "Choose a recipe by its ID or position first."
        self.messages.append(("assistant", answer))
        return True

    def ask(self, text, enabled=False, model=None):
        if self.session.pending_update():
            raise SessionError("PENDING")
        if not text.strip() or len(text) > 2000:
            raise ValueError("Invalid message")
        self.messages.append(("user", text))
        if not self.session.context_snapshot().task.get("unresolved") and self.local_selection(text):
            return
        if enabled and not self.access.submit("chat"):
            self.notice = ("warning", "Gemini access unavailable or chat limit reached.")
            return
        port = model or ConversationPort(enabled, self.access)
        agent = ChefAgent(port, self.tools, strategy=ContextStrategy.SELECTIVE)
        self.search_service.mode = None
        self.search_service.fallback = None

        async def turn():
            try:
                return await agent.run_turn(text)
            finally:
                if isinstance(port, ConversationPort):
                    await port.close()

        result = asyncio.run(turn())
        m = result.metrics
        attempts = getattr(port, "attempts", m.model_requests)
        self.events.append(dict(action="chat", ms=m.total_latency_ms, metrics=m, attempts=attempts,
                                mode=self.search_service.mode, fallback=self.search_service.fallback,
                                error=m.termination_reason if result.status == "failed" or
                                m.termination_reason == "deterministic_fallback" else None))
        if m.retrieval_calls or result.recipes or result.status in {"clarification_required", "no_match"}:
            self.clear_results()
        if result.recipes:
            self.cards = [(d, None) for d in result.recipes]
            if len(self.cards) == 1:
                self.detail = self.cards[0][0]
            answer = "Verified against your current kitchen. See recipe details below."
        elif result.profile:
            p = result.profile.profile
            answer = "\n".join([
                "Confirmed kitchen",
                "Diet · " + (", ".join(p.dietary_preference) or "No preference"),
                "Allergies · " + (", ".join(p.allergies) or "None recorded"),
                "Equipment · " + ("Unspecified" if p.available_equipment is None else
                                  ", ".join(e.name for e in p.available_equipment) or "None"),
                f"Servings · {p.servings or 'Original'}",
                f"Skill · {p.skill_level or 'Unspecified'}",
                f"Maximum minutes · {p.max_cooking_time_mins or 'Unspecified'}",
                "Pantry · " + ("Unspecified" if p.pantry is None else f"{len(p.pantry)} items"),
            ])
        else:
            answer = ERRORS.get(m.termination_reason, result.explanation)
        for warning in result.warnings:
            answer += "\n" + warning
        self.messages.append(("assistant", answer))

    def submit(self, ticket: str, action, *args) -> None:
        """Consume the rendered action before any I/O, including a failing attempt."""
        if ticket != self.ticket:
            return
        self.ticket = token_hex(12)
        self.notice = None
        try:
            action(*args)
        except SessionError as error:
            self.notice = ("error", ERRORS.get(str(error), "This action is unavailable. Check your selection."))
        except ValueError:
            self.notice = ("error", "Check names, positive quantities and profile settings.")
        except Exception:
            self.notice = ("error", "Could not complete this action. Check your local configuration.")


ERRORS = {
    "UNRESOLVED": "Clarify the current request in the assistant or start a new task there.",
    "RECIPE_INELIGIBLE": "This recipe no longer meets the current restrictions.",
    "PENDING": "Review the pending changes first.",
    "REPOSITORY_UNAVAILABLE": "Cookbook unavailable. Check the local MySQL service and runtime account.",
    "RETRIEVAL_UNAVAILABLE": "Search is unavailable. Check the cookbook connection.",
    "STALE_REFERENCE": "This selection has expired. Search again.",
    "INVALID_REFERENCE": "This recipe is outside your current results.",
    "INVALID_PROFILE_UPDATE": "No valid changes to review.",
}
