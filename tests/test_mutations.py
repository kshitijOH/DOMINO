from decimal import Decimal

import pytest
from pydantic import ValidationError

from domino.engine.semantics import CompilationError
from domino.mutation.engine import experiment
from domino.mutation.results import rankings
from domino.schemas.approval import Reviews
from domino.schemas.discovery import DiscoveryInput, Fact
from domino.schemas.execution import ModelSpec, NumericalScenario, Plan, Requirement
from domino.schemas.model import Binary, MathematicalModel, Reference
from domino.schemas.mutation import Control, MutationSpec
from domino.schemas.search import Axis, Budget, Feasibility, SearchSpec
from domino.search.engine import NO_FAILURE
from scripts.demo_mutations import mutation_fixture
from scripts.verify_mutations import verify


@pytest.fixture(scope="module")
def report():
    return verify()


def test_fair_comparison(report):
    assert report.original.counts["FAIL"] == 271
    assert len(report.environments) == 384
    assert len(report.evaluated) == 6
    assert report.termination == "candidate_budget"
    assert set(report.ranked) == set(report.nondominated)
    assert any(a.mutation.rationale == "local refinement" for a in report.evaluated)
    for a in report.evaluated:
        assert len(a.repaired) + len(a.remaining) == 271
        assert a.mutation.counterexamples and a.mutation.evidence == "hypothetical_fixture"
        assert all(report.environments[i].counterexample for i in a.repaired)
        assert a.margin_changes["orders_limit"] == 0
        assert a.cost is None


@pytest.mark.parametrize("mode", ["failures", "repairs", "regressions", "change", "pareto", "margin", "cost"])
def test_ranking(report, mode):
    cfg = report.config.model_copy(update=dict(ranking=mode, requirement="contribution_limit"))
    first = rankings(cfg, report.evaluated)
    second = rankings(cfg, reversed(report.evaluated))
    assert first["ranked"] == second["ranked"]
    if mode == "cost":
        assert not first["ranked"] and len(first["insufficient"]) == 6
    if mode in ("failures", "repairs", "margin"):
        assert first["ranked"][0] == report.ranked[0]


@pytest.mark.parametrize("variable", ["orders", "margin", "aov", "delivery_cost", "contribution",
                                      "orders_limit", "demand", "current_orders"])
def test_environment_and_facts_cannot_be_controls(variable):
    axis = mutation_fixture()[2].controls[0]
    with pytest.raises(ValidationError):
        Control.model_validate(dict(axis.model_dump(), variable=variable))


@pytest.mark.parametrize("change", [dict(lower=1.1), dict(step=.03), dict(step=0),
                                    dict(unit="INR"), dict(policies={"a": 2}),
                                    dict(policies={"a": 10, "b": 11}), dict(approved=True)])
def test_invalid_domain(change):
    axis = mutation_fixture()[2].controls[0]
    with pytest.raises(ValidationError):
        Control.model_validate(axis.model_dump() | change)


@pytest.mark.parametrize("change", [dict(candidates=33), dict(evaluations=383),
                                    dict(ranking="margin"), dict(approved=True),
                                    dict(version="other"), dict(evidence="hypothetical_search")])
def test_invalid_config(change):
    with pytest.raises(ValidationError):
        MutationSpec.model_validate(mutation_fixture()[2].model_dump() | change)


@pytest.mark.parametrize("which", ["plan", "model", "requirement", "stress", "config", "anchor"])
def test_approval_gates(which):
    plan, anchor, cfg, reviews = mutation_fixture()
    reviews.decide(dict(plan=plan, model=plan.models[-1].model, requirement=plan.requirements[0],
                        stress=cfg.stress, config=cfg, anchor=anchor)[which], "rejected")
    with pytest.raises(CompilationError):
        experiment(plan, anchor, cfg, reviews)


def test_changed_budget_forged_or_changed_model():
    p, a, c, r = mutation_fixture()
    with pytest.raises(CompilationError):
        experiment(p, a, c.model_copy(update={"evaluations": 768}), r)
    with pytest.raises(CompilationError):
        experiment(p.model_copy(update={"identifier": "another"}), a, c, r)
    with pytest.raises(CompilationError):
        experiment(p, a, c, Reviews(fixture_only=True))


def tiny(*, constraint=False, cost=False, alternatives=False, maximum=100, more=False):
    """Two interacting control fractions, one fixed cost scale and one environmental axis."""
    def fact(k, v, u):
        return Fact(identifier=k, unit=u, value=v, description=k, source="local test")

    def model(k, left, right, unit):
        expr = Binary(kind="binary", operator="*", left=Reference(kind="variable", identifier=left),
                      right=Reference(kind="variable", identifier=right))
        return ModelSpec(unit=unit, model=MathematicalModel(identifier=k+"_model",
                         version="1", output_metric=k, expression=expr))

    x, y = "subsidy_fraction", "discount_fraction"
    facts = (fact(x, .5, "fraction"), fact(y, .5, "fraction"), fact("price", 12, "INR"),
             fact("volume", 1, "orders"))
    rule = Requirement(identifier="target", statement="target", target_metric="score",
                       operator=">=", threshold=.25, scenario_scope="all", unit="fraction",
                       origin="user_provided", evidence_refs=("local",))
    plan = Plan(identifier="tiny", origin="user_provided", gaps=(), assumptions=(), bounds=(),
                original=DiscoveryInput(decision="sample", facts=facts), requirements=(rule,),
                models=(model("score", x, y, "fraction"),))
    anchor = NumericalScenario(identifier="start", origin="user_provided", overrides=(),
                               source="local", plan_ref=Reviews.fingerprint(plan))
    axis = Axis(variable="volume", domain="integer", baseline=1, lower=1, upper=2, step=1,
                unit="orders", direction="both")
    budget = Budget(variables=1, evaluations=2, iterations=10, grid_levels=2,
                    refinement_depth=1, retain=1, timeout_ms=3000, memory_points=2)
    stress = SearchSpec(identifier="stress", plan_ref=anchor.plan_ref, seed=1, rationale="test",
                        scenario_ref=Reviews.fingerprint(anchor), axes=(axis,), constraints=(),
                        budget=budget, evidence="user_provided")
    controls = tuple(Control(variable=k, domain="continuous", baseline=.5, lower=0, upper=1,
                             step=.25, unit="fraction", direction="both",
                             policies={"start": 2, "high": 4} if alternatives else {}) for k in (x, y))
    restrictions = (Feasibility(spec=model("allowed", x, y, "fraction"),
                                operator=">=", threshold=.25),) if constraint else ()
    cfg = MutationSpec(identifier="campaign", stress=stress, version=anchor.plan_ref,
                       additional=stress.model_copy(update=dict(identifier="extra", seed=2)) if more else None,
                       controls=controls, implementation=restrictions, evidence="hypothetical_search",
                       cost=model("cost", x, "price", "INR") if cost else None, limitations="test",
                       candidates=20, evaluations=maximum, ranking="cost" if cost else "failures")
    reviews = Reviews()
    for obj in (plan, rule, plan.models[0].model, anchor, stress, cfg, cfg.additional,
                cfg.cost.model if cost else None, *(c.spec.model for c in restrictions)):
        if obj:
            reviews.decide(obj, "approved")
    return plan, anchor, cfg, reviews


def test_compound_regressions_and_dominance():
    args = tiny()
    report, _ = experiment(*args)
    assert report.dominated and report.nondominated
    assert any(a.broken and a.regressions["target"] for a in report.evaluated)
    assert {len(a.mutation.changes) for a in report.evaluated} == {1, 2}
    assert any(a.conclusion == NO_FAILURE for a in report.evaluated)
    assert all(a.mutation.evidence == "hypothetical_search" for a in report.evaluated)
    assert args[3].status(report.evaluated[0].mutation) == "pending"


def test_policy_alternatives():
    result, _ = experiment(*tiny(alternatives=True))
    assert len(result.evaluated) == 3
    assert all(after == 1 for a in result.evaluated for _, after in a.mutation.changes.values())


def test_cost_and_infeasibility():
    report, _ = experiment(*tiny(cost=True, constraint=True))
    assert report.rejected and report.evaluated
    assert all(not a.broken for a in report.evaluated)
    costs = {a.mutation.identifier: a.cost for a in report.evaluated}
    assert costs[report.ranked[0]] == min(costs.values())
    assert all(isinstance(c, Decimal) for c in costs.values())


@pytest.mark.parametrize("maximum", [2, 3, 4, 5, 7])
def test_budget_never_partial(maximum):
    r, _ = experiment(*tiny(maximum=maximum))
    assert r.consumed == 2 * (1 + len(r.evaluated)) <= maximum
    assert r.termination == "evaluation_budget"


def test_additional_authorization_deduplication():
    args = tiny(more=True)
    r, _ = experiment(*args)
    assert len(r.search_stops) == 2 and len(r.environments) == 2
    assert r.consumed == 4 + 2 * len(r.evaluated)
    args[-1].decide(args[2].additional, "rejected")
    with pytest.raises(CompilationError):
        experiment(*args)


def test_partial_feasibility_excludes_whole_candidate():
    p, a, cfg, r = tiny()
    model = MathematicalModel(identifier="limit", version="1", output_metric="exposure",
        expression=Binary(kind="binary", operator="*",
                          left=Reference(kind="variable", identifier="volume"),
                          right=Reference(kind="variable", identifier="subsidy_fraction")))
    # A fraction of one is allowed at volume one, forbidden at volume two.
    guard = Feasibility(spec=ModelSpec(model=model, unit="orders"), operator="<=", threshold=1)
    # Use a dimensional ratio for fractional exposure instead of a count.
    fact = p.original.facts[-1].model_copy(update={"unit": "ratio"})
    source = p.original.model_copy(update={"facts": (*p.original.facts[:-1], fact)})
    p = p.model_copy(update={"original": source})
    a = a.model_copy(update={"plan_ref": Reviews.fingerprint(p)})
    axis = cfg.stress.axes[0].model_copy(update={"unit": "ratio"})
    stress = cfg.stress.model_copy(update=dict(plan_ref=a.plan_ref, axes=(axis,),
                                                scenario_ref=Reviews.fingerprint(a)))
    guard = guard.model_copy(update={"spec": ModelSpec(model=model, unit="ratio")})
    cfg = cfg.model_copy(update=dict(version=a.plan_ref, stress=stress, implementation=(guard,)))
    r = Reviews()
    for item in (p, a, p.models[0].model, p.requirements[0], stress, cfg, model):
        r.decide(item, "approved")
    report, _ = experiment(p, a, cfg, r)
    assert report.exclusions and all(x["limit"] == (1,) for x in report.exclusions.values())
    assert not set(report.ranked).intersection(report.exclusions)
    assert all(len(a.rows) == 2 for a in report.evaluated)


@pytest.mark.parametrize("change", [dict(subsidy_fraction=(Decimal(1), Decimal("0.499"))),
                                    dict(orders=(Decimal(14000), Decimal(15000)))])
def test_report_rejects_forged_mutation(report, change):
    raw = report.model_dump()
    raw["evaluated"][0]["mutation"]["changes"] = change
    with pytest.raises(ValidationError):
        type(report).model_validate(raw)
