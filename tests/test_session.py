import pytest
from pydantic import ValidationError

from app.schemas import UserProfile
from app.session import ChefSession, ProfilePatch, SessionError


def test_isolation_and_explicit_changes():
    original = UserProfile(allergies=["milk"], dietary_preference=["vegan"])
    first, second = ChefSession("book", original), ChefSession("book", original)
    original.allergies.clear()
    first.snapshot().profile.allergies.clear()
    patch = ProfilePatch(available_equipment=[], servings=2)
    proposal = first.propose_update(patch)
    assert proposal.model_dump()["changes"] == {"available_equipment": [], "servings": 2}
    proposal.proposed_profile.allergies.clear()
    patch.servings = 7
    assert first.snapshot() == second.snapshot()
    result = first.confirm_update(proposal.proposal_id, 0)
    assert result.revision == 1 and result.profile.servings == 2
    assert result.profile.available_equipment == []
    assert second.snapshot().profile.available_equipment is None
    assert result.profile.allergies == ["milk"]
    assert result.profile.dietary_preference == ["vegan"]
    result.profile.allergies.clear()
    clear = first.propose_update(ProfilePatch(allergies=[], available_equipment=None))
    assert clear.removed_allergies == ["milk"]
    assert first.snapshot().profile.allergies == ["milk"]
    assert first.confirm_update(clear.proposal_id, 1).profile.available_equipment is None


def test_stale_replay_and_rejection():
    session = ChefSession("a")
    before = session.snapshot()
    first = session.propose_update(ProfilePatch(servings=1))
    second = session.propose_update(ProfilePatch(servings=2))
    with pytest.raises(SessionError, match="STALE_PROPOSAL"):
        session.confirm_update(first.proposal_id, 0)
    with pytest.raises(SessionError, match="REVISION_CONFLICT"):
        session.confirm_update(second.proposal_id, 1)
    session.reject_update(second.proposal_id, 0)
    with pytest.raises(SessionError):
        session.confirm_update(second.proposal_id, 0)
    assert session.snapshot() == before
    third = session.propose_update(ProfilePatch(servings=3))
    session.confirm_update(third.proposal_id, 0)
    with pytest.raises(SessionError):
        session.confirm_update(third.proposal_id, 0)
    assert session.snapshot().revision == 1


def test_invalid_changes_preserve_pending_and_profile():
    session = ChefSession("a")
    pending = session.propose_update(ProfilePatch(servings=2))
    invalid = ProfilePatch(servings=3, allergies=["egg"])
    invalid.servings = 0
    with pytest.raises(ValidationError):
        session.propose_update(invalid)
    with pytest.raises(SessionError):
        session.propose_update(ProfilePatch(allergies=[]))
    assert session.snapshot().profile == UserProfile()
    assert session.confirm_update(pending.proposal_id, 0).profile.servings == 2


def test_reference_lifetime():
    session = ChefSession("a")
    sequence, _ = session._begin_search()
    session._publish(sequence, 0, UserProfile(), {"ref": (1, "R001")})
    session.resolve_reference("ref", 1).effective_profile.allergies.append("milk")
    assert session.resolve_reference("ref", 1).effective_profile.allergies == []
    pending = session.propose_update(ProfilePatch(servings=2))
    session.resolve_reference("ref", 1)
    session.confirm_update(pending.proposal_id, 0)
    with pytest.raises(SessionError, match="STALE_REFERENCE"):
        session.resolve_reference("ref", 1)
    with pytest.raises(SessionError, match="REVISION_CONFLICT"):
        session._publish(sequence, 0, UserProfile(), {})
