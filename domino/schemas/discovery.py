from typing import Annotated, Literal, Self

from pydantic import Field, computed_field, model_validator

from domino.validation import InvalidOutput

from .decision import Bounds, Quantity
from .evidence import EvidenceStatus, Number, Record, Text
from .model import MathematicalModel

type Items[T] = Annotated[tuple[T, ...], Field(max_length=32)]


class Fact(Quantity):
    value: Number
    source: Text
    evidence_status: Literal[EvidenceStatus.USER_PROVIDED] = EvidenceStatus.USER_PROVIDED


class DiscoveryInput(Record):
    decision: Text
    context: Text | None = None
    facts: Items[Fact] = ()

    @model_validator(mode="after")
    def check_input(self) -> Self:
        if len({f.identifier for f in self.facts}) != len(self.facts):
            raise ValueError("duplicate fact")
        if len(self.model_dump_json().encode()) > 16384:
            raise ValueError("input too large")
        return self


class Gap(Quantity):
    value: None = None
    estimate: Number | None = None
    evidence_status: Literal[EvidenceStatus.AI_HYPOTHESIS]


class Proposal(Record):
    identifier: Text
    evidence_status: Literal[EvidenceStatus.UNVERIFIED_ASSUMPTION, EvidenceStatus.AI_HYPOTHESIS]


class ProposedAssumption(Proposal):
    statement: Text


class ProposedBounds(Proposal):
    variable: Text
    bounds: Bounds


class Draft(Record):
    summary: Text
    objectives: Annotated[Items[Text], Field(min_length=1)]
    missing: Items[Gap]
    models: Annotated[tuple[MathematicalModel, ...], Field(min_length=1, max_length=8)]
    constraints: Items[Text]
    assumptions: Items[ProposedAssumption]
    proposed_bounds: Items[ProposedBounds]
    questions: Items[Text]
    limitations: Items[Text]
    warnings: Items[Text]


class DiscoveryResult(Record):
    original: DiscoveryInput
    draft: Draft
    requests: Annotated[int, Field(ge=1, le=2)]

    @computed_field
    @property
    def review_required(self) -> str:
        return "All draft content is hypothetical. Review models, assumptions and bounds."

    @model_validator(mode="after")
    def validate_links(self) -> Self:
        d = self.draft
        quantities = (*self.original.facts, *d.missing)
        names = {v.identifier for v in quantities}
        seen = {v.identifier for v in self.original.facts}
        for group in ("missing", "assumptions", "models", "proposed_bounds"):
            for i, item in enumerate(getattr(d, group)):
                if item.identifier in seen:
                    raise InvalidOutput("reference", f"$.{group}[{i}].identifier", "duplicate_identifier")
                seen.add(item.identifier)
        metrics = set(names)
        for i, model in enumerate(d.models):
            if model.references() - names:
                raise InvalidOutput("reference", f"$.models[{i}].expression", "unknown_variable")
            if model.output_metric in metrics:
                code = "output_shadows_input" if model.output_metric in names else "duplicate_output"
                raise InvalidOutput("reference", f"$.models[{i}].output_metric", code)
            metrics.add(model.output_metric)
        for i, bound in enumerate(d.proposed_bounds):
            if bound.variable not in names:
                raise InvalidOutput("reference", f"$.proposed_bounds[{i}].variable", "unknown_variable")
        return self
