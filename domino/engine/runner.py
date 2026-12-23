"""Run only recompiled, currently authorized suites."""
from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext
from operator import eq, ge, gt, le, lt, ne

from domino.schemas.approval import Review, Reviews
from domino.schemas.evidence import Record, Text
from domino.schemas.execution import (Issue, ModelSpec, NumericalScenario, Plan, Requirement,
                                      ResolvedInput, Status)

from .compiler import CompiledSuite, compile_tests
from .inputs import baseline_ref
from .interpreter import Evaluation, evaluate, number
from .semantics import CompilationError, check_domain

COMPARE = {"<": lt, "<=": le, "==": eq, "!=": ne, ">=": ge, ">": gt}
# Enough digits to subtract any two admitted values, including opposite exponents.
REPORTING = Context(prec=160, rounding=ROUND_HALF_EVEN, Emin=-200, Emax=200)


class ModelResult(Record):
    spec: ModelSpec
    evaluation: Evaluation


class Outcome(Record):
    scenario_id: Text
    requirement: Requirement
    model_ids: tuple[Text, ...]
    model_versions: tuple[Text, ...]
    variables: tuple[Text, ...]
    status: Status
    actual: Decimal | None = None
    margin: Decimal | None = None
    violation: Decimal | None = None
    error: Issue | None = None


class Report(Record):
    scenario_id: Text
    status: Status
    baseline_ref: Text
    error: Issue | None = None
    scenario: NumericalScenario | None = None
    inputs: tuple[ResolvedInput, ...] = ()
    approvals: tuple[Review, ...] = ()
    models: tuple[ModelResult, ...] = ()
    tests: tuple[Outcome, ...] = ()
    violations: tuple[Text, ...] = ()
    incomplete: tuple[Text, ...] = ()
    invalid: tuple[Text, ...] = ()


def compare(actual, operator, threshold, unit):
    with localcontext(REPORTING):
        actual, threshold = number(actual), number(threshold)
        if unit == "INR":
            actual = actual.quantize(Decimal("0.01"))
        passed = COMPARE[operator](actual, threshold)
        delta = actual - threshold
        if operator in ("<", "<="):
            delta = -delta
        elif operator == "==":
            delta = -abs(delta)
        elif operator == "!=":
            delta = abs(delta)
        violation = Decimal(0) if passed else abs(delta)
        return Status.PASS if passed else Status.FAIL, actual, delta, violation


def _execute(suite: CompiledSuite):
    values = {v.identifier: v.value for v in suite.inputs if v.value is not None}
    scenario = suite.scenario
    results = {}
    outcomes = []
    for test in suite.tests:
        rule = test.requirement
        trace = dict(scenario_id=scenario.identifier, requirement=rule, variables=test.variables,
                     model_ids=tuple(m.model.identifier for m in test.models),
                     model_versions=tuple(m.model.version for m in test.models))
        if test.missing:
            outcomes.append(Outcome(**trace, status=Status.INCOMPLETE,
                                    error=Issue(code="missing_input", identifiers=test.missing)))
            continue
        for spec in test.models:
            model = spec.model
            metric = model.output_metric
            if metric not in results:
                result = evaluate(model, {k: values[k] for k in model.references()})
                if not result.error:
                    try:
                        check_domain(result.value, spec.unit)
                        values[metric] = result.value
                    except CompilationError as error:
                        result = Evaluation(error=error.issue)
                results[metric] = ModelResult(spec=spec, evaluation=result)
            error = results[metric].evaluation.error
            if error:
                outcomes.append(Outcome(**trace, status=Status.INVALID, error=error))
                break
        else:
            status, actual, margin, violation = compare(
                values[rule.target_metric], rule.operator, rule.threshold, rule.unit)
            outcomes.append(Outcome(**trace, status=status, actual=actual,
                                    margin=margin, violation=violation))

    def ids(status):
        return tuple(o.requirement.identifier for o in outcomes if o.status == status)

    invalid, failed, missing = ids(Status.INVALID), ids(Status.FAIL), ids(Status.INCOMPLETE)
    status = (Status.INVALID if invalid else Status.FAIL if failed else
              Status.INCOMPLETE if missing else Status.PASS)
    return Report(scenario_id=scenario.identifier, scenario=scenario, status=status,
                  baseline_ref=suite.tests[0].baseline_ref, inputs=suite.inputs,
                  approvals=suite.tests[0].approvals, models=tuple(results.values()),
                  tests=tuple(outcomes), violations=failed, incomplete=missing, invalid=invalid)


def run(suite: CompiledSuite, reviews: Reviews) -> Report:
    """Stored receipts alone never authorize a run. Only use the freshly rebuilt suite."""
    try:
        current = compile_tests(suite.plan, suite.scenario, reviews)
        if current != suite:
            raise CompilationError("altered_artifact")
    except CompilationError as error:
        return Report(scenario_id=suite.scenario.identifier, baseline_ref=baseline_ref(suite.plan),
                      status=error.status, error=error.issue)
    return _execute(current)


def execute(plan: Plan, scenario: NumericalScenario, reviews: Reviews) -> Report:
    """Compile and immediately use the newly authorized snapshot."""
    try:
        suite = compile_tests(plan, scenario, reviews)
    except CompilationError as error:
        return Report(scenario_id=scenario.identifier, baseline_ref=baseline_ref(plan),
                      status=error.status, error=error.issue)
    return _execute(suite)
