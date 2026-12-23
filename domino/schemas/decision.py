from typing import Self

from pydantic import field_validator, model_validator

from .evidence import EvidenceStatus, Number, Record, Text


class Bounds(Record):
    lower: Number
    upper: Number

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.lower > self.upper:
            raise ValueError("reversed bounds")
        return self


class Quantity(Record):
    identifier: Text
    description: Text
    unit: Text


class Variable(Quantity):
    value: Number | None = None
    approved_bounds: Bounds | None = None
    evidence_status: EvidenceStatus

    @model_validator(mode="after")
    def within_bounds(self) -> Self:
        b = self.approved_bounds
        if b and self.value is not None and not b.lower <= self.value <= b.upper:
            raise ValueError("value outside approved bounds")
        return self


class Assumption(Record):
    identifier: Text
    statement: Text
    evidence_status: EvidenceStatus
    human_approved: bool = False

    @field_validator("human_approved")
    @classmethod
    def reject_approval_claim(cls, value: bool) -> bool:
        if value:
            raise ValueError("approval requires a separate human review workflow")
        return value


class DecisionInput(Record):
    description: Text
    context: Text
    variables: tuple[Variable, ...]
    assumptions: tuple[Assumption, ...]
    objectives: tuple[Text, ...]
    requirements: tuple[Text, ...]

    @model_validator(mode="after")
    def unique(self) -> Self:
        ids = [item.identifier for item in (*self.variables, *self.assumptions)]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate decision identifier")
        return self
