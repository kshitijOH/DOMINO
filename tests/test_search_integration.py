from decimal import Decimal

import pytest

from domino.engine.runner import execute
from domino.engine.semantics import CompilationError
from domino.generation.provider import MockProvider
from domino.generation.scenarios import generate_scenarios
from domino.schemas.approval import Reviews
from domino.schemas.decision import Bounds
from domino.schemas.discovery import DiscoveryInput, Fact, Gap, ProposedBounds
from domino.schemas.execution import ModelSpec, NumericalScenario, Override, Plan, Requirement
from domino.schemas.model import Binary, Constant, MathematicalModel, Reference
from domino.schemas.search import Axis, Budget, SearchSpec
from domino.search.engine import replay, search
from scripts.demo_scenarios import SCENARIOS, reference


def setup(plan, axes, *, proposal=None, overrides=(), components=()):
    anchor = NumericalScenario(identifier=proposal.identifier if proposal else "reference",
                               origin="ai_hypothesis" if proposal else "user_provided",
                               source="synthetic test", plan_ref=Reviews.fingerprint(plan),
                               proposal=proposal, components=components, overrides=overrides)
    budget = Budget(variables=4, evaluations=32, iterations=128, grid_levels=5,
                    refinement_depth=8, retain=16, timeout_ms=8000, memory_points=64)
    spec = SearchSpec(identifier="local", plan_ref=anchor.plan_ref,
                      scenario_ref=Reviews.fingerprint(anchor), evidence="user_provided",
                      rationale="isolated tests", axes=axes, constraints=(), budget=budget, seed=5)
    reviews = Reviews()
    for item in (plan, anchor, *plan.requirements, *plan.bounds, *plan.assumptions,
                 *(m.model for m in plan.models), spec):
        reviews.decide(item, "approved")
    return plan, anchor, spec, reviews


def rule(metric, operator, threshold, unit="ratio"):
    return Requirement(identifier="limit_" + metric, statement="Synthetic limit",
                       operator=operator, threshold=threshold, target_metric=metric,
                       unit=unit, scenario_scope="all", origin="user_provided",
                       evidence_refs=("test",))


def domain(operator="<=", threshold=4, start=0, division=False, missing=False, bounds=()):
    x = Reference(kind="variable", identifier="x")
    expr = (Binary(kind="binary", operator="/", left=Constant(kind="constant", value=1), right=x)
            if division else Binary(kind="binary", operator="*", left=x, right=x))
    model = MathematicalModel(identifier="function", version="1", output_metric="y", expression=expr)
    source = DiscoveryInput(decision="Synthetic", facts=(
        Fact(identifier="x", unit="ratio", value=start, description="Independent input", source="test"),))
    gap = Gap(identifier="gap", description="Unknown", unit="ratio", evidence_status="ai_hypothesis")
    rules = (rule("y", operator, threshold),)
    if missing:
        rules += (rule("gap", ">=", 0),)
    plan = Plan(identifier="example", original=source, origin="user_provided",
                models=(ModelSpec(model=model, unit="ratio"),), assumptions=(), requirements=rules,
                bounds=bounds, gaps=(gap,) if missing else ())
    axis = Axis(variable="x", baseline=start, lower=-4, upper=4, direction="both",
                domain="integer", unit="ratio", step=1)
    return setup(plan, (axis,))


@pytest.mark.parametrize("operator,passing,failing", [("<=", 2, 3), ("<", 1, 2)])
def test_nonmonotonic_transitions(operator, passing, failing):
    report = search(*domain(operator))
    assert {(b.passing, b.failing) for b in report.transitions} == {
        (-passing, -failing), (passing, failing)}
    assert report.evaluated == 9
    assert all(w.changes[0].relative is None for w in report.retained)
    assert not report.verified_interactions


def test_baseline_failure_is_separate():
    result = search(*domain(">", 0))
    assert result.baseline.status == "FAIL" and result.counts["FAIL"] == 1
    assert result.discovered == 0 and "Baseline failed" in result.conclusion
    assert not result.retained


def test_invalid_points_not_witnesses():
    result = search(*domain(">=", 0, start=1, division=True))
    assert result.counts["INVALID"] == 1
    assert all(w.assignments["x"] < 0 for w in result.retained)
    assert not result.transitions


def test_missing_inputs_exclude_partial_failure():
    result = search(*domain(missing=True))
    assert result.counts["INCOMPLETE"] == result.evaluated
    assert not result.retained and result.discovered == 0


def test_plan_bounds_are_authoritative():
    b = ProposedBounds(identifier="x_bound", variable="x", bounds=Bounds(lower=-3, upper=4),
                       evidence_status="unverified_assumption")
    with pytest.raises(CompilationError, match="wider_than"):
        search(*domain(bounds=(b,)))


def test_phase_four_case_cannot_be_reused_as_search_candidate():
    plan, anchor, spec, reviews = domain()
    candidate = anchor.model_copy(update={"overrides": (Override(variable="x", value=4, source="manual"),)})
    assert execute(plan, candidate, reviews).status == "INVALID"
    result = replay(plan, anchor, spec, reviews, (8,))
    assert result.retained[0].assignments["x"] == Decimal(4)
    assert execute(plan, candidate, reviews).status == "INVALID"
    assert reviews.status(candidate) == "pending"


def test_phase_three_approved_compound_and_direction():
    _, source = reference()
    generated = generate_scenarios(source, MockProvider(SCENARIOS.read_text()), Reviews())
    scenarios = {s.identifier: s for s in generated.scenarios}
    joint = next(s for s in scenarios.values() if s.components == ("delivery_spend", "warehouse_pressure"))
    components = tuple(scenarios[key] for key in joint.components)
    plan = Plan.from_discovery("test", source, {"delivery_expenditure": "INR",
                               "capacity_utilisation": "ratio", "contribution": "INR"},
                               (rule("orders", "<=", 15000, "orders"),),
                               per_order=("delivery_cost", "aov", "existing_fee"))
    axis = Axis(variable="orders", unit="orders", direction="increase", domain="integer",
                baseline=15000, lower=15000, upper=15002, step=1)
    args = setup(plan, (axis,), proposal=joint, components=components,
                 overrides=(Override(variable="orders", value=15000, source="test"),))
    reviews = args[-1]
    with pytest.raises(CompilationError):
        search(*args)
    for proposal in (joint, *components):
        reviews.decide(proposal, "approved")
        for edge in proposal.links:
            reviews.decide(edge, "approved")
    result = search(*args)
    assert result.discovered == 2 and result.baseline.scenario.proposal == joint
    assert all(w.scenario_id == joint.identifier for w in result.retained)
    wider = args[2].model_copy(update={"axes": (axis.model_copy(
        update={"direction": "both", "lower": 14000}),)})
    reviews.decide(wider, "approved")
    with pytest.raises(CompilationError, match="scenario_direction"):
        search(plan, args[1], wider, reviews)
    reviews.decide(args[2], "approved")
    reviews.decide(components[0].links[0], "rejected")
    with pytest.raises(CompilationError, match="review_rejected"):
        search(*args)
