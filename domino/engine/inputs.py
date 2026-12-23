"""Bind approved numerical inputs without mutating or propagating a causal graph."""
from hashlib import sha256

from domino.graph.causal import build
from domino.schemas.execution import NumericalScenario, Plan, ResolvedInput
from domino.schemas.scenario import Candidate, Limits, Link

from .interpreter import number
from .scenarios import merge_pair
from .semantics import CompilationError, check_domain, unique


def baseline_ref(plan: Plan):
    return sha256(plan.original.model_dump_json().encode()).hexdigest()


def scenario_items(plan: Plan, case: NumericalScenario):
    """Recheck the selected proposal, both source graphs and every review dependency."""
    if case.identifier == "baseline" and case.overrides:
        raise CompilationError("baseline_override")
    root = case.proposal
    if root is None:
        if case.components or case.origin == "ai_hypothesis":
            raise CompilationError("missing_scenario_proposal")
        return ()
    if case.identifier != root.identifier or case.origin != root.evidence_status:
        raise CompilationError("scenario_mismatch")
    if unique(p.identifier for p in case.components) != set(root.components):
        raise CompilationError("missing_component")
    refs = {
        "objectives": {f"o{i}" for i in range(len(plan.objectives))},
        "constraints": {f"c{i}" for i in range(len(plan.constraints))},
        "evidence_refs": {f.identifier for f in plan.original.facts},
        "gaps": {g.identifier for g in plan.gaps},
        "metrics": {m.model.output_metric for m in plan.models},
    }
    maximum = Limits(nodes=48, edges=64, depth=12)
    items = []
    for proposal in (root, *case.components):
        if proposal.baseline_ref != baseline_ref(plan):
            raise CompilationError("stale_baseline")
        items.extend((proposal, *proposal.links))
        if proposal.category == "baseline":
            continue
        candidate = Candidate(
            **{k: getattr(proposal, k) for k in Candidate.model_fields if k != "links"},
            links=tuple(Link(**{k: getattr(e, k) for k in Link.model_fields}) for e in proposal.links),
        )
        if build(candidate, refs, proposal.baseline_ref, maximum, proposal.components) != proposal:
            raise CompilationError("inconsistent_scenario")
    if case.components:
        left, right = sorted(case.components, key=lambda p: p.identifier)
        if any(p.components or p.category == "baseline" for p in (left, right)):
            raise CompilationError("invalid_component")
        if merge_pair(left, right, root.description, refs, maximum) != root:
            raise CompilationError("component_mismatch")
    return tuple(items)


def resolve(plan: Plan, case: NumericalScenario, units, inputs):
    facts = {f.identifier: f for f in plan.original.facts}
    names = facts.keys() | {g.identifier for g in plan.gaps}
    unique(b.variable for b in plan.bounds)
    bounds = {b.variable: (number(b.bounds.lower), number(b.bounds.upper)) for b in plan.bounds}
    unique(v.variable for v in case.overrides)
    overrides = {v.variable: v for v in case.overrides}
    if (bounds.keys() | overrides.keys()) - names:
        raise CompilationError("unknown_input")
    changes = {c.variable: c.direction for c in case.proposal.changes} if case.proposal else {}
    permitted = set().union(*(inputs[key] for key in changes))
    if case.proposal and overrides.keys() - permitted:
        raise CompilationError("undeclared_override")
    missing = set()
    changed = set()
    resolved = []
    for key in sorted(names):
        fact = facts.get(key)
        override = overrides.get(key)
        initial = number(fact.value) if fact else None
        value = number(override.value) if override else initial
        for candidate in (initial, value):
            if candidate is not None:
                check_domain(candidate, units[key])
                if key in bounds and not bounds[key][0] <= candidate <= bounds[key][1]:
                    raise CompilationError("outside_approved_bounds", key)
        if override and value != initial:
            changed.add(key)
        if key in changes:
            if override is None:
                missing.add(key)
                value = None
            elif initial is not None and not (
                value > initial if changes[key] == "increase" else value < initial
            ):
                raise CompilationError("direction_conflict", key)
        source = (override.source if override else
                  fact.source if fact and key not in missing else "missing")
        resolved.append(ResolvedInput(identifier=key, unit=units[key], value=value,
                                      source=source, overridden=override is not None))
    # A qualitative output needs a changed driver, never an invented output value.
    for metric in changes.keys() - names:
        if not changed.intersection(inputs[metric]):
            missing.add(metric)
        missing.update(v.identifier for v in resolved
                       if v.value is None and v.identifier in inputs[metric])
    return tuple(resolved), missing
