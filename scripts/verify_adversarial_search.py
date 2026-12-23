"""Offline reproduction checks. Only validation knows the analytical oracle values."""
from decimal import Decimal

from domino.engine.semantics import CompilationError
from domino.schemas.approval import Reviews
from domino.search.domain import assignment
from domino.search.engine import replay, search
from scripts.demo_adversarial_search import search_fixture


def main():
    args = search_fixture()
    plan, anchor, spec, _ = args
    result = search(*args)
    if result != search(*args):
        raise RuntimeError("non-reproducible search")
    if not (sum(result.counts.values()) == result.evaluated <= spec.budget.evaluations
            and result.iterations <= spec.budget.iterations
            and result.iterations == result.evaluated + result.duplicates + result.infeasible):
        raise RuntimeError("ledger mismatch")
    try:
        search(plan, anchor, spec, Reviews(fixture_only=True))
    except CompilationError:
        pass
    else:
        raise RuntimeError("unapproved search accepted")
    if set(result.worst) != {r.identifier for r in plan.requirements} or not result.refined:
        raise RuntimeError("insufficient automatic discovery")
    if not result.smallest_interaction or not result.retained[0].isolated_passes:
        raise RuntimeError("no verified interaction")
    expected = {
        ("aov", "contribution_limit"): ("954.29", "954.28"),
        ("delivery_cost", "contribution_limit"): ("71.42", "71.43"),
        ("delivery_cost", "delivery_expenditure_limit"): ("71.42", "71.43"),
        ("orders", "orders_limit"): ("15000", "15001"),
    }
    observed = {(t.variable, t.requirement): (t.passing, t.failing) for t in result.transitions}
    for key, pair in expected.items():
        if observed.get(key) != tuple(map(Decimal, pair)):
            raise RuntimeError(f"unexpected transition for {key}")
    for summary in (*result.worst.values(), result.smallest, result.smallest_interaction):
        check = replay(*args, summary.point)
        match = next((w for w in check.retained if w.identifier == summary.identifier), None)
        if not match or {t.requirement.identifier: t.actual for t in match.observation.tests} != summary.actuals:
            raise RuntimeError("failed to reproduce counterexample")
    print(result.termination, result.evaluated, result.counts)
    print("Verified interactions", result.verified_interactions)
    print("Smallest observed", assignment(spec, result.smallest.point))
    for t in result.transitions:
        print(t.variable, t.requirement, "pass", t.passing, "fail", t.failing)
    print("Authorization, budget, reproducibility and boundary checks passed.")


if __name__ == "__main__":
    main()
