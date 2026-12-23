"""Inert history records. None can be used as a review receipt."""
from typing import Annotated, Literal

from pydantic import Field, model_validator

from domino.mutation.results import Environment
from .discovery import Draft, Items
from .evidence import Record, Text


class Brief(Record):
    title: Text
    alternatives: Items[Text] = ()
    parent: Text | None = None
    classification: Literal["hypothetical", "user_input"] = "user_input"


class Proposals(Record):
    original_ref: Text
    draft: Draft
    requests: int = Field(ge=1, le=2)
    source: Literal["Gemini", "offline double"]


class SamplePage(Record):
    report: Text
    root: Text
    offset: int = Field(ge=0, lt=2048)
    rows: Annotated[tuple[Environment, ...], Field(min_length=1, max_length=32)]

    @model_validator(mode="after")
    def check_page(self):
        if self.offset % 32 or any(r.additional or r.counterexample for r in self.rows):
            raise ValueError("invalid standalone sample")
        return self


class Ledger(Record):
    report: Text
    root: Text
    pages: Annotated[tuple[Text, ...], Field(min_length=1, max_length=64)]


class ScenarioRun(Record):
    batch: Text
    proposals: Annotated[tuple[Text, ...], Field(min_length=2, max_length=24)]
    source: Literal["Gemini", "offline double"]
