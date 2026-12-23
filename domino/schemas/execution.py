"""Phase 4 input contracts. Approval state belongs solely to Reviews."""
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .decision_test import DecisionTest
from .discovery import DiscoveryInput, DiscoveryResult, Gap, Items, ProposedAssumption, ProposedBounds
from .evidence import Number, Record, Text
from .model import MathematicalModel
from .scenario import ScenarioProposal

type Origin = Literal["user_provided", "ai_hypothesis", "hypothetical_fixture"]


class Status(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    INVALID = "INVALID"
    INCOMPLETE = "INCOMPLETE"


class Issue(Record):
    code: Text
    identifiers: tuple[Text, ...] = ()


class Requirement(DecisionTest):
    statement: Text
    unit: Text
    origin: Origin
    evidence_refs: Annotated[Items[Text], Field(min_length=1)]


class ModelSpec(Record):
    model: MathematicalModel
    unit: Text


class InputRole(Record):
    variable: Text
    role: Literal["fixed", "environmental", "controlled"]


class Plan(Record):
    identifier: Text
    origin: Origin
    original: DiscoveryInput
    gaps: Items[Gap]
    models: Items[ModelSpec]
    assumptions: Items[ProposedAssumption]
    bounds: Items[ProposedBounds]
    requirements: Annotated[Items[Requirement], Field(min_length=1)]
    objectives: Items[Text] = ()
    constraints: Items[Text] = ()
    per_order: Items[Text] = ()

    # Omit absent declarations to preserve pre-7.3 serialized plans and receipts.
    roles: Items[InputRole] = Field(default=(), exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def check_roles(self):
        if self.roles:
            names = {f.identifier for f in self.original.facts}
            if len(self.roles) != len(names) or {r.variable for r in self.roles} != names:
                raise ValueError("declare one role per numerical fact")
        return self

    def permits(self, variable, role):
        return any(r.variable == variable and r.role == role for r in self.roles)

    @classmethod
    def from_discovery(cls, identifier: str, discovery: DiscoveryResult, units: dict[str, str],
                       requirements: tuple[Requirement, ...], *, per_order=()):
        draft = discovery.draft
        if units.keys() != {m.output_metric for m in draft.models}:
            raise ValueError("expected a unit for every discovered output")
        return cls(identifier=identifier, origin="ai_hypothesis", original=discovery.original,
                   gaps=draft.missing, assumptions=draft.assumptions, bounds=draft.proposed_bounds,
                   models=tuple(ModelSpec(model=m, unit=units[m.output_metric]) for m in draft.models),
                   requirements=requirements, per_order=per_order,
                   objectives=draft.objectives, constraints=draft.constraints)


class Override(Record):
    variable: Text
    value: Number
    source: Text


class NumericalScenario(Record):
    identifier: Text
    plan_ref: Text
    origin: Origin
    source: Text
    overrides: Annotated[tuple[Override, ...], Field(max_length=64)]
    proposal: ScenarioProposal | None = None
    components: Annotated[tuple[ScenarioProposal, ...], Field(max_length=2)] = ()


class ResolvedInput(Record):
    identifier: Text
    unit: Text
    value: Decimal | None
    source: Text
    overridden: bool
