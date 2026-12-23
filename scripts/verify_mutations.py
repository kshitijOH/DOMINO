"""Cross-check the entire stress ledger against the original full-subsidy model."""
from decimal import Decimal

from domino.engine.semantics import CompilationError
from domino.mutation.engine import experiment
from domino.mutation.results import row
from domino.search.engine import sample
from scripts.demo_adversarial_search import search_fixture
from scripts.demo_mutations import mutation_fixture


def verify():
    args = mutation_fixture()
    plan, anchor, config, reviews = args
    before = plan.model_dump_json()
    prior, ledger = sample(*search_fixture())
    result, search = experiment(*args)
    assert (result, search) == experiment(*args)
    original = {o.point: row(o.tests) for o in ledger}
    assert original == {e.ticks: e.original for e in result.environments}
    assert prior.counts == search.counts == result.original.counts
    assert result.consumed == len(original) * (len(result.evaluated)+1) <= config.evaluations
    assert len(result.evaluated) > 1 and any(a.repaired for a in result.evaluated)
    for alt in result.evaluated:
        fraction = alt.mutation.changes["subsidy_fraction"][1]
        for env, actual in zip(result.environments, alt.rows, strict=True):
            inputs = env.inputs
            carrier = inputs["orders"] * inputs["delivery_cost"]
            expense = carrier * fraction
            contribution = inputs["orders"] * inputs["aov"] * inputs["margin"] - expense
            assert actual.tests["orders_limit"] == env.original.tests["orders_limit"]
            assert env.original.tests["delivery_expenditure_limit"].actual == carrier
            assert actual.tests["delivery_expenditure_limit"].actual == expense.quantize(Decimal(".01"))
            assert actual.tests["contribution_limit"].actual == contribution.quantize(Decimal(".01"))
        assert not alt.broken
    assert plan.model_dump_json() == before
    reviews.decide(config, "rejected")
    try:
        experiment(plan, anchor, config, reviews)
    except CompilationError:
        pass
    else:
        raise AssertionError("rejected authorization accepted")
    return result


if __name__ == "__main__":
    report = verify()
    print("Paired inputs, reproduction, arithmetic, capacity, budget and authorization passed")
    print(report.original.counts, report.consumed, report.termination)
    for alt in report.evaluated:
        print(alt.mutation.changes, len(alt.repaired), len(alt.remaining), len(alt.broken))
