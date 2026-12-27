"""In-memory state owned by one application session."""

from collections.abc import Iterator
from contextlib import contextmanager
from copy import copy, deepcopy
from secrets import token_hex
from time import monotonic
from threading import RLock
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_serializer, model_validator

from app.substitutions import Review
from app.normalization import clean
from app.schemas import Equipment, PantryItem, UserProfile


class Contract(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


type Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
type Positive = Annotated[int, Field(gt=0, le=2**31 - 1)]


class StockInput(PantryItem, Contract):
    name: Name
    unit: Name | None = None
    quantity: float | None = Field(default=None, gt=0, allow_inf_nan=False)


class EquipmentInput(Equipment, Contract):
    name: Name
    size_relative: Name | None = None
    size_abs: Name | None = None
    material: Name | None = None


class ProfileAdditions(Contract):
    """Append stock lines and merge restrictions without dropping confirmed entries."""

    pantry: list[StockInput] = Field(default_factory=list, min_length=1)
    allergies: list[Name] = Field(default_factory=list, min_length=1)
    dietary_preference: list[Name] = Field(default_factory=list, min_length=1)

    @model_validator(mode="after")
    def require_entries(self) -> "ProfileAdditions":
        if not self.model_fields_set:
            raise ValueError("Empty additions")
        return self


class ProfilePatch(Contract):
    """Supplied lists replace the whole field. Use add for incremental changes."""

    allergies: list[Name] = Field(default_factory=list)
    dietary_preference: list[Name] = Field(default_factory=list)
    skill_level: Literal["beginner", "intermediate", "advanced"] | None = None
    servings: Positive | None = None
    max_cooking_time_mins: Positive | None = None
    pantry: list[StockInput] | None = None
    available_equipment: list[EquipmentInput] | None = None

    @model_validator(mode="after")
    def require_changes(self) -> "ProfilePatch":
        if not self.model_fields_set:
            raise ValueError("Empty patch")
        return self

    @model_serializer(mode="wrap")
    def supplied_only(self, handler) -> dict:
        return {k: v for k, v in handler(self).items() if k in self.model_fields_set}


def validated_profile(profile: UserProfile) -> UserProfile:
    fields = ProfilePatch.model_validate(profile.model_dump(), strict=True)
    return UserProfile.model_validate(fields.model_dump(), strict=True)


class ProfileSnapshot(Contract):
    revision: int = Field(ge=0)
    profile: UserProfile


class SessionSnapshot(ProfileSnapshot):
    """Detached agent memory. Recipe tokens are usable only within their issuing session."""

    task: dict
    pending: bool
    source_identity: str


class PendingProfileUpdate(Contract):
    proposal_id: str
    base_revision: int
    changes: ProfilePatch
    proposed_profile: UserProfile
    removed_allergies: list[str]
    removed_dietary_preferences: list[str]
    confirmation_required: Literal[True] = True


class RecipeReference(Contract):
    reference_id: str
    session_id: str
    revision: int
    source_identity: str
    internal_id: int = Field(gt=0)
    external_id: str = Field(min_length=1, max_length=255)
    effective_profile: UserProfile


class Variation(Contract):
    proposal_id: str
    reference: RecipeReference
    recipe_fingerprint: str
    catalog_version: str
    catalog_fingerprint: str
    review: Review


class SessionError(ValueError):
    """Only fixed error codes cross the application boundary."""


def _removed(before: list[str], after: list[str]) -> list[str]:
    kept = {clean(value) for value in after}
    return [value for value in before if clean(value) not in kept]


class ChefSession:
    """Serialize transitions and expose detached copies of all nested data."""

    def __init__(self, source_identity: str, profile: UserProfile | None = None) -> None:
        if not isinstance(source_identity, str) or not source_identity.strip() or len(source_identity) > 64:
            raise ValueError("Invalid source identity")
        self._source = source_identity
        self._session_id = token_hex(16)
        self._lock = RLock()
        self._profile = validated_profile(profile or UserProfile())
        self._revision = 0
        self._search_sequence = 0
        self._published_sequence = 0
        self._pending: PendingProfileUpdate | None = None
        self._references: dict[str, RecipeReference] = {}
        self._expired: set[str] = set()
        self._variation: Variation | None = None
        self._accepted: Variation | None = None
        self._variation_epoch = 0
        self._active_draft: ChefSession | None = None
        self._task: dict = {}

    @contextmanager
    def agent_turn(self) -> Iterator["ChefSession"]:
        """Give one turn a private draft. Abandoned workers can only touch that draft."""
        with self._lock:
            if self._active_draft is not None:
                raise SessionError("TURN_BUSY")
            draft = copy(self)
            draft._lock = RLock()
            draft._references = dict(self._references)
            draft._expired = set(self._expired)
            draft._variation = deepcopy(self._variation)
            draft._accepted = deepcopy(self._accepted)
            draft._task = deepcopy(self._task)
            draft._baseline = (self._revision, self._search_sequence, self._published_sequence,
                               self._pending, self._variation_epoch)
            self._active_draft = draft
        try:
            yield draft
        finally:
            with self._lock:
                self._active_draft = None

    def publish_turn(self, draft: "ChefSession", deadline: float) -> None:
        """Commit only completed tool effects. Only the host can replace a profile."""
        with self._lock:
            current = (self._revision, self._search_sequence, self._published_sequence, self._pending, self._variation_epoch)
            if (self._active_draft is not draft or draft._session_id != self._session_id
                    or draft._baseline != current or draft._revision != self._revision):
                raise SessionError("REVISION_CONFLICT")
            if monotonic() >= deadline:
                raise TimeoutError()
            self._variation = deepcopy(draft._variation)
            self._accepted = deepcopy(draft._accepted)
            self._variation_epoch = draft._variation_epoch
            self._pending = draft._pending
            self._search_sequence = draft._search_sequence
            self._published_sequence = draft._published_sequence
            self._references = dict(draft._references)
            self._expired = set(draft._expired)
            self._task = deepcopy(draft._task)

    @property
    def source_identity(self) -> str:
        return self._source

    def snapshot(self) -> ProfileSnapshot:
        with self._lock:
            return ProfileSnapshot(revision=self._revision, profile=self._profile.model_copy(deep=True))

    def context_snapshot(self) -> SessionSnapshot:
        """Copy confirmed state and omit stale, foreign or superseded selections."""
        with self._lock:
            task = deepcopy(self._task)
            task.pop("presented", None)
            selection = task.get("selected")
            if selection:
                try:
                    self.resolve_reference(selection["reference_id"], selection["internal_id"])
                except (SessionError, KeyError, TypeError):
                    task.pop("selected", None)
            return SessionSnapshot(
                revision=self._revision, profile=validated_profile(self._profile),
                source_identity=self._source, pending=self._pending is not None, task=task,
            )

    def pending_update(self) -> PendingProfileUpdate | None:
        """Return a detached proposal for the application's confirmation screen."""
        with self._lock:
            return self._pending.model_copy(deep=True) if self._pending else None

    def propose_additions(self, add: ProfileAdditions) -> PendingProfileUpdate:
        """Expand additions under the same lock as proposal creation."""
        with self._lock:
            values = add.model_dump(exclude_unset=True)
            current = self._profile.model_dump()
            for field, entries in values.items():
                combined = list(current[field] or [])
                if field == "pantry":
                    combined.extend(entries)
                else:
                    seen = {clean(item) for item in combined}
                    for item in entries:
                        if clean(item) not in seen:
                            combined.append(item)
                            seen.add(clean(item))
                values[field] = combined
            return self.propose_update(ProfilePatch.model_validate(values, strict=True))

    def propose_update(self, changes: ProfilePatch) -> PendingProfileUpdate:
        with self._lock:
            patch = ProfilePatch.model_validate(changes.model_dump(), strict=True)
            merged = self._profile.model_dump() | patch.model_dump()
            candidate = validated_profile(UserProfile.model_validate(merged, strict=True))
            if candidate == self._profile:
                raise SessionError("INVALID_PROFILE_UPDATE")
            proposal = PendingProfileUpdate(
                proposal_id=token_hex(16), base_revision=self._revision, changes=patch,
                proposed_profile=candidate,
                removed_allergies=_removed(self._profile.allergies, candidate.allergies),
                removed_dietary_preferences=_removed(
                    self._profile.dietary_preference, candidate.dietary_preference
                ),
            )
            self._pending = proposal
            return proposal.model_copy(deep=True)

    def _checked(self, proposal_id: str, expected_revision: int) -> PendingProfileUpdate:
        if not self._pending or self._pending.proposal_id != proposal_id:
            raise SessionError("STALE_PROPOSAL")
        if (type(expected_revision) is not int or expected_revision != self._revision
                or self._pending.base_revision != self._revision):
            raise SessionError("REVISION_CONFLICT")
        return self._pending

    def confirm_update(self, proposal_id: str, expected_revision: int) -> ProfileSnapshot:
        with self._lock:
            proposal = self._checked(proposal_id, expected_revision)
            self._profile = validated_profile(proposal.proposed_profile)
            self._revision += 1
            for key in ("ingredients", "absent", "unverified_groups", "only_listed", "focus"):
                self._task.pop(key, None)
            self._pending = None
            self._expire()
            return self.snapshot()

    def reject_update(self, proposal_id: str, expected_revision: int) -> None:
        with self._lock:
            self._checked(proposal_id, expected_revision)
            self._pending = None

    def _expire(self) -> None:
        self._variation = self._accepted = None
        self._variation_epoch += 1
        self._expired = set(self._references)
        self._references.clear()

    def pending_variation(self) -> Variation | None:
        with self._lock:
            return deepcopy(self._variation)

    def _offer(self, proposal: Variation) -> None:
        with self._lock:
            ref = proposal.reference
            if self.resolve_reference(ref.reference_id, ref.internal_id) != ref or self._pending or self._variation:
                raise SessionError("REVISION_CONFLICT")
            self._variation = deepcopy(proposal)
            self._variation_epoch += 1

    def _resolve_variation(self, key: str, revision: int, verified: Variation | None) -> None:
        with self._lock:
            pending = self._variation
            if not pending or pending.proposal_id != key or revision != self._revision:
                raise SessionError("STALE_PROPOSAL")
            if verified is not None:
                ref = pending.reference
                if (self._pending or verified != pending or
                        self.resolve_reference(ref.reference_id, ref.internal_id) != ref):
                    raise SessionError("REVISION_CONFLICT")
                self._accepted = deepcopy(pending)
            self._variation = None
            self._variation_epoch += 1

    def reject_variation(self, proposal_id: str, expected_revision: int) -> None:
        self._resolve_variation(proposal_id, expected_revision, None)

    def search_snapshot(self) -> ProfileSnapshot:
        """Add task-only names without quantities to a detached search profile."""
        from app.normalization import canonical_name
        with self._lock:
            snapshot = self.snapshot()
            if self._task.get("ingredients") or self._task.get("absent"):
                listed = set(self._task.get("ingredients", []))
                stock = [i for i in snapshot.profile.pantry or []
                         if canonical_name(i.name) not in self._task.get("absent", [])
                         and (not self._task.get("only_listed") or canonical_name(i.name) in listed)]
                known = {canonical_name(item.name) for item in stock}
                for name in self._task.get("ingredients", []):
                    key = canonical_name(name)
                    if key not in known:
                        stock.append(StockInput(name=name))
                        known.add(key)
                snapshot.profile.pantry = stock
            return snapshot

    def _begin_search(self) -> tuple[int, ProfileSnapshot]:
        """Order searches at snapshot time without locking during retrieval."""
        with self._lock:
            self._search_sequence += 1
            return self._search_sequence, self.search_snapshot()

    def _publish(self, sequence: int, revision: int, profile: UserProfile,
                 identities: dict[str, tuple[int, str]]) -> None:
        """Install a validated search page only if its profile is still current."""
        with self._lock:
            if revision != self._revision:
                raise SessionError("REVISION_CONFLICT")
            if sequence <= self._published_sequence:
                raise SessionError("SEARCH_SUPERSEDED")
            refs = {
                key: RecipeReference(
                    reference_id=key, session_id=self._session_id, revision=revision,
                    source_identity=self._source, internal_id=internal, external_id=external,
                    effective_profile=validated_profile(profile),
                ) for key, (internal, external) in identities.items()
            }
            self._expire()
            self._references = refs
            self._published_sequence = sequence

    def resolve_reference(self, reference_id: str, internal_id: int) -> RecipeReference:
        with self._lock:
            if reference_id in self._expired:
                raise SessionError("STALE_REFERENCE")
            ref = self._references.get(reference_id)
            if (not ref or type(internal_id) is not int or ref.internal_id != internal_id
                    or ref.session_id != self._session_id or ref.source_identity != self._source
                    or ref.revision != self._revision):
                raise SessionError("INVALID_REFERENCE")
            return ref.model_copy(deep=True)
