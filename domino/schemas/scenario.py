"""Phase 3 proposals are separate from Phase 1 numerical fixture scenarios."""
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from .evidence import EvidenceStatus, Record, Text

type Category = Literal[
    "baseline", "direct_consequence", "indirect_consequence", "delayed_consequence",
    "compound_consequence", "boundary_condition", "behavioral_adaptation", "external_disruption",
]
type Direction = Literal["increase", "decrease"]
type Horizon = Literal["immediate", "short_term", "long_term"]
type Impact = Literal["low", "medium", "high"]
type Id = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,47}$")]
type Refs = Annotated[tuple[Text, ...], Field(max_length=32)]


class Limits(Record):
    scenarios: int = Field(default=12, ge=2, le=24)
    nodes: int = Field(default=20, ge=2, le=48)
    edges: int = Field(default=24, ge=1, le=64)
    depth: int = Field(default=6, ge=1, le=12)
    compounds: int = Field(default=3, ge=0, le=8)


class Link(Record):
    identifier: Id
    cause: Text
    effect: Text
    direction: Direction
    reasoning: Text
    assumption_key: Id
    assumption: Text
    delay: Literal["short_term", "long_term"] | None = None


class Relationship(Link):
    baseline_ref: Text
    evidence_status: Literal[EvidenceStatus.AI_HYPOTHESIS] = EvidenceStatus.AI_HYPOTHESIS


class Change(Record):
    variable: Text
    direction: Direction
    value: None = None


class Description(Record):
    identifier: Id
    description: Text
    category: Category
    trigger: Text
    horizon: Horizon
    uncertainty: Text
    impact: Impact
    objectives: Refs
    constraints: Refs
    evidence_refs: Refs
    gaps: Refs
    events: Refs
    feedback_limitations: Refs = ()


class Candidate(Description):
    links: Annotated[tuple[Link, ...], Field(min_length=1, max_length=64)]


class Interaction(Record):
    left: Id
    right: Id
    reasoning: Text


MAX_CANDIDATES = 23  # 24 scenarios including the local baseline


class Batch(Record):
    scenarios: Annotated[tuple[Candidate, ...], Field(min_length=1, max_length=MAX_CANDIDATES)]
    interactions: Annotated[tuple[Interaction, ...], Field(max_length=24)]


class ScenarioProposal(Description):
    baseline_ref: Text
    components: tuple[Id, ...] = ()
    links: tuple[Relationship, ...]
    changes: tuple[Change, ...]
    depth: Annotated[int, Field(ge=0, le=12)]
    evidence_status: Literal["ai_hypothesis", "hypothetical_fixture", "user_provided"]


    @model_validator(mode="after")
    def check_origin(self) -> Self:
        if self.category == "baseline":
            if (self.evidence_status == "ai_hypothesis" or self.identifier != "baseline"
                    or self.links or self.changes or self.depth or self.components):
                raise ValueError("invalid baseline")
        else:
            if (self.evidence_status != "ai_hypothesis" or not self.links
                    or not self.changes or not self.depth or self.identifier == "baseline"):
                raise ValueError("invalid hypothesis")
            if any(e.baseline_ref != self.baseline_ref for e in self.links):
                raise ValueError("inconsistent decision reference")
            if self.category == "compound_consequence":
                if len(self.components) != 2 or len(set(self.components)) != 2:
                    raise ValueError("expected distinct component ids")
            elif self.components:
                raise ValueError("unexpected component ids")
        return self


class ScenarioResult(Record):
    scenarios: Annotated[tuple[ScenarioProposal, ...], Field(min_length=2, max_length=24)]
    requests: Annotated[int, Field(ge=1, le=2)]
