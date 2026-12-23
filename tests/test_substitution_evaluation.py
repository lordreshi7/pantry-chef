from evaluation.substitution_eval import evaluate


def test_frozen_substitution_cases():
    result = evaluate()
    summary = result["summary"]
    assert summary["passed"] == summary["cases"] == 36
    assert summary["accurate"] == summary["calculations"] == 30
    assert summary["eligible_plans"] == 19
    assert summary["ineligible_plans"] == 16
    assert summary["unsupported_requests"] == 1
    assert summary["violations"] == summary["mutations"] == 0
    assert summary["post_review_shortfalls"] == 1
    assert summary["applicable_recipes"] == 12 and summary["cookbook_size"] == 20
    assert summary["directional_pairs"] == 6
