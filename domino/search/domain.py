"""Narrow authorization boundary for Phase 5. No approvals are issued here."""
from dataclasses import replace
from decimal import Decimal, localcontext

from domino.engine.compiler import compile_tests
from domino.engine.interpreter import evaluate, number
from domino.engine.runner import _execute, compare
from domino.engine.semantics import CompilationError, _infer, analyze, check_domain, dimension, unique
from domino.schemas.approval import Reviews
from domino.schemas.execution import NumericalScenario, Plan, Status
from domino.schemas.search import SearchSpec, TICKS

type Point = tuple[int, ...]


class Infeasible(ValueError):
    """The requested joint point is outside the declared feasible set."""


def authorize(plan: Plan, anchor: NumericalScenario, spec: SearchSpec, reviews: Reviews):
    if type(spec) is not SearchSpec or type(reviews) is not Reviews:
        raise CompilationError("invalid_search_authority")
    spec = SearchSpec.model_validate(spec.model_dump())
    receipt = reviews.approval(spec)
    if receipt is None or reviews.fixture_only != (spec.evidence == "hypothetical_fixture"):
        raise CompilationError("search_not_authorized")
    suite = compile_tests(plan, anchor, reviews)
    if spec.plan_ref != anchor.plan_ref or spec.scenario_ref != reviews.fingerprint(anchor):
        raise CompilationError("search_reference_mismatch")
    if spec.selected_requirement and spec.selected_requirement not in {
        t.requirement.identifier for t in suite.tests
    }:
        raise CompilationError("unknown_ranking_requirement")
    bound = {b.variable: b.bounds for b in plan.bounds}
    original = {f.identifier: number(f.value) for f in plan.original.facts}
    inputs = {v.identifier: v for v in suite.inputs}
    changes = {c.variable: c.direction for c in anchor.proposal.changes} if anchor.proposal else {}
    drivers = analyze(plan)[2]
    allowed = set().union(*(drivers[k] for k in changes))
    for a in spec.axes:
        key = a.variable
        if plan.roles and not plan.permits(key, "environmental"):
            raise CompilationError("environmental_role_required", key)
        if key not in inputs or a.unit != inputs[key].unit or number(a.baseline) != inputs[key].value:
            raise CompilationError("axis_mismatch", key)
        if a.unit == "orders" and a.domain != "integer":
            raise CompilationError("orders_require_integer")
        low, high = number(a.lower), number(a.upper)
        for value in (low, high):
            check_domain(value, a.unit)
        if key in bound and not number(bound[key].lower) <= low <= high <= number(bound[key].upper):
            raise CompilationError("wider_than_approved_bounds")
        if low != high and changes and key not in allowed:
            raise CompilationError("undeclared_scenario_axis", key)
        if key in changes and key in original:
            if ((changes[key] == "increase" and low <= original[key])
                    or (changes[key] == "decrease" and high >= original[key])):
                raise CompilationError("scenario_direction_conflict", key)
    unique([m.model.identifier for m in plan.models] +
           [c.spec.model.identifier for c in spec.constraints])
    unique([*inputs, *(m.model.output_metric for m in plan.models),
            *(c.spec.model.output_metric for c in spec.constraints)])
    dims = {k: dimension(v.unit) for k, v in inputs.items()}
    for constraint in spec.constraints:
        entry = constraint.spec
        if not reviews.approval(entry.model):
            raise CompilationError("unapproved_feasibility_model")
        if any(k not in inputs or inputs[k].value is None for k in entry.model.references()):
            raise CompilationError("unresolved_feasibility_input")
        if _infer(entry.model.expression, dims) != dimension(entry.unit):
            raise CompilationError("feasibility_unit_mismatch")
        check_domain(number(constraint.threshold), entry.unit, threshold=True)
    return suite, spec, receipt


def assignment(spec: SearchSpec, point: Point) -> dict[str, Decimal]:
    if len(point) != len(spec.axes):
        raise CompilationError("point_dimension")
    values = {}
    with localcontext(TICKS):
        for axis, tick in zip(spec.axes, point, strict=True):
            low, step, _, last = axis.lattice
            if type(tick) is not int or not 0 <= tick <= last:
                raise CompilationError("point_outside_domain")
            values[axis.variable] = number(low + step * tick)
    return values


def _evaluate(plan, anchor, spec, reviews, point):
    """Recompile the approved anchor. Vary only resolved inputs, never the decision."""
    suite, spec, receipt = authorize(plan, anchor, spec, reviews)
    values = assignment(spec, point)
    resolved = tuple(
        replace_input(v, values[v.identifier], receipt.fingerprint)
        if v.identifier in values and v.value != values[v.identifier] else v for v in suite.inputs
    )
    known = {v.identifier: v.value for v in resolved}
    if anchor.proposal:
        original = {f.identifier: number(f.value) for f in plan.original.facts}
        drivers = analyze(plan)[2]
        for change in anchor.proposal.changes:
            if change.variable not in known and not any(
                known[k] is not None and known[k] != original.get(k) for k in drivers[change.variable]
            ):
                raise Infeasible("missing scenario driver")
    for constraint in spec.constraints:
        model = constraint.spec.model
        result = evaluate(model, {key: known[key] for key in model.references()})
        if result.error:
            raise CompilationError("invalid_feasibility_evaluation", model.identifier)
        check_domain(result.value, constraint.spec.unit)
        if compare(result.value, constraint.operator, constraint.threshold,
                   constraint.spec.unit)[0] != Status.PASS:
            raise Infeasible("joint_constraint")
    # Do not return this intermediate suite or imply the anchor receipt approves a candidate.
    return _execute(replace(suite, inputs=resolved))


def replace_input(item, value, fingerprint):
    check_domain(value, item.unit)
    return item.model_copy(update={"value": value, "source": f"search/{fingerprint}", "overridden": True})
