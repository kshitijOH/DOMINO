from hashlib import sha256
from typing import Literal

from .decision import Bounds
from .discovery import ProposedAssumption, ProposedBounds
from .evidence import Record, Text
from .execution import NumericalScenario, Plan, Requirement
from .model import MathematicalModel
from .search import SearchSpec
from .mutation import MutationSpec, Version
from .scenario import Relationship, ScenarioProposal

type Item = (MathematicalModel | ProposedAssumption | ProposedBounds | ScenarioProposal
             | Relationship | NumericalScenario | Plan | Requirement | SearchSpec | MutationSpec | Version)
type Action = Literal["approved", "rejected"]


class Review(Record):
    item_type: Text
    scope: Literal["fixture", "assignment"]
    identifier: Text
    fingerprint: Text
    action: Action


class Reviews:
    """One application-owned instance per assignment. Never load from provider JSON."""

    def __init__(self, *, fixture_only: bool = False):
        self._fixture_only = fixture_only
        self._baseline = None
        self._lookup = None
        self._records: dict[tuple[type, str], Review] = {}

    @property
    def fixture_only(self):
        return self._fixture_only

    @staticmethod
    def fingerprint(item: Item) -> str:
        return sha256(item.model_dump_json().encode()).hexdigest()

    def decide(self, item: Item, action: Action) -> Review:
        if self._lookup is not None:
            raise ValueError("record the action through the persistent store")
        record = Review(identifier=item.identifier, fingerprint=self.fingerprint(item),
                        action=action, item_type=type(item).__name__,
                        scope="fixture" if self.fixture_only else "assignment")
        if isinstance(item, Plan) and action == "approved":
            if self._baseline is not None and item.original != self._baseline:
                raise ValueError("changed baseline requires a fresh review registry")
            self._baseline = item.original
        self._records[type(item), item.identifier] = record
        return record

    def status(self, item: Item) -> Action | Literal["pending"]:
        record = self._current(item)
        if record and record.fingerprint == self.fingerprint(item):
            return record.action
        return "pending"

    def _current(self, item):
        if self._lookup is not None:
            return self._lookup(item)
        return self._records.get((type(item), item.identifier))

    def approval(self, item: Item) -> Review | None:
        record = self._current(item)
        if record and record.action == "approved" and record.fingerprint == self.fingerprint(item):
            return record
        return None

    def trusted_bounds(self, item: ProposedBounds) -> Bounds | None:
        return item.bounds if self.status(item) == "approved" else None
