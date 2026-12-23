"""Approved policy definitions. No approval fields are accepted from candidates."""
from decimal import Decimal
from typing import Annotated, Literal, Self, get_args

from pydantic import Field, model_validator

from .evidence import Record, Text
from .execution import ModelSpec, Plan
from .search import Axis, Feasibility, SearchSpec


class PolicyAxis(Axis):
    # Named policies restrict execution to an explicit subset of lattice ticks.
    policies: Annotated[dict[Text, int], Field(max_length=16)] = {}

    @model_validator(mode="after")
    def options(self) -> Self:
        _, _, base, end = self.lattice
        if not end:
            raise ValueError("empty control domain")
        if self.policies:
            ticks = set(self.policies.values())
            if (len(ticks) != len(self.policies) or len(ticks) < 2 or base not in ticks
                    or min(ticks) < 0 or max(ticks) > end):
                raise ValueError("invalid policy alternatives")
        return self


LegacyName = Literal["subsidy_fraction", "discount_fraction", "service_fee", "policy_code"]


class Control(PolicyAxis):
    """Legacy axes keep their original names, constraints and serialized shape."""
    variable: LegacyName

    @model_validator(mode="after")
    def legacy(self):
        unit = {"service_fee": "INR/orders", "policy_code": "ratio"}.get(self.variable, "fraction")
        if self.unit != unit:
            raise ValueError("unsupported control domain")
        if self.variable == "policy_code" and (not self.policies or self.domain != "integer"):
            raise ValueError("explicit policy codes required")
        return self


class DeclaredControl(PolicyAxis):
    source: Literal["plan"]

    @model_validator(mode="after")
    def numerical(self):
        if self.variable in get_args(LegacyName):
            raise ValueError("legacy control requires its original contract")
        if self.unit == "orders" and self.domain != "integer":
            raise ValueError("order counts must be integer")
        return self


class MutationSpec(Record):
    identifier: Text
    version: Text
    stress: SearchSpec
    additional: SearchSpec | None = None
    controls: Annotated[tuple[Control | DeclaredControl, ...], Field(min_length=1, max_length=4)]
    implementation: Annotated[tuple[Feasibility, ...], Field(max_length=8)]
    cost: ModelSpec | None = None
    limitations: Text
    evidence: Literal["hypothetical_fixture", "hypothetical_search"]
    candidates: int = Field(ge=1, le=32)
    evaluations: int = Field(ge=1, le=8192)
    ranking: Literal["failures", "repairs", "regressions", "change", "cost", "margin", "pareto"]
    requirement: Text | None = None

    @model_validator(mode="after")
    def validate_scope(self) -> Self:
        names = {a.variable for a in self.controls}
        if len(names) != len(self.controls) or names.intersection(a.variable for a in self.stress.axes):
            raise ValueError("ambiguous policy roles")
        if self.version != self.stress.plan_ref or (self.evidence == "hypothetical_fixture") != (
                self.stress.evidence == "hypothetical_fixture"):
            raise ValueError("scope mismatch")
        total = self.stress.budget.evaluations
        if self.additional:
            excluded = {"identifier", "seed", "budget"}
            if (self.additional.identifier == self.stress.identifier or
                    self.additional.model_dump(exclude=excluded) != self.stress.model_dump(exclude=excluded)):
                raise ValueError("additional search must preserve domain")
            total += self.additional.budget.evaluations
        if total > self.evaluations or (self.ranking == "margin" and not self.requirement):
            raise ValueError("invalid comparison budget or metric")
        return self


class Mutation(Record):
    identifier: Text
    decision: Text
    parent: Text
    authorization: Text
    evidence: Literal["hypothetical_fixture", "hypothetical_search"]
    rationale: Text
    changes: dict[Text, tuple[Decimal, Decimal]]
    counterexamples: tuple[Text, ...]
    distance: Decimal


class Version(Record):
    identifier: Text
    plan: Plan
    mutation: Mutation | None = None
