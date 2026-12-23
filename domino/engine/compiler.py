"""Deterministic compilation with no numerical model execution."""
from dataclasses import dataclass

from domino.schemas.approval import Review, Reviews
from domino.schemas.execution import ModelSpec, NumericalScenario, Plan, Requirement, ResolvedInput

from .inputs import baseline_ref, resolve, scenario_items
from .semantics import CompilationError, analyze


@dataclass(frozen=True, slots=True)
class CompiledTest:
    requirement: Requirement
    models: tuple[ModelSpec, ...]
    variables: tuple[str, ...]
    missing: tuple[str, ...]
    baseline_ref: str
    approvals: tuple[Review, ...]


@dataclass(frozen=True, slots=True)
class CompiledSuite:
    plan: Plan
    scenario: NumericalScenario
    inputs: tuple[ResolvedInput, ...]
    tests: tuple[CompiledTest, ...]


def _compile(plan, scenario, reviews):
    # Revalidate even Pydantic copies constructed with unchecked updates.
    plan = Plan.model_validate(plan.model_dump())
    scenario = NumericalScenario.model_validate(scenario.model_dump())
    if scenario.plan_ref != reviews.fingerprint(plan):
        raise CompilationError("stale_plan")
    if reviews.fixture_only != (plan.origin == "hypothetical_fixture"):
        raise CompilationError("review_scope_mismatch")
    if reviews.fixture_only:
        if (scenario.origin != "hypothetical_fixture" or scenario.proposal is not None
                or any(r.origin != "hypothetical_fixture" for r in plan.requirements)):
            raise CompilationError("fixture_only")
    elif (scenario.origin == "hypothetical_fixture"
          or any(r.origin == "hypothetical_fixture" for r in plan.requirements)):
        raise CompilationError("fixture_only")

    units, ordered, inputs, dependencies = analyze(plan)
    records = []
    for item in (plan, *(m.model for m in ordered), *plan.assumptions, *plan.bounds,
                 *plan.requirements, scenario, *scenario_items(plan, scenario)):
        record = reviews.approval(item)
        if record is None:
            raise CompilationError(f"review_{reviews.status(item)}", item.identifier)
        if record not in records:
            records.append(record)
    approvals = tuple(records)
    resolved, required_changes = resolve(plan, scenario, units, inputs)
    unknown = {v.identifier for v in resolved if v.value is None}

    tests = []
    for rule in sorted(plan.requirements, key=lambda r: r.identifier):
        if rule.scenario_scope not in ("all", scenario.identifier):
            continue
        variables = inputs[rule.target_metric]
        models = tuple(m for m in ordered if m.model.output_metric in dependencies[rule.target_metric])
        missing = required_changes | (variables & unknown)
        tests.append(CompiledTest(rule, models, tuple(sorted(variables)), tuple(sorted(missing)),
                                  baseline_ref(plan), approvals))
    if not tests:
        raise CompilationError("no_applicable_tests")
    return CompiledSuite(plan, scenario, resolved, tuple(tests))


def compile_tests(plan: Plan, scenario: NumericalScenario, reviews: Reviews) -> CompiledSuite:
    try:
        return _compile(plan, scenario, reviews)
    except CompilationError:
        raise
    except (ValueError, TypeError, AttributeError, ArithmeticError, RecursionError):
        pass
    raise CompilationError("invalid_compilation_input")
