"""Immutable, reviewable numerical search contracts."""
from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from .evidence import Number, Record, Text
from .execution import ModelSpec

# Exact tick arithmetic for the admitted scales, independent of caller context.
TICKS = Context(prec=80, rounding=ROUND_HALF_EVEN)
type Ranking = Literal["distance", "fewest", "violations", "interaction", "severity"]
type Strategy = Literal["baseline", "boundary", "corner", "single", "compound", "grid",
                        "random", "transition", "refinement", "isolation", "replay"]


class Axis(Record):
    variable: Text
    unit: Text
    domain: Literal["integer", "continuous"]
    direction: Literal["both", "increase", "decrease", "fixed"]
    lower: Number
    baseline: Number
    upper: Number
    step: Number

    @property
    def lattice(self) -> tuple[Decimal, Decimal, int, int]:
        low, base, high, step = (Decimal(str(x)) for x in
                                 (self.lower, self.baseline, self.upper, self.step))
        with localcontext(TICKS):
            if not low <= base <= high or not Decimal("1e-12") <= step <= 10**15:
                raise ValueError("invalid bounds or step")
            if any(abs(x) > 10**15 or x.as_tuple().exponent < -12 for x in (low, base, high)):
                raise ValueError("unsupported scale")
            if (high - low) % step or (base - low) % step or (high - low) / step > 1_000_000:
                raise ValueError("misaligned or oversized lattice")
            if self.domain == "integer" and any(x != x.to_integral_value() for x in (low, step)):
                raise ValueError("integer lattice required")
            if self.direction in ("increase", "fixed") and low != base:
                raise ValueError("lower bound violates direction")
            if self.direction in ("decrease", "fixed") and high != base:
                raise ValueError("upper bound violates direction")
            return low, step, int((base-low)/step), int((high-low)/step)

    @model_validator(mode="after")
    def validate_lattice(self) -> Self:
        self.lattice
        return self


class Feasibility(Record):
    """An independently reviewed, input-only expression and a joint constraint."""
    spec: ModelSpec
    operator: Literal["<", "<=", ">", ">=", "==", "!="]
    threshold: Number


class Budget(Record):
    variables: int = Field(ge=1, le=8)
    evaluations: int = Field(ge=1, le=2048)
    iterations: int = Field(ge=1, le=20000)
    grid_levels: int = Field(ge=2, le=17)
    refinement_depth: int = Field(ge=0, le=24)
    retain: int = Field(ge=1, le=128)
    timeout_ms: int = Field(ge=1, le=120000)
    memory_points: int = Field(ge=1, le=2048)


class SearchSpec(Record):
    identifier: Text
    plan_ref: Text
    scenario_ref: Text
    evidence: Literal["hypothetical_fixture", "user_provided"]
    rationale: Text
    axes: Annotated[tuple[Axis, ...], Field(min_length=1, max_length=8)]
    constraints: Annotated[tuple[Feasibility, ...], Field(max_length=8)]
    budget: Budget
    seed: int = Field(ge=0, le=2**63-1)
    ranking: Ranking = "distance"
    selected_requirement: Text | None = None
    algorithm: Literal["bounded-v1"] = "bounded-v1"

    @model_validator(mode="after")
    def limits(self) -> Self:
        if len(self.axes) > self.budget.variables or len({a.variable for a in self.axes}) != len(self.axes):
            raise ValueError("duplicate or excessive axes")
        if self.ranking == "severity" and not self.selected_requirement:
            raise ValueError("select a single requirement for severity")
        return self
