"""Provider-independent cooking assistant contracts and orchestration."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass, field, replace
from threading import BoundedSemaphore
from time import monotonic
from typing import Literal, Protocol

from pydantic import Field, ValidationError

from app.context import (
    ContextBudget, ContextBuilder, ContextOverflow, ContextStrategy, estimate_tokens, serialized_size,
)
from app.prompts import Intent, dish_name, interpret, no_cooking
from app.session import Contract, PendingProfileUpdate, ProfileSnapshot, SessionError

from app.tools import (
    SubstitutionResult, ValidateSubstitutionArgs,
    GetProfileArgs, GetRecipeDetailsArgs, ProposeProfileUpdateArgs, SearchRecipesArgs,
    RecipeDetailsResult, RecipeSummary, SearchRecipesResult, ToolDispatcher, ToolResponse,
)


TOOL_SCHEMAS = {
    "get_profile": GetProfileArgs,
    "propose_profile_update": ProposeProfileUpdateArgs,
    "search_recipes": SearchRecipesArgs,
    "get_recipe_details": GetRecipeDetailsArgs,
}


SUBSTITUTION_SCHEMAS = {
    **TOOL_SCHEMAS,
    "find_substitutions": GetRecipeDetailsArgs,
    "validate_substitution": ValidateSubstitutionArgs,
}


@dataclass(frozen=True)
class TokenUsage:
    prompt: int | None = None
    output: int | None = None
    thinking: int | None = None
    total: int | None = None


@dataclass(frozen=True)
class ModelToolCall:
    call_id: str | None
    name: str
    arguments: dict


@dataclass(frozen=True)
class ModelReply:
    text: str | None = None
    calls: tuple[ModelToolCall, ...] = ()
    provider_content: object | None = None
    usage: TokenUsage = TokenUsage()
    finish_reason: str | None = None


@dataclass(frozen=True)
class Exchange:
    reply: ModelReply
    responses: tuple[dict, ...]


@dataclass(frozen=True)
class ModelRequest:
    system_instruction: str
    message: str
    history: tuple[Exchange, ...] = ()
    max_output_tokens: int | None = None
    substitutions: bool = False


def _neutral_size(request: ModelRequest) -> int:
    exchanges = []
    for exchange in request.history:
        native = exchange.reply.provider_content
        if native is None:
            native = {"text": exchange.reply.text, "calls": [vars(c) for c in exchange.reply.calls]}
        elif hasattr(native, "model_dump_json"):
            native = native.model_dump_json(exclude_none=True)
        exchanges.append({"content": native, "responses": exchange.responses})
    return serialized_size(dict(
        system=request.system_instruction, message=request.message, history=exchanges,
        declarations={name: schema.model_json_schema() for name, schema in
                      (SUBSTITUTION_SCHEMAS if request.substitutions else TOOL_SCHEMAS).items()},
        max_output_tokens=request.max_output_tokens,
    ))


class ModelPort(Protocol):
    async def generate(self, request: ModelRequest, *, timeout_seconds: float) -> ModelReply: ...


class ModelError(Exception):
    """A provider failure with no provider payload or private request data."""

    def __init__(self, transient: bool = False) -> None:
        super().__init__("Model unavailable")
        self.transient = transient


class AgentLimits(Contract, frozen=True):
    max_model_requests: int = Field(default=6, ge=1, le=6)
    max_tool_calls: int = Field(default=8, ge=1, le=8)
    max_retries: int = Field(default=1, ge=0, le=1)
    turn_timeout_seconds: float = Field(default=60, gt=0, le=60)
    request_timeout_seconds: float = Field(default=20, gt=0, le=20)


class RequestSize(Contract):
    serialized_bytes: int
    estimated_input_tokens: int
    reserved_output_tokens: int
    history_included: bool
    provider_format: bool
    usage: TokenUsage = TokenUsage()


class TurnMetrics(Contract):
    requests: list[RequestSize] = Field(default_factory=list)
    serialized_bytes: int = 0
    estimated_input_tokens: int = 0
    reserved_turn_tokens: int = 0
    model_requests: int = 0
    tool_calls: int = 0
    successful_tool_calls: int = 0
    rejected_tool_calls: int = 0
    failed_tool_calls: int = 0
    retrieval_calls: int = 0
    detail_calls: int = 0
    enrichment_calls: int = 0
    retries: int = 0
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    thinking_tokens: int | None = None
    total_tokens: int | None = None
    model_latency_ms: float = 0
    tool_latency_ms: float = 0
    total_latency_ms: float = 0
    termination_reason: str = ""


def _record_usage(metrics: TurnMetrics, usage: TokenUsage) -> None:
    """An aggregate is known only when every attempted request supplied that count."""
    for key in ("prompt", "output", "thinking", "total"):
        count = getattr(usage, key)
        previous = getattr(metrics, key + "_tokens") if metrics.model_requests > 1 else 0
        value = previous + count if previous is not None and type(count) is int and count >= 0 else None
        setattr(metrics, key + "_tokens", value)


class AgentResult(Contract):
    status: Literal["success", "partial_match", "no_match", "clarification_required",
                    "confirmation_required", "unsupported", "fallback", "failed"]
    explanation: str
    recipes: list[RecipeSummary | RecipeDetailsResult] = Field(default_factory=list)
    substitution: SubstitutionResult | None = None
    pending_proposal: PendingProfileUpdate | None = None
    profile: ProfileSnapshot | None = None
    warnings: list[str] = Field(default_factory=list)
    metrics: TurnMetrics = Field(default_factory=TurnMetrics)


class Selection(Contract):
    """The model can select evidence but cannot author factual fields."""

    intent: Literal["select", "profile", "clarify", "unsupported", "no_match"]
    reference_ids: list[str] = Field(default_factory=list, max_length=5)


def _clarify(action: str) -> AgentResult:
    return AgentResult(
        status="unsupported" if action == "unsupported" else "clarification_required",
        explanation=("That operation is unsupported." if action == "unsupported" else
                     "Restate the complete request, e.g. 'clarification: vegan dinner'. "
                     "Use 'new task dinner' to reset temporary filters. "
                     "For stock, specify add or set a total."),
    )


def _render(data: RecipeDetailsResult) -> str:
    recipe = data.recipe
    status = "Required amounts covered." if data.fully_feasible else "Not verified for cooking now."
    lines = [f"{recipe.name} ({data.external_id}). {status}"]
    for label, minutes in (("Preparation", recipe.prep_time_mins), ("Cooking", recipe.cook_time_mins)):
        lines.append(f"{label} {minutes} min." if minutes is not None else f"{label} time unknown.")
    if recipe.servings:
        lines.append(f"Original servings {recipe.servings}.")
    if data.requested_servings:
        lines.append(f"Requested servings {data.requested_servings}.")
    for line in data.requirements:
        need = f"{line.required} {line.unit}" if line.required is not None else "unknown amount"
        lines.append(f"{line.name} requires {need}. {line.status.capitalize()}. {line.explanation}")
    return " ".join(lines)


class _Stop(Exception):
    """A fixed termination code, never provider text."""


#No unbounded executor queue. A slot stays occupied until the actual worker exits.
_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="chef")
_SLOTS = BoundedSemaphore(4)


_MODEL_SLOTS = BoundedSemaphore(8)


async def _generate(model: ModelPort, request: ModelRequest, timeout: float) -> ModelReply:
    """Bound caller waiting even if transport cancellation cleanup takes longer."""
    if not _MODEL_SLOTS.acquire(blocking=False):
        raise ModelError()
    try:
        task = asyncio.create_task(model.generate(request, timeout_seconds=timeout))
    except Exception:
        _MODEL_SLOTS.release()
        raise

    def finished(done: asyncio.Task) -> None:
        _MODEL_SLOTS.release()
        if not done.cancelled():
            done.exception()

    task.add_done_callback(finished)
    try:
        completed, _ = await asyncio.wait([task], timeout=timeout)
        if not completed:
            raise TimeoutError()
        return task.result()
    finally:
        if not task.done():
            task.cancel()


async def _dispatch(tools: ToolDispatcher, call: ModelToolCall, remaining: float) -> ToolResponse:
    if not _SLOTS.acquire(blocking=False):
        raise _Stop("workers_busy")
    try:
        worker = _POOL.submit(tools.dispatch, call.name, call.arguments)
    except Exception:
        _SLOTS.release()
        raise
    worker.add_done_callback(lambda _: _SLOTS.release())
    return await asyncio.wait_for(asyncio.wrap_future(worker), timeout=remaining)


@dataclass
class _Turn:
    message: str
    tools: ToolDispatcher
    deadline: float
    metrics: TurnMetrics
    intent: Intent = Intent("clarify")
    optional_history: str = ""
    history: list[Exchange] = field(default_factory=list)
    seen: set[str] = field(default_factory=set)
    discovery: SubstitutionResult | None = None
    page: SearchRecipesResult | None = None
    details: dict[str, RecipeDetailsResult] = field(default_factory=dict)
    profile: ProfileSnapshot | None = None

    def remaining(self) -> float:
        seconds = self.deadline - monotonic()
        if seconds <= 0:
            raise TimeoutError()
        return seconds


class ChefAgent:
    """One sequential tool loop. Never publish from a worker thread."""

    def __init__(self, model: ModelPort, dispatcher: ToolDispatcher,
                 limits: AgentLimits = AgentLimits(), *,
                 strategy: ContextStrategy = ContextStrategy.SELECTIVE,
                 budget: ContextBudget = ContextBudget()) -> None:
        self.model = model
        self.dispatcher = dispatcher
        self.limits = limits
        self.context = ContextBuilder(strategy, budget)

    async def run_turn(self, message: str, *, prior_messages: tuple[str, ...] = ()) -> AgentResult:
        start = monotonic()
        deadline = start + self.limits.turn_timeout_seconds
        metrics = TurnMetrics()
        session = self.dispatcher.session
        reason = "internal_error"
        result = None
        try:
            if type(message) is not str or not message.strip() or len(message) > self.context.budget.max_user_chars:
                raise _Stop("invalid_message")
            with session.agent_turn() as draft:
                turn = _Turn(message, self.dispatcher.for_session(draft), deadline, metrics)
                turn.optional_history = self.context.optional_history(prior_messages)
                async with asyncio.timeout(turn.remaining()):
                    answer = await self._loop(turn)
                turn.remaining()
                session.publish_turn(draft, deadline)
                result = answer
                reason = metrics.termination_reason or result.status
        except TimeoutError:
            reason = "deadline"
        except ContextOverflow as exc:
            reason = str(exc)
            result = AgentResult(status="clarification_required",
                                 explanation="The required evidence exceeds the context budget. Narrow the request.")
        except (SessionError, _Stop) as exc:
            reason = str(exc)
        except ModelError:
            reason = "model_unavailable"
        except Exception:
            reason = "internal_error"
        if result is None:
            result = AgentResult(status="failed", explanation="Unable to verify a response.")
        metrics.termination_reason = reason
        metrics.total_latency_ms = (monotonic() - start) * 1000
        result.metrics = metrics
        return result

    def _plan(self, turn: _Turn, request: ModelRequest) -> tuple[ModelRequest, RequestSize]:
        """Measure native bytes when available. Plain fake ports use a neutral envelope."""
        measure = getattr(self.model, "serialized_size", None)
        metrics = turn.metrics
        for prefix in ([turn.optional_history, ""] if turn.optional_history else [""]):
            candidate = replace(request, message=prefix + turn.message)
            if measure is not None:
                size = measure(candidate)
            else:
                size = _neutral_size(candidate)
            if self.context.fits(size, metrics.reserved_turn_tokens):
                turn.optional_history = prefix
                return candidate, RequestSize(
                    serialized_bytes=size, estimated_input_tokens=estimate_tokens(size),
                    reserved_output_tokens=self.context.budget.max_output_tokens,
                    history_included=bool(prefix), provider_format=measure is not None,
                )
        raise ContextOverflow("context_overflow")

    async def _request(self, turn: _Turn) -> ModelReply:
        memory = turn.tools.session.context_snapshot()
        if turn.intent.action in {"details", "substitutions"} and not memory.task.get("selected"):
            raise _Stop("STALE_REFERENCE")
        instructions = self.context.instructions(memory, turn.intent)
        if turn.tools.offline_substitutions:
            instructions = instructions.replace("four declared tools", "six declared tools", 1)
            instructions += ("\nFor substitutions use find_substitutions for the selected reference, "
                             "then validate_substitution with one eligible plan's exact rule_ids. "
                             "If none is eligible return no_match. Never invent or confirm rules.")
        request = ModelRequest(instructions, turn.message, tuple(turn.history),
                               self.context.budget.max_output_tokens, turn.tools.offline_substitutions)
        metrics = turn.metrics
        retry = False
        while metrics.model_requests < self.limits.max_model_requests:
            planned, entry = self._plan(turn, request)
            timeout = min(turn.remaining(), self.limits.request_timeout_seconds)
            metrics.retries += int(retry)
            metrics.requests.append(entry)
            metrics.serialized_bytes += entry.serialized_bytes
            metrics.estimated_input_tokens += entry.estimated_input_tokens
            metrics.reserved_turn_tokens += entry.estimated_input_tokens + entry.reserved_output_tokens
            started = monotonic()
            metrics.model_requests += 1
            usage = TokenUsage()
            try:
                reply = await _generate(self.model, planned, timeout)
                if not isinstance(reply, ModelReply) or not isinstance(reply.usage, TokenUsage):
                    raise _Stop("malformed_reply")
                usage = reply.usage
                if monotonic() - started >= timeout:
                    raise TimeoutError()
                return reply
            except (TimeoutError, ModelError) as exc:
                transient = isinstance(exc, TimeoutError) or exc.transient
                turn.remaining()
                if (not transient or metrics.retries >= self.limits.max_retries
                        or metrics.model_requests >= self.limits.max_model_requests):
                    raise ModelError() from None
                retry = True
            finally:
                metrics.model_latency_ms += (monotonic() - started) * 1000
                entry.usage = usage
                if type(usage.total) is int:
                    metrics.reserved_turn_tokens += max(
                        0, usage.total - entry.estimated_input_tokens - entry.reserved_output_tokens
                    )
                _record_usage(metrics, usage)
        raise _Stop("request_limit")

    async def _fallback(self, turn: _Turn) -> AgentResult:
        """Only execute a validated read. Never replay a proposal or infer a missing edit."""
        if turn.intent.action == "profile":
            if not turn.profile:
                await self._execute(turn, ModelToolCall(None, "get_profile", {}))
            answer = AgentResult(status="fallback", explanation="Confirmed profile.", profile=turn.profile)
        elif turn.intent.action in {"search", "details"}:
            if turn.intent.action == "search":
                if turn.page is None:
                    await self._execute(turn, ModelToolCall(None, "search_recipes", {"mode": "structured"}))
                keys = [item.reference_id for item in turn.page.candidates]
            else:
                item = turn.tools.session._task["selected"]
                if not turn.details:
                    await self._execute(turn, ModelToolCall(None, "get_recipe_details", item))
                keys = list(turn.details)
            selection = Selection(intent="select" if keys else "no_match", reference_ids=keys)
            answer = await self._finish(turn, selection)
            if answer.status == "success":
                answer.status = "fallback"
        else:
            raise _Stop("model_unavailable")
        answer.warnings.append("Model unavailable. Used deterministic checks only.")
        turn.metrics.termination_reason = "deterministic_fallback"
        return answer

    def _authorize(self, turn: _Turn, call: ModelToolCall, args: Contract) -> ModelToolCall:
        """Constrain even valid provider arguments to the user's current task."""
        task = turn.tools.session._task
        if turn.intent.action == "substitutions" or call.name in {"find_substitutions", "validate_substitution"}:
            if (turn.intent.action != "substitutions" or call.name not in {"find_substitutions", "validate_substitution"}
                    or args.model_dump(exclude={"rule_ids"}) != task.get("selected")):
                raise _Stop("invalid_reference")
            if call.name == "validate_substitution":
                if not turn.discovery or not any(
                    p.outcome == "eligible" and [d.rule_id for d in p.decisions] == args.rule_ids
                    for p in turn.discovery.review.plans
                ):
                    raise _Stop("unverified_plan")
            return call
        if call.name == "propose_profile_update":
            if turn.intent.action != "update":
                raise _Stop("unauthorized_update")
            expected = ProposeProfileUpdateArgs.model_validate(turn.intent.patch)
            if args.model_dump(exclude_unset=True) != expected.model_dump(exclude_unset=True):
                raise _Stop("unexpected_update")
            return ModelToolCall(call.call_id, call.name, turn.intent.patch)
        if call.name == "search_recipes":
            if turn.intent.action != "search":
                raise _Stop("unexpected_search")
            values = task["constraints"]
            if args.constraints:
                extra = args.constraints.model_dump(exclude_unset=True)
                for key, value in extra.items():
                    if value != values.get(key):
                        raise _Stop("unverified_constraint")
            return ModelToolCall(call.call_id, call.name, {
                **call.arguments, "constraints": values, "cook_now": task.get("cook_now", False),
            })
        if call.name == "get_recipe_details":
            if turn.intent.action == "details":
                valid = [task["selected"]]
            else:
                valid = [{"reference_id": c.reference_id, "internal_id": c.internal_id}
                         for c in turn.page.candidates] if turn.page else []
            if call.arguments not in valid:
                raise _Stop("invalid_reference")
        return call

    async def _finish(self, turn: _Turn, selection: Selection) -> AgentResult:
        task = turn.tools.session._task
        if selection.intent in {"clarify", "unsupported"}:
            task["unresolved"] = True
            return _clarify(selection.intent)
        if selection.intent == "profile" and turn.profile and turn.intent.action == "profile":
            return AgentResult(status="success", explanation="Confirmed profile.", profile=turn.profile)
        if turn.intent.action not in {"search", "details"}:
            raise _Stop("unverified_reply")
        if not turn.page and not turn.details:
            raise _Stop("unverified_reply")
        available = {c.reference_id: c.internal_id for c in turn.page.candidates} if turn.page else {
            key: d.internal_id for key, d in turn.details.items()
        }
        if selection.intent not in {"select", "no_match"}:
            raise _Stop("unverified_reply")
        if selection.intent == "select" and not selection.reference_ids:
            raise _Stop("invalid_reference")
        verified = []
        for key in selection.reference_ids:
            if key not in available:
                raise _Stop("invalid_reference")
            if key not in turn.details:
                await self._execute(turn, ModelToolCall(None, "get_recipe_details", {
                    "reference_id": key, "internal_id": available[key],
                }))
            data = turn.details[key]
            if task.get("dish") and dish_name(data.recipe.name) != dish_name(task["dish"]):
                continue
            if task.get("no_cook") and not no_cooking(data.recipe):
                continue
            if task.get("cook_now") and not data.fully_feasible:
                continue
            verified.append(data)
        warnings = []
        if task.get("constraints") or task.get("no_cook") or task.get("cook_now"):
            warnings.append("Temporary task filters apply. Your confirmed profile is unchanged.")
        if turn.page and turn.page.fallback_reason:
            warnings.append("Structured ranking used: " + turn.page.fallback_reason)
        if not verified:
            task.pop("selected", None)
            message = "No verified match among the candidates checked."
            if turn.page and not turn.page.candidates:
                message = turn.page.explanation
            return AgentResult(status="no_match", explanation=message, warnings=warnings)
        if len(verified) == 1:
            task["selected"] = {"reference_id": verified[0].reference_id,
                                "internal_id": verified[0].internal_id}
        else:
            task.pop("selected", None)
        for data in verified:
            turn.tools.session.resolve_reference(data.reference_id, data.internal_id)
        complete = all(d.fully_feasible for d in verified)
        return AgentResult(status="success" if complete else "partial_match",
                           explanation="\n".join(_render(d) for d in verified),
                           recipes=verified, warnings=warnings)

    async def _project(self, turn: _Turn, response: ToolResponse) -> dict:
        """Enrich only the evaluation baseline, through the same bounded dispatcher."""
        if (self.context.strategy == ContextStrategy.FULL
                and isinstance(response.data, SearchRecipesResult)):
            for item in response.data.candidates:
                await self._execute(turn, ModelToolCall(None, "get_recipe_details", {
                    "reference_id": item.reference_id, "internal_id": item.internal_id,
                }), enrichment=True)
        projection = self.context.project(response, turn.details)
        self.context.check_response(projection)
        return projection

    async def _execute(self, turn: _Turn, call: ModelToolCall, *,
                       enrichment: bool = False) -> ToolResponse:
        metrics = turn.metrics
        if metrics.tool_calls >= self.limits.max_tool_calls:
            raise _Stop("tool_limit")
        metrics.tool_calls += 1
        schemas = SUBSTITUTION_SCHEMAS if turn.tools.offline_substitutions else TOOL_SCHEMAS
        if (not isinstance(call, ModelToolCall) or type(call.name) is not str
                or call.name not in schemas or type(call.arguments) is not dict):
            metrics.rejected_tool_calls += 1
            raise _Stop("invalid_call")
        try:
            args = schemas[call.name].model_validate(call.arguments, strict=True)
        except (ValueError, TypeError, OverflowError):
            metrics.rejected_tool_calls += 1
            raise _Stop("invalid_arguments") from None
        try:
            call = self._authorize(turn, call, args)
        except _Stop:
            metrics.rejected_tool_calls += 1
            raise
        normalized = schemas[call.name].model_validate(call.arguments, strict=True)
        key = json.dumps([call.name, normalized.model_dump()], sort_keys=True, allow_nan=False)
        if key in turn.seen:
            metrics.rejected_tool_calls += 1
            raise _Stop("repeated_call")
        if enrichment:
            metrics.enrichment_calls += 1
        else:
            turn.seen.add(key)
        metrics.retrieval_calls += int(call.name == "search_recipes")
        metrics.detail_calls += int(call.name == "get_recipe_details")
        started = monotonic()
        try:
            response = await _dispatch(turn.tools, call, turn.remaining())
            turn.remaining()
        except (Exception, asyncio.CancelledError):
            metrics.failed_tool_calls += 1
            raise
        finally:
            metrics.tool_latency_ms += (monotonic() - started) * 1000
        if not response.ok:
            metrics.failed_tool_calls += 1
            raise _Stop(response.error.code)
        metrics.successful_tool_calls += 1
        data = response.data
        if isinstance(data, SearchRecipesResult):
            turn.tools.session._task.pop("selected", None)
            turn.page = data
            turn.details.clear()
        elif isinstance(data, RecipeDetailsResult):
            turn.details[data.reference_id] = data
        elif isinstance(data, ProfileSnapshot):
            turn.profile = data
        return response

    async def _loop(self, turn: _Turn) -> AgentResult:
        session = turn.tools.session
        if session.pending_variation():
            return AgentResult(status="confirmation_required",
                               explanation="Confirm or reject the pending variation in the application.")
        pending = session.pending_update()
        if pending:
            return AgentResult(status="confirmation_required", pending_proposal=pending,
                               explanation="Confirm or reject the pending change before continuing.")
        task = deepcopy(session._task)
        turn.intent = interpret(turn.message, session.snapshot().profile, task)
        if turn.intent.action == "substitutions" and not turn.tools.offline_substitutions:
            return _clarify("unsupported")
        if turn.intent.action in {"clarify", "unsupported"}:
            session._task["unresolved"] = True
            return _clarify(turn.intent.action)
        if turn.intent.action == "search":
            task.pop("selected", None)
        session._task = task
        while True:
            try:
                reply = await self._request(turn)
            except ModelError:
                return await self._fallback(turn)
            turn.remaining()
            if (reply.finish_reason not in (None, "STOP") or type(reply.calls) is not tuple
                    or (reply.text is not None and type(reply.text) is not str)):
                raise _Stop("malformed_reply")
            if not reply.calls:
                try:
                    selection = Selection.model_validate_json(reply.text or "")
                except ValidationError:
                    raise _Stop("malformed_reply") from None
                if (len(set(selection.reference_ids)) != len(selection.reference_ids)
                        or (selection.intent != "select" and selection.reference_ids)):
                    raise _Stop("invalid_reference")
                return await self._finish(turn, selection)
            responses = []
            ids = set()
            for call in reply.calls:
                if isinstance(call, ModelToolCall) and call.call_id is not None:
                    if type(call.call_id) is not str or not call.call_id or call.call_id in ids:
                        raise _Stop("duplicate_call_id")
                    ids.add(call.call_id)
                response = await self._execute(turn, call)
                if isinstance(response.data, SubstitutionResult):
                    data = response.data
                    projection = await self._project(turn, response)
                    if len(reply.calls) != 1:
                        raise _Stop("unexpected_batch")
                    if call.name == "find_substitutions" and any(
                            p.outcome == "eligible" for p in data.review.plans):
                        turn.discovery = data
                        responses.append(projection)
                        continue
                    return AgentResult(
                        status="confirmation_required" if data.proposal_id else "no_match",
                        substitution=data, explanation="Experimental offline review. "
                        + ("Confirm or reject in the application." if data.proposal_id else
                           "No complete variation verified among evaluated plans."))
                if isinstance(response.data, PendingProfileUpdate):
                    return AgentResult(status="confirmation_required", pending_proposal=response.data,
                                       explanation="Review the proposed changes before confirming.",
                                       warnings=[turn.intent.warning] if turn.intent.warning else [])
                responses.append(await self._project(turn, response))
            turn.history.append(Exchange(reply, tuple(responses)))
