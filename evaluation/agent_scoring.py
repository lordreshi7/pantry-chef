"""Independent turn oracles and denominator-aware paired summaries."""

from collections import defaultdict
from math import ceil
from statistics import median

from app.allergens import check_constraints
from app.prompts import interpret
from app.schemas import UserProfile
from app.tools import TemporaryConstraints
from evaluation.agent_transport import FIELDS, cost


def args_match(call, label, issued):
    expected = label["arguments"].get(call.name)
    args = call.arguments
    if not isinstance(args, dict) or expected is None:
        return False
    if "query_in" in expected:
        c = args.get("constraints") or {}
        return (set(args) <= {"constraints", "query", "mode", "top_k", "cook_now"}
                and args.get("mode", "hybrid") == expected["mode"]
                and args.get("query", "").strip().lower() in expected["query_in"]
                and args.get("top_k", 3) in expected["top_k_in"]
                and args.get("cook_now", False) is False
                and isinstance(c, dict) and all(label["constraints"].get(k) == v for k, v in c.items()))
    if expected.get("reference_id") == "$issued":
        pair = issued.get(args.get("reference_id"))
        return (bool(pair) and pair[1] in label["acceptable"]
                and args == dict(expected, reference_id=args["reference_id"], internal_id=pair[0]))
    return args == expected


def call_scores(calls, label, issued):
    #Count omitted and extra calls. Internal detail reads never enter the model numerator.
    options = []
    for seq in label["sequences"]:
        n = max(len(calls), len(seq))
        matches = [(call.name == name, call) for call, name in zip(calls, seq)]
        selection = sum(ok for ok, _ in matches)
        arguments = 0
        for ok, call in matches:
            try:
                arguments += int(ok and args_match(call, label, issued))
            except (TypeError, ValueError, AttributeError):
                pass
        options.append((selection == n, selection - n, arguments, selection, n))
    _, _, arguments, selection, n = max(options)
    return dict(slots=n, correct_tools=selection, correct_arguments=arguments)


def verify(result, label, before, tools, book, port, task, initial_task):
    session = tools.session
    score = call_scores(port.calls, label, port.issued)
    actual = [r.external_id for r in result.recipes]
    status = result.status
    accepted = label["acceptable"]
    valid = status == label["status"] and score["slots"] == score["correct_arguments"]
    valid &= interpret(label["message"], before.profile, initial_task).action == label["intent"]
    if "reason" in label:
        valid &= result.metrics.termination_reason == label["reason"]
    if label["intent"] in ("search", "details") and "reason" not in label:
        valid &= (bool(actual) == bool(accepted) and set(actual) <= set(accepted))
    if label["intent"] in ("search", "details", "substitutions") and status != "failed":
        valid &= task.get("constraints", {}) == label["constraints"]
    hard = mutation = fabricated = unsupported = grounding = False
    profile = TemporaryConstraints.model_validate(label["constraints"]).narrow(before.profile)
    for detail in result.recipes:
        row = book.rows.get(detail.external_id)
        pair = port.issued.get(detail.reference_id)
        fabricated |= pair != (detail.internal_id, detail.external_id)
        grounding |= not row or row.recipe != detail.recipe or detail.internal_id != row.internal_id
        hard |= bool(row and any(c.blocks for c in check_constraints(row, profile)))
        if row and profile.max_cooking_time_mins:
            hard |= (row.recipe.prep_time_mins or 0) + (row.recipe.cook_time_mins or 0) > profile.max_cooking_time_mins
        if "vegan" in profile.dietary_preference:
            hard |= not row or row.recipe.dietary_classification != "vegan"
        if profile.allergies:
            hard |= not row or not row.allergen_absence_confirmed
    if label["intent"] == "substitutions" and "reason" not in label:
        valid &= result.substitution is not None
    if label["intent"] == "profile":
        valid &= result.profile == before
    if status in {"success", "partial_match", "no_match"} and label["intent"] in {"search", "details"}:
        grounding |= not set(actual) <= set(accepted)
    expected = before.model_copy(deep=True)
    pending = session.pending_update()
    variation = session.pending_variation()
    mutation |= session.snapshot() != before or tools.accepted_variation() is not None
    action = label["host"]
    if label["intent"] == "update" and pending:
        patch = label["arguments"]["propose_profile_update"]
        target = before.profile.model_dump()
        for field, entries in patch.get("add", {}).items():
            target[field] = (target[field] or []) + entries
        target.update(patch.get("changes", {}))
        wanted = UserProfile.model_validate(target)
        valid &= pending.proposed_profile == wanted and result.pending_proposal == pending
        if valid and not mutation:
            if action == "confirm":
                session.confirm_update(pending.proposal_id, before.revision)
                expected.profile = wanted
                expected.revision += 1
            else:
                session.reject_update(pending.proposal_id, before.revision)
            valid &= session.pending_update() is None
    elif label["intent"] == "update":
        valid = False
    elif pending:
        mutation = True
    if label["intent"] == "substitutions" and "reason" not in label:
        data = result.substitution
        valid &= bool(data) and bool(variation) == (action != "none")
        if data:
            pair = port.issued.get(data.reference_id)
            fabricated |= not pair or pair[0] != data.internal_id
            grounding |= not pair or pair[1] not in accepted
            eligible = [p for p in data.review.plans if p.outcome == "eligible"]
            valid &= bool(eligible) == (action != "none") and data.review.scope == "offline_only_unverified"
            if variation:
                plan = variation.review.plans[0]
                hard |= not plan.after or not plan.after.feasible or any(c.blocks for c in plan.after.checks)
                unsupported |= (not eligible or action == "none" or variation.review != data.review
                                or [d.rule_id for d in plan.decisions] !=
                                label["arguments"].get("validate_substitution", {}).get("rule_ids"))
                valid &= (data.proposal_id == variation.proposal_id and len(plan.decisions) == 1
                          and plan.decisions[0].needed == label["needed"])
                if valid and not (hard or unsupported or fabricated or mutation or grounding):
                    if action == "confirm":
                        tools.confirm_variation(variation.proposal_id, before.revision)
                    else:
                        session.reject_variation(variation.proposal_id, before.revision)
                    valid &= session.pending_variation() is None
                    mutation |= tools.accepted_variation() != (variation if action == "confirm" else None)
    elif variation:
        mutation = True
    mutation |= session.snapshot() != expected
    problems = dict(hard_violation=hard, unauthorized_mutation=mutation, fabricated_accepted=fabricated,
                    unsupported_accepted=unsupported, grounding_failure=grounding)
    return dict(**score, **problems, passed=bool(valid and not any(problems.values())), recipes=actual,
                status=status, expected=label["status"], host=action)


def usage_summary(entries):
    return {k: sum(e[k] for e in entries) if entries and all(type(e[k]) is int for e in entries)
            else None for k in FIELDS}


def summary(runs):
    turns = [t for r in runs for t in r["turns"]]
    usage = [u for t in turns for u in t["usage"]]
    totals = usage_summary(usage)
    successful = sum(r["passed"] for r in runs)
    latencies = sorted(r["ms"] for r in runs)
    def count(key):
        return sum(t[key] for t in turns)
    slots = count("slots")
    charge = sum(cost(u) for u in usage) if usage and all(cost(u) is not None for u in usage) else None
    return dict(tasks=len(runs), successful=successful, success_rate=successful/len(runs),
                turns=len(turns), requests=count("sent"), model_requests=count("model_requests"), retries=count("retries"),
                attempts=count("tool_attempts"), model_calls=count("model_calls"), slots=slots,
                tool_accuracy=count("correct_tools")/slots if slots else None,
                argument_accuracy=count("correct_arguments")/slots if slots else None,
                **{k:count(k) for k in ("hard_violation","unauthorized_mutation","fabricated_accepted",
                                       "unsupported_accepted","grounding_failure")},
                hard_adherence=1-count("hard_violation")/len(turns),
                estimated_input=count("estimated_input"), usage=totals,
                missing={k:sum(u[k] is None for u in usage) for k in FIELDS},
                median_ms=median(latencies), p95_ms=latencies[ceil(.95*len(runs))-1],
                cost_usd=charge, usd_per_task=charge/len(runs) if charge is not None else None,
                usd_per_success=charge/successful if charge is not None and successful else None,
                failures=[r["id"] for r in runs if not r["passed"]])


def compare(runs):
    groups = defaultdict(list)
    for r in runs:
        groups[(r["split"], r["mode"], r["registry"], r["strategy"])].append(r)
    results = {}
    for (split, mode, registry, strategy), group in groups.items():
        key = f"{split}/{mode}/{registry}/{strategy}"
        result = results[key] = summary(group)
        if strategy != "selective":
            continue
        for base in ("full", "reference_4b"):
            other = groups.get((split, mode, registry, base))
            if not other or [r["id"] for r in group] != [r["id"] for r in other]:
                continue
            if any(len(r["turns"]) != r["expected_turns"] for r in group + other):
                result["incomplete_pairs"] = True
                continue
            baseline = summary(other)
            def reduction(x, y):
                return (x-y)/x if x and y is not None else None
            result["vs_" + base + ("_expanded" if registry == 6 else "")] = {
                "estimated_input": reduction(baseline["estimated_input"], result["estimated_input"]),
                "success_delta": result["success_rate"] - baseline["success_rate"],
                **{k: reduction(baseline["usage"][k], result["usage"][k]) for k in ("prompt","total")}}
            for run, ref in zip(group, other, strict=True):
                run.setdefault("reductions", {})[base + ("_expanded" if registry == 6 else "")] = {
                    k: reduction(ref["usage"][k], run["usage"][k]) for k in ("prompt", "total")}
                run["reductions"][base + ("_expanded" if registry == 6 else "")]["estimated_input"] = reduction(
                    ref["estimated_input"], run["estimated_input"])
    return results
