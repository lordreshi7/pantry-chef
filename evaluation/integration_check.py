"""Explicit read-only verification against MySQL and a disposable copy of the derived index."""

import argparse
from contextlib import nullcontext
import json
import os
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory

from app.allergens import check_constraints
from app.retrieval import retrieve
from app.schemas import PantryItem, UserProfile
from app.session import ChefSession
from app.tools import ToolDispatcher, readonly_repository
from app.vector_store import ROOT, open_index
from evaluation.agent_eval import Book, SOURCE, fixtures


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def verify(repo, index):
    rows = repo.list_stored_recipes(identity=SOURCE)
    require(len(rows) == 20, "unexpected corpus")
    original = next(r for r in rows if r.recipe.id == "R019")
    snapshot = original.model_dump()
    profile = UserProfile(pantry=[
        PantryItem(name="whole wheat bread", quantity=2, unit="slice"),
        PantryItem(name="avocado", quantity=1, unit="count"),
        PantryItem(name="salt", quantity=1, unit="tsp"),
        PantryItem(name="lime juice", quantity=1, unit="tbsp")])
    require(any(c.blocks for c in check_constraints(original, UserProfile(allergies=["wheat"]))),
            "wheat guard")
    query = "avocado toast"
    semantic = retrieve(repo, SOURCE, profile, query, mode="semantic", index=index)
    require(semantic.mode == "semantic" and not semantic.fallback and semantic.hits, "semantic fallback")
    session = ChefSession(SOURCE, profile)
    before = session.snapshot()
    #Only canonical reads and ranking use the guarded SQL session.
    def rank(*args, **kwargs):
        return retrieve(*args, **kwargs, index=index)

    tools = ToolDispatcher(session, lambda: nullcontext(repo), rank)

    def checked(name, **args):
        response = tools.dispatch(name, args)
        require(response.ok, name)
        return response.data

    page = checked("search_recipes", query=query, top_k=5)
    require(page.effective_mode == "hybrid" and not page.fallback_reason, "hybrid fallback")
    hit = next(h for h in page.candidates if h.external_id == "R019")
    args = dict(reference_id=hit.reference_id, internal_id=hit.internal_id)
    for _ in range(2):
        detail = checked("get_recipe_details", **args)
        require(detail.recipe == original.recipe and detail.reference_id == hit.reference_id,
                "canonical detail mismatch")
    #Keep experimental substitutions on a detached synthetic snapshot.
    snapshot_book = Book({r.internal_id: r for r in rows})
    tools = ToolDispatcher(session, lambda: nullcontext(snapshot_book), offline_substitutions=True)
    found = checked("find_substitutions", **args)
    require(any(p.outcome == "eligible" for p in found.review.plans), "no substitution")
    proposal = checked("validate_substitution", **args, rule_ids=["SUB006"])
    require(proposal.proposal_id and proposal.review.plans[0].decisions[0].needed == 15, "allocation")
    require(repo.get_stored_by_source(SOURCE, "R019").model_dump() == snapshot, "source drift")
    tools.confirm_variation(proposal.proposal_id, before.revision)
    require(tools.accepted_variation() and before == session.snapshot(), "session mutation")
    require(repo.get_stored_by_source(SOURCE, "R019").model_dump() == snapshot, "source change")
    return dict(recipes=len(rows), semantic=semantic.mode, ranking=page.effective_mode,
                canonical="R019", rule="SUB006", host_confirmed=True, pantry_unchanged=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--read-only", action="store_true")
    if not parser.parse_args().read_only:
        parser.error("Integration disabled without --read-only")
    require(os.getenv("HF_HUB_OFFLINE") == "1" and os.getenv("ANONYMIZED_TELEMETRY") == "False",
            "offline settings required")
    fixtures()
    source = Path(ROOT)
    require((source / "chroma.sqlite3").is_file(), "missing index")
    require(not any(p.is_symlink() or p.is_junction() for p in [source, *source.rglob("*")]),
            "unexpected linked index")
    with TemporaryDirectory(prefix="chef-check-", ignore_cleanup_errors=True) as root:
        sandbox = copytree(source, Path(root) / "index")
        index = open_index(SOURCE, path=sandbox)
        with readonly_repository() as repo:
            print(json.dumps(verify(repo, index)))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("Integration verification failed. Check offline prerequisites and source consistency.") from None
