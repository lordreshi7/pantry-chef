"""Frozen offline 4D evaluation over the synthetic PDF. No repository or model access."""

import json
from collections import Counter
from hashlib import sha256
from math import ceil
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from app.normalization import normalize_unit
from app.pdf_parser import extract_pdf_text
from app.schemas import Equipment, Ingredient, PantryItem, Recipe, Source, Step, StoredRecipe, UserProfile
from app.substitutions import offline_catalog, review


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).with_name("substitution_cases.json")
DIGEST = "c9e5a1f03d0b8ce279c9fda400282ff40dfa3773139c2b16644393c845ca437e"


def _ingredient(text: str) -> Ingredient:
    #Only the fixed synthetic cookbook format. Do not infer weight from item sizes.
    optional = text.endswith(" [optional]")
    name, _, prep = text.removesuffix(" [optional]").partition(", ")
    amount, first, rest = name.split(" ", 2)
    size = first if first in {"small", "medium", "large"} else None
    unit = normalize_unit(first)
    return Ingredient(name=rest if size or unit else first + " " + rest,
                      quantity=float(amount), unit=unit or "count", optional=optional,
                      preparation=prep or None, size=size)


def cookbook() -> dict[int, StoredRecipe]:
    rows = {}
    for page in extract_pdf_text(ROOT / "data/cookbooks/Sample Cookbook.pdf"):
        number = page["page_number"]
        header, body = page["text"].split("\nEquipment\n")
        tools, body = body.split("\nIngredients\n")
        ingredients, instructions = body.split("\nInstructions\n")
        lines = header.splitlines()
        allergens = lines[10].split(": ")[1]
        recipe = Recipe(
            id=lines[2].split()[-1], name=lines[3], cuisine=lines[4].split(": ")[1],
            dietary_classification=lines[5].split(": ")[1].lower(), servings=int(lines[6].split()[-1]),
            prep_time_mins=int(lines[7].split()[-2]), cook_time_mins=int(lines[8].split()[-2]),
            difficulty=lines[9].split()[-1].lower(),
            allergens=[] if allergens == "None" else allergens.split(", "),
            equipment=[Equipment(name=t.split(",")[0]) for t in tools.splitlines()],
            ingredients=[_ingredient(i) for i in ingredients.splitlines()],
            steps=[Step(step_number=i, instruction=s.split(". ", 1)[1])
                   for i, s in enumerate(instructions.splitlines(), 1)],
            source=Source(source_type="pdf", source_name="Sample Cookbook", page_number=[number]))
        rows[number] = StoredRecipe(internal_id=number, recipe=recipe, allergen_absence_confirmed=False)
    return rows


def _profile(row: StoredRecipe, case: dict) -> UserProfile:
    factor = case.get("servings", row.recipe.servings) / row.recipe.servings
    pantry = [PantryItem(name=i.name, quantity=i.quantity * factor, unit=i.unit)
              for i in row.recipe.ingredients if not i.optional and i.name not in case["remove"]]
    pantry.extend(PantryItem(name=n, quantity=q, unit=u) for n, q, u in case["stock"])
    return UserProfile(pantry=pantry, servings=case.get("servings"), **case.get("profile", {}))


def evaluate() -> dict:
    raw = FIXTURE.read_text(encoding="utf8")
    if sha256(raw.encode()).hexdigest() != DIGEST:
        raise ValueError("Frozen expected outcomes changed")
    rows, catalog = cookbook(), offline_catalog()
    results, elapsed = [], []
    for case in json.loads(raw):
        item = rows[case["recipe"]]
        profile = _profile(item, case)
        original = item.model_dump(), profile.model_dump()
        start = perf_counter_ns()
        found = review(item, profile, catalog, tuple(case["rule_ids"]) or None)
        elapsed.append((perf_counter_ns() - start) / 1e6)
        plan = found.plans[0] if found.plans else None
        outcome = plan.outcome if plan else found.outcome
        decisions = plan.decisions if plan else ()
        after = plan.after if plan else None
        amounts = [d.needed for d in decisions]
        expected = case["expected_needed"]
        violations = outcome == "eligible" and (not after or not after.feasible or
                     any(c.blocks for c in (*found.before.checks, *after.checks)))
        mutation = original != (item.model_dump(), profile.model_dump())
        passed = (
            not violations and not mutation and not found.before.feasible
            and outcome == case["expected"]
            and (expected is None or amounts == expected)
            and ("reason" not in case or any(d.reason == case["reason"] for d in decisions))
            and ("check" not in case or bool(after and any(
                c.name == case["check"] and c.status == case["status"] for c in after.checks)))
            and (not after or [g.name for g in after.remaining] == case.get("remaining", []))
            and (not after or after.feasible == (case["expected"] == "eligible")))
        results.append(dict(id=case["case_id"], passed=passed, expected=case["expected"],
                            outcome=outcome, needed=amounts, expected_needed=expected,
                            violation=violations, mutation=mutation, latency_ms=elapsed[-1],
                            review=found.model_dump(mode="json")))
    calculated = [r for r in results if r["expected_needed"] is not None]
    counts = Counter(r["outcome"] for r in results)
    summary = dict(
        passed=sum(r["passed"] for r in results), cases=len(results),
        eligible_plans=counts["eligible"],
        ineligible_plans=sum(counts.values()) - counts["eligible"] - counts["unsupported"],
        unsupported_requests=counts["unsupported"],
        successful_case_fraction=counts["eligible"] / len(results),
        applicable_recipes=len({r.recipe_id for r in catalog.rules}), cookbook_size=len(rows),
        directional_pairs=len({(r.original, r.substitute) for r in catalog.rules}),
        outcomes=dict(counts), calculations=len(calculated),
        accurate=sum(r["needed"] == r["expected_needed"] for r in calculated),
        feasible_before=sum(r["review"]["before"]["feasible"] for r in results),
        feasible_after=sum(bool(p["after"] and p["after"]["feasible"])
                           for r in results for p in r["review"]["plans"]),
        post_review_shortfalls=sum(len(p["after"]["remaining"])
                                   for r in results for p in r["review"]["plans"] if p["after"]),
        violations=sum(r["violation"] for r in results), mutations=sum(r["mutation"] for r in results),
        median_ms=median(elapsed), p95_ms=sorted(elapsed)[ceil(.95 * len(elapsed)) - 1])
    return dict(scope="Offline synthetic cookbook only", fixture_sha256=DIGEST,
                catalog_version=catalog.version, summary=summary, cases=results)


if __name__ == "__main__":
    report = evaluate()
    print(json.dumps(report, indent=2))
    if report["summary"]["passed"] != report["summary"]["cases"]:
        raise SystemExit(1)
