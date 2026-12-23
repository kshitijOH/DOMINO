"""Validate the dependency DAG and declared dimensions without evaluating models."""
import re
from collections import Counter
from decimal import Decimal
from graphlib import CycleError, TopologicalSorter

from domino.schemas.execution import Issue, Plan, Status
from domino.schemas.model import Constant, Reference

from .interpreter import number


class CompilationError(ValueError):
    def __init__(self, code, *ids, status=Status.INVALID):
        self.status = status
        self.issue = Issue(code=code, identifiers=tuple(ids))
        super().__init__(code)


def unique(names):
    seen = set()
    for key in names:
        if key in seen:
            raise CompilationError("duplicate_identifier", key)
        seen.add(key)
    return seen


def dimension(unit):
    if not re.fullmatch(r"[A-Za-z_]{1,32}(/[A-Za-z_]{1,32})?", unit):
        raise CompilationError("unsupported_unit")
    result = Counter()
    for i, part in enumerate(unit.split("/")):
        if part not in ("fraction", "ratio"):
            result[part] += -1 if i else 1
    return result


def check_domain(value: Decimal, unit: str, *, threshold=False):
    if unit == "orders" and (value != value.to_integral_value() or (not threshold and value < 0)):
        raise CompilationError("invalid_count")
    if not threshold and unit == "fraction" and not 0 <= value <= 1:
        raise CompilationError("invalid_fraction")
    if not threshold and unit == "INR/orders" and value < 0:
        raise CompilationError("negative_per_order_amount")
    if threshold and unit == "INR" and value.as_tuple().exponent < -2:
        raise CompilationError("sub_cent_threshold")


def _infer(node, dimensions):
    if isinstance(node, Reference):
        return dimensions[node.identifier]
    if isinstance(node, Constant):
        number(node.value)
        return Counter()
    left, right = _infer(node.left, dimensions), _infer(node.right, dimensions)
    if node.operator in ("+", "-"):
        if left != right:
            raise CompilationError("incompatible_addition")
        return left
    result = left.copy()
    if node.operator == "*":
        result.update(right)
    else:
        result.subtract(right)
    return result


def analyze(plan: Plan):
    quantities = (*plan.original.facts, *plan.gaps)
    models = {entry.model.output_metric: entry for entry in plan.models}
    names = unique(q.identifier for q in quantities)
    unique([*names, *(e.model.identifier for e in plan.models),
            *(a.identifier for a in plan.assumptions), *(b.identifier for b in plan.bounds),
            *(r.identifier for r in plan.requirements)])
    if len(models) != len(plan.models) or names & models.keys():
        raise CompilationError("ambiguous_output")
    rates = unique(plan.per_order)
    units = {q.identifier: q.unit for q in quantities}
    for key in rates:
        if units.get(key) != "INR":
            raise CompilationError("invalid_rate_unit", key)
        units[key] = "INR/orders"
    dimensions = {name: dimension(unit) for name, unit in units.items()}
    graph = {}
    for name, entry in sorted(models.items()):
        refs = entry.model.references()
        unknown = refs - names - models.keys()
        if unknown:
            raise CompilationError("unknown_variable", *sorted(unknown))
        graph[name] = sorted(refs & models.keys())
    try:
        order = tuple(TopologicalSorter(graph).static_order())
    except CycleError:
        raise CompilationError("model_cycle") from None
    inputs = {name: {name} for name in names}
    dependencies = {name: set() for name in names}
    for name in order:
        entry = models[name]
        inferred = _infer(entry.model.expression, dimensions)
        if dimension(entry.unit) != inferred:
            raise CompilationError("output_unit_mismatch", name)
        dimensions[name] = inferred
        units[name] = entry.unit
        refs = entry.model.references()
        inputs[name] = set().union(*(inputs[key] for key in refs))
        dependencies[name] = {name}.union(*(dependencies[key] for key in refs))
    for rule in plan.requirements:
        if rule.target_metric not in units:
            raise CompilationError("unknown_target", rule.identifier)
        if rule.unit != units[rule.target_metric]:
            raise CompilationError("threshold_unit_mismatch", rule.identifier)
        check_domain(number(rule.threshold), rule.unit, threshold=True)
    return units, tuple(models[name] for name in order), inputs, dependencies
