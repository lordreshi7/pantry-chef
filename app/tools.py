"""Strict, application-owned entry points for deterministic cooking tools."""

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from math import isclose, isfinite
from secrets import token_hex
from typing import Annotated, Literal

from pydantic import Field, ValidationError, model_validator
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.allergens import ConstraintResult, check_constraints
from app.import_database import import_sessions
from app.matching import IngredientMatch, RecipeMatch, match_ingredients, recommend
from app.normalization import aggregate_pantry, clean
from app.recipe_repository import RecipeRepository
from app.retrieval import Hit, HybridWeights, Results, retrieve
from app.schemas import Recipe, StoredRecipe, UserProfile
from app.session import (
    ChefSession, Contract, EquipmentInput, Name, PendingProfileUpdate, Positive,
    ProfileAdditions, ProfilePatch, ProfileSnapshot, SessionError, validated_profile,
)


type RepositoryFactory = Callable[[], AbstractContextManager[RecipeRepository]]
type RetrievalService = Callable[..., Results]
type ErrorCode = Literal[
    "UNKNOWN_TOOL", "INVALID_ARGUMENTS", "INVALID_PROFILE_UPDATE", "CONSTRAINT_WEAKENING",
    "SEARCH_SUPERSEDED", "INVALID_REFERENCE", "STALE_REFERENCE", "STALE_PROPOSAL", "REVISION_CONFLICT",
    "RECIPE_UNAVAILABLE", "RECIPE_INELIGIBLE", "REPOSITORY_UNAVAILABLE",
    "RETRIEVAL_UNAVAILABLE", "INVALID_TOOL_OUTPUT", "INTERNAL_ERROR",
]


@contextmanager
def readonly_repository() -> Iterator[RecipeRepository]:
    """Open a fresh guarded MySQL snapshot and close without committing."""
    with import_sessions("pantry_chef")() as db:
        db.execute(text("START TRANSACTION READ ONLY"))
        yield RecipeRepository(db)


class GetProfileArgs(Contract):
    pass


class ProposeProfileUpdateArgs(Contract):
    """Send only new entries in add. Use changes for explicit replacements or clears.

    Omit unchanged keys. Null resets nullable fields and [] explicitly empties a list.
    The pending proposal always shows the complete resulting values for changed fields.
    """

    changes: ProfilePatch | None = None
    add: ProfileAdditions | None = None

    @model_validator(mode="after")
    def one_operation(self) -> "ProposeProfileUpdateArgs":
        if len(self.model_fields_set) != 1 or (self.add is None and self.changes is None):
            raise ValueError("Supply exactly one of add or changes")
        return self


type RetrievalMode = Literal["structured", "semantic", "hybrid"]
type Score = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class TemporaryConstraints(Contract):
    allergies: list[Name] = Field(default_factory=list)
    dietary_preference: list[Name] = Field(default_factory=list)
    max_cooking_time_mins: Positive | None = None
    available_equipment: list[EquipmentInput] | None = None

    @model_validator(mode="after")
    def reject_null_fields(self) -> "TemporaryConstraints":
        if any(value is None for value in self.model_dump(exclude_unset=True).values()):
            raise ValueError("Omit unused constraints")
        return self

    def narrow(self, profile: UserProfile) -> UserProfile:
        result = profile.model_copy(deep=True)
        result.allergies.extend(self.allergies)
        result.dietary_preference.extend(self.dietary_preference)
        if self.max_cooking_time_mins is not None:
            if profile.max_cooking_time_mins and self.max_cooking_time_mins > profile.max_cooking_time_mins:
                raise SessionError("CONSTRAINT_WEAKENING")
            result.max_cooking_time_mins = self.max_cooking_time_mins
        if self.available_equipment is not None:
            requested = {clean(e.name) for e in self.available_equipment}
            if profile.available_equipment is not None:
                if not requested <= {clean(e.name) for e in profile.available_equipment}:
                    raise SessionError("CONSTRAINT_WEAKENING")
            result.available_equipment = list(self.available_equipment)
        return validated_profile(result)


class SearchRecipesArgs(Contract):
    query: str = Field(default="", max_length=2000)
    mode: RetrievalMode = "hybrid"
    cook_now: bool = False
    top_k: int = Field(default=3, ge=1, le=5)
    constraints: TemporaryConstraints | None = None


class QuantityEvidence(Contract):
    name: str
    required: float | None
    available: float | None
    shortfall: float | None
    unit: str | None
    explanation: str


class MatchEvidence(Contract):
    reference_id: str
    internal_id: int = Field(gt=0)
    external_id: str = Field(min_length=1, max_length=255)
    source_identity: str
    fully_feasible: bool
    missing: list[QuantityEvidence]
    insufficient: list[QuantityEvidence]
    unknown: list[QuantityEvidence]
    constraints: list[ConstraintResult]


class GetRecipeDetailsArgs(Contract):
    reference_id: str = Field(pattern="^[a-f0-9]{32}$")
    internal_id: int = Field(gt=0, le=2**63 - 1)


class IngredientRequirement(QuantityEvidence):
    status: Literal["available", "insufficient", "missing", "unknown"]


class RecipeDetailsResult(MatchEvidence):
    """Keep original lines separate from grouped requirements at the requested yield."""

    requested_servings: Positive | None
    requirements: list[IngredientRequirement]
    revision: int
    recipe: Recipe


class ScoreComponents(Contract):
    ingredient_availability: Score
    quantity_coverage: Score
    feasibility: Score
    semantic: Score | None
    hybrid: Score | None


class RecipeSummary(MatchEvidence):
    name: str
    scores: ScoreComponents


class SearchRecipesResult(Contract):
    revision: int
    requested_mode: RetrievalMode
    effective_mode: RetrievalMode
    fallback_reason: Literal["empty_query", "semantic_unavailable"] | None
    outcome: Literal["candidates", "empty_source", "empty_pantry", "no_overlap",
                     "hard_exclusions", "no_eligible_results"]
    explanation: str
    candidates: list[RecipeSummary] = Field(max_length=5)


def _evidence(match: RecipeMatch, source: str, key: str) -> MatchEvidence:
    def gaps(lines: list[IngredientMatch]) -> list[QuantityEvidence]:
        return [QuantityEvidence.model_validate(
            line.model_dump(include=set(QuantityEvidence.model_fields))
        ) for line in lines]

    return MatchEvidence(
        reference_id=key, internal_id=match.internal_id, external_id=match.stored.recipe.id,
        source_identity=source, fully_feasible=match.fully_feasible, constraints=match.constraints,
        missing=gaps(match.missing), insufficient=gaps(match.insufficient), unknown=gaps(match.unknown),
    )


def _empty(rows: list[StoredRecipe], profile: UserProfile) -> tuple[str, str]:
    if not rows:
        return "empty_source", "No records in this source."
    if not profile.pantry:
        return "empty_pantry", "Add pantry ingredients to search."
    pantry = aggregate_pantry(profile.pantry)
    overlapping = [row for row in rows if any(
        line.pantry for line in match_ingredients(row, pantry, profile.servings)
    )]
    if not overlapping:
        return "no_overlap", "No required ingredient overlaps the pantry."
    if all(any(c.blocks for c in check_constraints(row, profile)) for row in overlapping):
        return "hard_exclusions", "Restrictions excluded every recipe with pantry overlap."
    return "no_eligible_results", "No eligible results returned."


@contextmanager
def _read(factory: RepositoryFactory) -> Iterator[RecipeRepository]:
    try:
        with factory() as repo:
            yield repo
    except (SessionError, ValidationError):
        raise
    except Exception:
        raise SessionError("REPOSITORY_UNAVAILABLE") from None


class ToolError(Contract):
    code: ErrorCode
    message: str
    retryable: bool


class ToolFailure(Contract):
    ok: Literal[False] = False
    error: ToolError


class ToolSuccess(Contract):
    ok: Literal[True] = True
    data: ProfileSnapshot | PendingProfileUpdate | SearchRecipesResult | RecipeDetailsResult


type ToolResponse = ToolSuccess | ToolFailure


def _failure(code: ErrorCode) -> ToolFailure:
    return ToolFailure(error=ToolError(
        code=code, message=code.replace("_", " ").capitalize() + ".",
        retryable=code in {"REPOSITORY_UNAVAILABLE", "RETRIEVAL_UNAVAILABLE", "REVISION_CONFLICT"},
    ))


class ToolDispatcher:
    """Dispatch exact names only. Confirmation belongs to the host application."""

    def __init__(self, session: ChefSession, repository_factory: RepositoryFactory = readonly_repository,
                 retrieval_service: RetrievalService = retrieve) -> None:
        self._session = session
        self._repository = repository_factory
        self._retrieve = retrieval_service
        self._registry = {
            "get_recipe_details": (GetRecipeDetailsArgs, self._details),
            "search_recipes": (SearchRecipesArgs, self._search),
            "get_profile": (GetProfileArgs, self._profile),
            "propose_profile_update": (ProposeProfileUpdateArgs, self._propose),
        }

    @property
    def session(self) -> ChefSession:
        return self._session

    def for_session(self, session: ChefSession) -> "ToolDispatcher":
        return ToolDispatcher(session, self._repository, self._retrieve)

    def dispatch(self, tool_name: str, arguments: dict[str, object]) -> ToolResponse:
        if type(tool_name) is not str or tool_name not in self._registry:
            return _failure("UNKNOWN_TOOL")
        schema, handler = self._registry[tool_name]
        if type(arguments) is not dict:
            return _failure("INVALID_ARGUMENTS")
        try:
            args = schema.model_validate(arguments, strict=True)
        except (ValidationError, OverflowError):
            return _failure("INVALID_ARGUMENTS")
        try:
            return ToolSuccess(data=handler(args))
        except SessionError as exc:
            try:
                return _failure(str(exc))
            except ValidationError:
                return _failure("INTERNAL_ERROR")
        except ValidationError:
            return _failure("INVALID_TOOL_OUTPUT")
        except Exception:
            return _failure("INTERNAL_ERROR")

    def _profile(self, args: GetProfileArgs) -> ProfileSnapshot:
        return self._session.snapshot()

    def _propose(self, args: ProposeProfileUpdateArgs) -> PendingProfileUpdate:
        if args.add is not None:
            return self._session.propose_additions(args.add)
        return self._session.propose_update(args.changes)

    def _search(self, args: SearchRecipesArgs) -> SearchRecipesResult:
        sequence, snapshot = self._session._begin_search()
        profile = args.constraints.narrow(snapshot.profile) if args.constraints else snapshot.profile
        source = self._session.source_identity
        with _read(self._repository) as repo:
            try:
                result = self._retrieve(
                    repo, source, profile.model_copy(deep=True), args.query,
                    mode=args.mode, k=args.top_k, cook_now=args.cook_now,
                )
            except SQLAlchemyError:
                raise SessionError("REPOSITORY_UNAVAILABLE") from None
            except Exception:
                raise SessionError("RETRIEVAL_UNAVAILABLE") from None
            #Verify the returned IDs and eligibility against the same SQL snapshot.
            rows = repo.list_stored_recipes(identity=source)
        if not isinstance(result, Results) or not isinstance(result.hits, list):
            raise SessionError("INVALID_TOOL_OUTPUT")
        fallback = None
        if result.fallback is not None:
            if not isinstance(result.fallback, str) or args.mode == "structured":
                raise SessionError("INVALID_TOOL_OUTPUT")
            fallback = "empty_query" if not args.query.strip() else "semantic_unavailable"
        expected = "structured" if fallback else args.mode
        if result.mode != expected or len(result.hits) > args.top_k:
            raise SessionError("INVALID_TOOL_OUTPUT")
        eligible = {m.internal_id: m for m in recommend(rows, profile)}
        candidates = []
        for hit in result.hits:
            if not isinstance(hit, Hit) or not isinstance(hit.match, RecipeMatch):
                raise SessionError("INVALID_TOOL_OUTPUT")
            match = eligible.pop(hit.match.internal_id, None)
            if (not match or match.stored != hit.match.stored
                    or (result.mode == "structured") != (hit.semantic is None)
                    or (hit.semantic is None) != (hit.hybrid is None)):
                raise SessionError("INVALID_TOOL_OUTPUT")
            evidence = _evidence(match, source, token_hex(16))
            scores = ScoreComponents(
                ingredient_availability=match.ingredient_availability,
                quantity_coverage=match.quantity_coverage, feasibility=match.feasibility,
                semantic=hit.semantic, hybrid=hit.hybrid,
            )
            if scores.semantic is not None:
                weights = HybridWeights()
                combined = weights.feasibility * match.feasibility + weights.semantic * scores.semantic
                if not isclose(scores.hybrid, combined, abs_tol=1e-12):
                    raise SessionError("INVALID_TOOL_OUTPUT")
            candidates.append(RecipeSummary(
                **evidence.model_dump(), name=match.stored.recipe.name, scores=scores,
            ))
        if candidates:
            outcome, message = "candidates", "Ranked candidates may not match the request."
        else:
            outcome, message = _empty(rows, profile)
        page = SearchRecipesResult(
            revision=snapshot.revision, requested_mode=args.mode, effective_mode=result.mode,
            fallback_reason=fallback, outcome=outcome, explanation=message, candidates=candidates,
        )
        self._session._publish(sequence, snapshot.revision, profile, {
            c.reference_id: (c.internal_id, c.external_id) for c in candidates
        })
        return page

    def _details(self, args: GetRecipeDetailsArgs) -> RecipeDetailsResult:
        ref = self._session.resolve_reference(args.reference_id, args.internal_id)
        with _read(self._repository) as repo:
            row = repo.get_stored_by_source(ref.source_identity, ref.external_id)
        if row is None:
            raise SessionError("RECIPE_UNAVAILABLE")
        if not isinstance(row, StoredRecipe):
            raise SessionError("INVALID_TOOL_OUTPUT")
        current = StoredRecipe.model_validate(row.model_dump(), strict=True)
        if any(i.quantity is not None and not isfinite(i.quantity) for i in current.recipe.ingredients):
            raise SessionError("INVALID_TOOL_OUTPUT")
        if current.internal_id != ref.internal_id or current.recipe.id != ref.external_id:
            raise SessionError("INVALID_REFERENCE")
        #The revision binds the confirmed profile and the search's narrower constraints.
        matches = recommend([current], ref.effective_profile)
        if not matches:
            raise SessionError("RECIPE_INELIGIBLE")
        evidence = _evidence(matches[0], ref.source_identity, ref.reference_id)
        details = RecipeDetailsResult(
            **evidence.model_dump(), revision=ref.revision, recipe=current.recipe,
            requested_servings=ref.effective_profile.servings,
            requirements=[IngredientRequirement.model_validate(
                line.model_dump(include=set(IngredientRequirement.model_fields))
            ) for line in matches[0].ingredients],
        )
        #Reject a concurrent profile change or a replacement search during the read.
        self._session.resolve_reference(ref.reference_id, ref.internal_id)
        return details
