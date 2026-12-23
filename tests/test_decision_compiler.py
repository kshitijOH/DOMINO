from dataclasses import FrozenInstanceError, replace
from decimal import Decimal

import pytest
from pydantic import ValidationError

from domino.engine.compiler import CompilationError, compile_tests
from domino.engine.runner import execute, run
from domino.generation.provider import MockProvider
from domino.generation.scenarios import generate_scenarios
from domino.schemas.approval import Reviews
from domino.schemas.decision import Bounds
from domino.schemas.discovery import ProposedBounds
from domino.schemas.execution import (ModelSpec, NumericalScenario, Override, Plan, Requirement,
                                      Status)
from domino.schemas.model import Binary, MathematicalModel, Reference
from scripts.demo_decision_tests import demo, reviewed_fixture
from scripts.demo_scenarios import SCENARIOS, reference


@pytest.fixture
def example():
    _, discovery = reference()
    generated = generate_scenarios(discovery, MockProvider(SCENARIOS.read_text()), Reviews(),
                                   allow_repair=False)
    cases = {p.identifier: p for p in generated.scenarios}
    rules = tuple(Requirement(**r.model_dump(exclude={"identifier", "origin"}),
                              identifier="check_" + r.identifier, origin="user_provided")
                  for r in reviewed_fixture()[0].requirements)
    units = {"contribution": "INR", "delivery_expenditure": "INR", "capacity_utilisation": "ratio"}
    plan = Plan.from_discovery("review_plan", discovery, units, rules,
                               per_order=("aov", "delivery_cost", "existing_fee"))
    return plan, cases


def override(key, value):
    return Override(variable=key, value=value, source="explicit test input")


def bind(plan, *values, proposal=None, components=()):
    return NumericalScenario(identifier=proposal.identifier if proposal else "sample",
                             plan_ref=Reviews.fingerprint(plan), source="offline unit test",
                             origin=proposal.evidence_status if proposal else "user_provided",
                             overrides=values, proposal=proposal, components=components)


def grant(plan, case, *, omit=None):
    reviews = Reviews()
    items = [plan, case, *(e.model for e in plan.models), *plan.assumptions, *plan.bounds,
             *plan.requirements]
    if case.proposal:
        for proposal in (case.proposal, *case.components):
            items.extend([proposal, *proposal.links])
    for item in items:
        if item != omit:
            reviews.decide(item, "approved")
    return reviews


def checked(plan, *values):
    case = bind(plan, *values)
    return execute(plan, case, grant(plan, case))


def test_demo_real_calculations():
    reports = demo()["reports"]
    assert [r["status"] for r in reports] == ["PASS", "FAIL", "FAIL"]
    for report, (contribution, cost, violation) in zip(reports, [
        (2660000, 840000, 0), (2135000, 840000, 365000), (2415000, 910000, 85000)
    ], strict=True):
        assert [Decimal(t["actual"]) for t in report["tests"]] == [contribution, cost, 14000]
        assert Decimal(report["tests"][0]["violation"]) == violation
        assert report["scenario"]["origin"] == "hypothetical_fixture"
        assert all(a["action"] == "approved" for a in report["approvals"])
        assert len(report["models"]) == 2
    assert demo()["reports"] == reports


def test_fixture_approvals_are_private():
    plan, cases, reviews = reviewed_fixture()
    suite = compile_tests(plan, cases[0], reviews)
    assert run(suite, Reviews()).status == Status.INVALID
    changed = plan.model_copy(update={"origin": "ai_hypothesis"})
    assert execute(changed, bind(changed), reviews).error.code == "review_scope_mismatch"


def test_dependency_order_and_trace(example):
    plan, _ = example
    extra = MathematicalModel(identifier="net", version="v2", output_metric="net_metric",
                              expression=Reference(kind="variable", identifier="contribution"))
    rule = plan.requirements[0].model_copy(update={"target_metric": "net_metric"})
    plan = plan.model_copy(update={"models": (ModelSpec(model=extra, unit="INR"), *plan.models),
                                   "requirements": (rule,)})
    result = checked(plan)
    assert result.status == Status.PASS
    assert result.tests[0].model_ids == ("contribution_model", "net")
    assert result.tests[0].variables == ("aov", "delivery_cost", "margin", "orders")
    assert result.models[-1].spec.model.version == "v2"
    assert result.tests[0].actual == 2660000


@pytest.mark.parametrize("issue", ["cycle", "unknown", "duplicate", "mismatch", "addition", "target"])
def test_semantic_rejections(example, issue):
    plan, _ = example
    first, second, *rest = plan.models
    m = first.model
    if issue in ("cycle", "unknown"):
        key = m.output_metric if issue == "cycle" else "undeclared"
        m = m.model_copy(update={"expression": Reference(kind="variable", identifier=key)})
    if issue == "duplicate":
        m = m.model_copy(update={"output_metric": second.model.output_metric})
    if issue == "addition":
        m = m.model_copy(update={"expression": Binary(kind="binary", operator="+",
            left=Reference(kind="variable", identifier="orders"),
            right=Reference(kind="variable", identifier="margin"))})
    changed = ModelSpec(model=m, unit="orders" if issue == "mismatch" else "INR")
    plan = plan.model_copy(update={"models": (changed, second, *rest)})
    if issue == "target":
        plan = plan.model_copy(update={"requirements": (plan.requirements[0].model_copy(
            update={"target_metric": "not_here"}),)})
    assert checked(plan).status == Status.INVALID


@pytest.mark.parametrize("variable,value", [("orders", -1), ("orders", 0.5), ("margin", 2),
                                            ("delivery_cost", -2), ("unknown", 1)])
def test_invalid_override(example, variable, value):
    assert checked(example[0], override(variable, value)).status == Status.INVALID


def test_duplicate_override(example):
    assert checked(example[0], override("orders", 12), override("orders", 11)).status == Status.INVALID


def test_numeric_bounds(example):
    plan, _ = example
    bounds = ProposedBounds(identifier="allowed", variable="orders", bounds=Bounds(lower=1, upper=15000),
                            evidence_status="unverified_assumption")
    plan = plan.model_copy(update={"bounds": (bounds,)})
    assert checked(plan, override("orders", 15000)).status == Status.PASS
    assert checked(plan, override("orders", 15001)).error.code == "outside_approved_bounds"


def test_multiple_violations_and_provenance(example):
    plan, cases = example
    before = plan.model_dump_json()
    case = bind(plan, override("orders", 18000), proposal=cases["demand_growth"])
    report = execute(plan, case, grant(plan, case))
    assert report.status == Status.FAIL
    assert report.violations == ("check_delivery_expenditure_limit", "check_orders_limit")
    assert report.tests[1].actual == 1080000 and report.tests[1].violation == 80000
    assert report.tests[2].violation == 3000
    assert {v.identifier for v in report.inputs if v.overridden} == {"orders"}
    assert before == plan.model_dump_json()


@pytest.mark.parametrize("action", ["pending", "rejected"])
@pytest.mark.parametrize("item", ["plan", "case", "rule", "model", "assumption", "bounds", "proposal", "edge"])
def test_authorization(example, item, action):
    plan, cases = example
    proposal = cases["demand_growth"]
    case = bind(plan, override("orders", 18000), proposal=proposal)
    target = {"plan": plan, "case": case, "rule": plan.requirements[0], "model": plan.models[0].model,
              "assumption": plan.assumptions[0], "bounds": plan.bounds[0], "proposal": proposal,
              "edge": proposal.links[0]}[item]
    reviews = grant(plan, case, omit=target)
    if action == "rejected":
        reviews.decide(target, "rejected")
    with pytest.raises(CompilationError) as error:
        compile_tests(plan, case, reviews)
    assert error.value.issue.code == "review_" + action
    assert execute(plan, case, reviews).status == Status.INVALID


def test_incomplete_qualitative_change(example):
    plan, cases = example
    case = bind(plan, proposal=cases["demand_growth"])
    result = execute(plan, case, grant(plan, case))
    assert result.status == Status.INCOMPLETE and not result.models
    assert all(t.actual is None and t.error.identifiers == ("orders",) for t in result.tests)


def test_direction_and_undeclared_change(example):
    plan, cases = example
    for key in ("orders", "aov"):
        case = bind(plan, override(key, 10), proposal=cases["demand_growth"])
        assert execute(plan, case, grant(plan, case)).status == Status.INVALID


def test_compound_requires_components_and_links(example):
    plan, proposals = example
    compound = next(p for p in proposals.values()
                    if p.components == ("delivery_spend", "warehouse_pressure"))
    parts = tuple(proposals[k] for k in compound.components)
    missing = bind(plan, override("orders", 16000), proposal=compound)
    assert execute(plan, missing, grant(plan, missing)).status == Status.INVALID
    case = bind(plan, override("orders", 16000), proposal=compound, components=parts)
    reviews = grant(plan, case)
    assert execute(plan, case, reviews).status == Status.FAIL
    for item in (*parts, *parts[1].links):
        reviews = grant(plan, case, omit=item)
        assert execute(plan, case, reviews).status == Status.INVALID


def test_artifact_tampering_and_revocation(example):
    plan, _ = example
    case = bind(plan)
    reviews = grant(plan, case)
    suite = compile_tests(plan, case, reviews)
    with pytest.raises(FrozenInstanceError):
        suite.tests = ()
    assert run(replace(suite, inputs=()), reviews).error.code == "altered_artifact"
    assert run(replace(suite, tests=suite.tests[1:]), reviews).status == Status.INVALID
    reviews.decide(plan.models[0].model, "rejected")
    assert run(suite, reviews).status == Status.INVALID


def test_stale_approvals(example):
    plan, _ = example
    case = bind(plan)
    reviews = grant(plan, case)
    changed = case.model_copy(update={"overrides": (override("orders", 18000),)})
    assert execute(plan, changed, reviews).error.code == "review_pending"
    edited = plan.model_copy(update={"original": plan.original.model_copy(update={"decision": "new"})})
    assert execute(edited, case, reviews).error.code == "stale_plan"
    for update in ({"version": "2"}, {"expression": Reference(kind="variable", identifier="orders")}):
        assert reviews.status(plan.models[0].model.model_copy(update=update)) == "pending"


def test_forged_approval(example):
    plan, _ = example
    with pytest.raises(ValidationError):
        NumericalScenario.model_validate(dict(bind(plan).model_dump(), approved=True))
    with pytest.raises(ValidationError):
        Plan.model_validate(dict(plan.model_dump(), approval="approved"))


def test_missing_gap_is_never_replaced_by_estimate(example):
    plan, _ = example
    gap = plan.gaps[0].model_copy(update={"estimate": 0.7})
    rule = plan.requirements[0].model_copy(update={
        "unit": "fraction", "threshold": 0.6, "target_metric": gap.identifier})
    plan = plan.model_copy(update={"requirements": (rule, plan.requirements[2]),
                                   "gaps": (gap, *plan.gaps[1:])})
    report = checked(plan)
    assert report.status == Status.INCOMPLETE
    assert report.tests[0].error.code == "missing_input"
    assert report.tests[1].status == Status.PASS
    mixed = checked(plan, override("orders", 16000))
    assert mixed.status == Status.FAIL and mixed.violations == ("check_orders_limit",)
    assert mixed.incomplete == (rule.identifier,)
    assert checked(plan, override(gap.identifier, 0.75)).status == Status.PASS


def test_division_error_keeps_independent_violations(example):
    plan, _ = example
    ratio = plan.requirements[0].model_copy(update={
        "target_metric": "capacity_utilisation", "threshold": 1, "unit": "ratio", "operator": "<="})
    plan = plan.model_copy(update={"requirements": (ratio, plan.requirements[2])})
    report = checked(plan, override("orders", 16000), override("orders_limit", 0))
    assert report.status == Status.INVALID
    assert report.invalid == (ratio.identifier,) and report.violations == ("check_orders_limit",)
    assert report.tests[0].error.code == "division_by_zero"
    assert report.tests[0].actual is report.tests[0].violation is None


def test_two_model_cycle(example):
    plan, _ = example
    m, n, *rest = plan.models

    def refer(a, b):
        expr = Reference(kind="variable", identifier=b.model.output_metric)
        return ModelSpec(model=a.model.model_copy(update={"expression": expr}), unit=a.unit)

    cyclic = plan.model_copy(update={"models": (refer(m, n), refer(n, m), *rest)})
    assert checked(cyclic).error.code == "model_cycle"


def test_no_matching_requirements(example):
    plan, _ = example
    rule = plan.requirements[0].model_copy(update={"scenario_scope": "other"})
    assert checked(plan.model_copy(update={"requirements": (rule,)})).error.code == "no_applicable_tests"


def test_reject_undeclared_dimensions_and_invalid_business_threshold(example):
    plan, _ = example
    rule = plan.requirements[0]
    for change in ({"unit": "orders"}, {"threshold": 1.001}):
        edited = plan.model_copy(update={"requirements": (rule.model_copy(update=change),)})
        assert checked(edited).status == Status.INVALID
    assert checked(plan.model_copy(update={"per_order": ()})).status == Status.INVALID


def test_reject_baseline_override_and_invalidate_context(example):
    plan, cases = example
    case = bind(plan, proposal=cases["baseline"])
    reviews = grant(plan, case)
    assert execute(plan, case, reviews).status == Status.PASS
    altered = bind(plan, override("orders", 1), proposal=cases["baseline"])
    assert execute(plan, altered, grant(plan, altered)).error.code == "baseline_override"
    original = plan.original.model_copy(update={"context": "Revised conditions"})
    updated = plan.model_copy(update={"original": original})
    with pytest.raises(ValueError, match="fresh review"):
        reviews.decide(updated, "approved")
    stale = bind(updated, proposal=cases["baseline"])
    assert execute(updated, stale, grant(updated, stale)).error.code == "stale_baseline"


def test_model_approval_cannot_be_replaced_by_plan_review(example):
    plan, _ = example
    case = bind(plan)
    reviews = grant(plan, case)
    first = plan.models[0]
    model = first.model.model_copy(update={"version": "2"})
    edited = plan.model_copy(update={"models": (ModelSpec(model=model, unit="INR"), *plan.models[1:])})
    updated = bind(edited)
    reviews.decide(edited, "approved")
    reviews.decide(updated, "approved")
    assert execute(edited, updated, reviews).error.code == "review_pending"
    assert execute(plan, case, reviews).status == Status.INVALID


def test_phase_three_numeric_splitting(example):
    plan, cases = example
    proposal = cases["splitting"]
    missing = bind(plan, override("aov", 850), proposal=proposal)
    result = execute(plan, missing, grant(plan, missing))
    assert result.status == Status.INCOMPLETE
    assert "order_splitting" in result.tests[0].error.identifiers
    # Explicit synthetic test inputs only. No rate is inferred from a causal edge.
    complete = bind(plan, override("aov", 850), override("order_splitting", 0.1), proposal=proposal)
    finished = execute(plan, complete, grant(plan, complete))
    assert finished.status == Status.FAIL and finished.tests[0].actual == 2135000


def test_numeric_scope_and_evidence(example):
    plan, _ = example
    rule = plan.requirements[-1].model_copy(update={"operator": "!=", "scenario_scope": "sample"})
    result = checked(plan.model_copy(update={"requirements": (rule,)}))
    assert result.status == Status.PASS
    assert result.tests[0].requirement.origin == "user_provided"
    assert result.tests[0].requirement.evidence_refs
    assert result.tests[0].model_ids == ()
    assert all(a.scope == "assignment" for a in result.approvals)
    assert {a.item_type for a in result.approvals} >= {"Plan", "Requirement", "NumericalScenario"}


def test_fixture_records_cannot_enter_generation():
    _, source = reference()
    provider = MockProvider(SCENARIOS.read_text())
    with pytest.raises(ValueError, match="fixture approvals"):
        generate_scenarios(source, provider, reviewed_fixture()[2])
    assert not provider.calls


def test_non_authoritative_wrong_formula_stays_pending():
    plan, cases, reviews = reviewed_fixture()
    approved = plan.models[0].model
    # This structurally valid proposal gets no review and is never evaluated.
    def ref(name):
        return Reference(kind="variable", identifier=name)

    def op(left, symbol, right):
        return Binary(kind="binary", operator=symbol, left=left, right=right)

    expr = op(op(op(ref("orders"), "*", ref("aov")), "+",
                 op(ref("orders"), "*", ref("delivery_cost"))), "*", ref("margin"))
    wrong = MathematicalModel(identifier=approved.identifier, version=approved.version,
                              output_metric=approved.output_metric, expression=expr)
    assert reviews.status(wrong) == "pending"
    assert cases[0].plan_ref == Reviews.fingerprint(plan)


def test_missing_review_dependencies_and_threshold_changes(example):
    plan, _ = example
    case = bind(plan)
    reviews = grant(plan, case)
    for change in ({"assumptions": ()}, {"bounds": ()}, {"models": ()},
                   {"requirements": (plan.requirements[0].model_copy(update={"threshold": 0}),)}):
        edited = plan.model_copy(update=change)
        assert execute(edited, case, reviews).error.code == "stale_plan"


def test_intermediate_money_is_not_quantized(example):
    plan, _ = example
    first, second = plan.models[:2]
    # Two model stages share raw INR values before currency reporting.
    from domino.schemas.model import Constant

    def scale(spec, key, factor):
        expr = Binary(kind="binary", operator="*", left=Reference(kind="variable", identifier=key),
                      right=Constant(kind="constant", value=factor))
        return ModelSpec(model=spec.model.model_copy(update={"expression": expr}), unit="INR")

    plan = plan.model_copy(update={"models": (scale(first, "orders_fee", 0.005),
                                               scale(second, "contribution", 100)),
                                   "per_order": ("aov", "delivery_cost")})
    # A separately sourced synthetic input, with no change to the original reference values.
    from domino.schemas.discovery import Fact
    fact = Fact(identifier="orders_fee", description="Synthetic amount", unit="INR",
                value=1, source="test")
    original = plan.original.model_copy(update={"facts": (*plan.original.facts, fact)})
    report = checked(plan.model_copy(update={"original": original}))
    assert report.models[0].evaluation.value == Decimal("0.005")
    assert report.tests[0].actual == Decimal("0.00")
    assert report.tests[1].actual == Decimal("0.50")
