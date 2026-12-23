"""Bounded policy exploration over a single authorized environmental ledger."""
from dataclasses import replace
from decimal import Decimal, localcontext
from hashlib import sha256
from itertools import combinations

from domino.engine.interpreter import evaluate, number
from domino.engine.runner import REPORTING, _execute, compare
from domino.engine.semantics import CompilationError, _infer, check_domain, dimension, unique
from domino.schemas.execution import Status
from domino.schemas.mutation import DeclaredControl, Mutation, MutationSpec
from domino.search.domain import assignment, authorize, replace_input
from domino.search.engine import sample
from domino.search.results import distance
from domino.search.strategies import move

from .results import Comparison, Environment, assess, rankings, row, summary


def validate_controls(plan, cfg):
    """Check editable configuration and independently recheck the approved plan."""
    bounds = {b.variable: b.bounds for b in plan.bounds}
    for axis in cfg.controls:
        key = axis.variable
        if plan.roles or isinstance(axis, DeclaredControl):
            if not plan.permits(key, "controlled"):
                raise CompilationError("controlled_fact_required", key)
            if key not in bounds:
                raise CompilationError("explicit_control_bounds_required", key)
            if not bounds[key].lower <= axis.lower <= axis.upper <= bounds[key].upper:
                raise CompilationError("control_outside_approved_bounds", key)


def _authorize(plan, anchor, cfg, reviews):
    suite, stress, _ = authorize(plan, anchor, cfg.stress, reviews)
    receipt = reviews.approval(cfg)
    if not receipt or anchor.proposal or anchor.overrides:
        raise CompilationError("approved_mutation_and_plain_baseline_required")
    validate_controls(suite.plan, cfg)
    if cfg.additional:
        authorize(plan, anchor, cfg.additional, reviews)
    inputs = {v.identifier: v for v in suite.inputs}
    fixed = {b.variable: b.bounds for b in suite.plan.bounds}
    drivers = {t.requirement.identifier: set(t.variables) for t in suite.tests}
    if cfg.requirement and cfg.requirement not in drivers:
        raise CompilationError("unknown_requirement")
    names = {a.variable for a in cfg.controls}
    if any(names & c.spec.model.references() for c in stress.constraints):
        raise CompilationError("policy_dependent_environment")
    for a in cfg.controls:
        key = a.variable
        item = inputs.get(key)
        if (not item or item.value != number(a.baseline) or item.unit != a.unit
                or not any(key in deps for deps in drivers.values())):
            raise CompilationError("unsupported_control", key)
        low, high = number(a.lower), number(a.upper)
        check_domain(low, a.unit)
        check_domain(high, a.unit)
        if key in fixed and not number(fixed[key].lower) <= low <= high <= number(fixed[key].upper):
            raise CompilationError("control_outside_approved_bounds")
    environment = {a.variable for a in stress.axes}
    constants = {k: v.value for k, v in inputs.items()
                 if k not in names | environment and v.value is not None}
    dims = {k: dimension(inputs[k].unit) for k in names | constants.keys() | environment}
    entries = [c.spec for c in cfg.implementation]
    for c in cfg.implementation:
        check_domain(number(c.threshold), c.spec.unit, threshold=True)
    if cfg.cost:
        if cfg.cost.unit != "INR" or cfg.cost.model.references() & environment:
            raise CompilationError("invalid_cost_unit")
        entries.append(cfg.cost)
    unique([m.model.identifier for m in (*plan.models, *entries)] +
           [c.spec.model.identifier for c in stress.constraints])
    for entry in entries:
        m = entry.model
        if (not reviews.approval(m) or not m.references() <= dims.keys()
                or _infer(m.expression, dims) != dimension(entry.unit)):
            raise CompilationError("invalid_policy_model")
    return suite, receipt, constants


def _policy(cfg, ticks, constants, envs=()):
    values = {}
    for a, tick in zip(cfg.controls, ticks, strict=True):
        low, step, _, last = a.lattice
        if (type(tick) is not int or not 0 <= tick <= last
                or a.policies and tick not in a.policies.values()):
            raise CompilationError("unauthorized_policy")
        values[a.variable] = number(low + step * tick)

    def compute(entry, environment):
        model = entry.model
        known = values | constants | environment
        result = evaluate(model, {k: known[k] for k in model.references()})
        if result.error:
            raise CompilationError("invalid_policy_calculation")
        check_domain(result.value, entry.unit)
        return result.value

    conflicts = {}
    for c in cfg.implementation:
        key = c.spec.model.identifier
        varying = c.spec.model.references() - constants.keys() - values.keys()
        if varying and not envs:
            continue
        cases = enumerate(e.inputs for e in envs) if varying else [(-1, {})]
        failed = tuple(i for i, inputs in cases if compare(
            compute(c.spec, inputs), c.operator, c.threshold, c.spec.unit)[0] != Status.PASS)
        if failed:
            conflicts[key] = failed
    if conflicts:
        return values, conflicts, None
    cost = compute(cfg.cost, {}) if cfg.cost else None
    if cost is not None and cost < 0:
        raise CompilationError("negative_implementation_cost")
    return values, {}, cost


def _proposals(cfg, base, last, priorities, feedback):
    # The generator reads feedback only after a complete paired evaluation.
    endpoints = {}
    for i in priorities:
        options = sorted(cfg.controls[i].policies.values()) or [0, last[i]]
        endpoints[i] = [v for v in options if v != base[i]]
        for v in endpoints[i]:
            yield move(base, i, v), "named policy" if cfg.controls[i].policies else priorities[i]
    for i, j in combinations(priorities, 2):
        for x in endpoints[i]:
            for y in endpoints[j]:
                yield move(move(base, i, x), j, y), "compound boundaries"
    for i in priorities:
        if not cfg.controls[i].policies:
            for tick in (base[i]-1, base[i]+1):
                if 0 <= tick <= last[i]:
                    yield move(base, i, tick), "increment"
    for _ in range(cfg.candidates):
        before = len(feedback)
        for point in sorted(feedback, key=lambda p: (feedback[p], p)):
            for i in priorities:
                if cfg.controls[i].policies or point[i] == base[i]:
                    continue
                nearest = min((p[i] for p in (*feedback, base)
                               if p[i] != point[i] and move(point, i, p[i]) == p),
                              key=lambda t: abs(t-point[i]), default=base[i])
                mid = (nearest + point[i]) // 2
                if mid not in (nearest, point[i]):
                    yield move(point, i, mid), "local refinement"
                for tick in (point[i]-1, point[i]+1):
                    if 0 <= tick <= last[i]:
                        yield move(point, i, tick), "local increment"
        if len(feedback) == before:
            break


def experiment(plan, anchor, config, reviews):
    """Return the comparison and original search report. Never trust supplied observations."""
    if type(config) is not MutationSpec:
        raise CompilationError("invalid_mutation_spec")
    cfg = MutationSpec.model_validate(config.model_dump())
    with localcontext(REPORTING):
        return _experiment(plan, anchor, cfg, reviews)


def _experiment(plan, anchor, cfg, reviews):
    suite, receipt, constants = _authorize(plan, anchor, cfg, reviews)
    plan, anchor = suite.plan, suite.scenario
    base = tuple(a.lattice[2] for a in cfg.controls)
    last = tuple(a.lattice[3] for a in cfg.controls)
    initial, conflicts, _ = _policy(cfg, base, constants)
    if conflicts:
        raise CompilationError("infeasible_original_policy")
    ledger, searches, consumed = {}, [], 0
    for spec in (cfg.stress, cfg.additional):
        if not spec:
            continue
        report, observations = sample(plan, anchor, spec, reviews)
        searches.append(report)
        consumed += report.evaluated
        ids = {p for p, _ in report.failure_index}
        for obs in observations:
            key = obs.point
            ref = sha256(f"{report.authorization.fingerprint}:{key}".encode()).hexdigest()
            ledger.setdefault(key, Environment(ticks=key, inputs=assignment(spec, key),
                              additional=spec == cfg.additional, original=row(obs.tests),
                              counterexample=ref if key in ids else None))
    baseline_evaluations = consumed
    envs = tuple(sorted(ledger.values(), key=lambda e: (e.original.status != Status.FAIL, e.ticks)))
    if cfg.implementation and _policy(cfg, base, constants, envs)[1]:
        raise CompilationError("infeasible_original_environment")
    exclusions = {}
    original = summary(e.original for e in envs)
    failed = {k for e in envs for k, t in e.original.tests.items() if t.status == Status.FAIL}
    transitions = {t.requirement for r in searches for t in r.transitions}
    relevance = {}
    for i, a in enumerate(cfg.controls):
        relevance[i] = {t.requirement.identifier for t in suite.tests if a.variable in t.variables}
    order = sorted(relevance, key=lambda i: (-len(relevance[i] & failed & transitions),
                                              -len(relevance[i] & failed), i))
    priorities = {i: "observed transition boundary" if relevance[i] & transitions else
                  "failed requirement boundary" if relevance[i] & failed else "boundary" for i in order}
    feedback, rejected, evaluated, seen = {}, [], [], {base}
    stop = "exhausted"
    for point, rationale in _proposals(cfg, base, last, priorities, feedback):
        if point in seen:
            continue
        if consumed + len(envs) > cfg.evaluations:
            stop = "evaluation_budget"
            break
        seen.add(point)
        suite, receipt, constants = _authorize(plan, anchor, cfg, reviews)
        values, conflicts, cost = _policy(cfg, point, constants, envs)
        changes = {k: (initial[k], v) for k, v in values.items() if initial[k] != v}
        related = set().union(*(relevance[i] for i in order if point[i] != base[i]))
        refs = tuple(e.counterexample for e in envs if e.counterexample and any(
            e.original.tests[k].status == Status.FAIL for k in related))
        mutation = Mutation(identifier=sha256(f"{receipt.fingerprint}:{point}".encode()).hexdigest(),
                            decision=plan.identifier, parent=cfg.version, authorization=receipt.fingerprint,
                            evidence=cfg.evidence, changes=changes, rationale=rationale,
                            counterexamples=refs, distance=distance(point, base, last))
        if conflicts:
            exclusions[mutation.identifier] = conflicts
            rejected.append(mutation)
        else:
            rows = []
            for env in envs:
                inputs = env.inputs | values
                resolved = tuple(replace_input(v, inputs[v.identifier], receipt.fingerprint)
                                 if v.identifier in inputs else v for v in suite.inputs)
                rows.append(row(_execute(replace(suite, inputs=resolved)).tests))
                consumed += 1
            alt = assess(mutation, cost, envs, original, rows)
            evaluated.append(alt)
            if not alt.incomplete:
                feedback[point] = (alt.summary.counts["FAIL"], len(alt.broken), mutation.distance)
        if len(seen)-1 == cfg.candidates:
            stop = "candidate_budget"
            break
    _authorize(plan, anchor, cfg, reviews)
    return Comparison(decision=plan.identifier, config=cfg, authorization=receipt,
                      requirements=tuple(t.requirement for t in suite.tests),
                      fixed_inputs={v.identifier: v.value for v in suite.inputs
                                    if v.identifier not in initial and v.identifier not in envs[0].inputs},
                      generated=len(seen)-1, baseline_evaluations=baseline_evaluations,
                      environments=envs, original=original, evaluated=tuple(evaluated),
                      rejected=tuple(rejected), exclusions=exclusions, consumed=consumed, termination=stop,
                      search_stops=tuple(r.termination for r in searches),
                      **rankings(cfg, evaluated)), searches[0]
