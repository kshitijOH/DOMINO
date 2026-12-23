"""Bounded search traces. Phase 4 outcomes retain model versions and original units."""
from decimal import Decimal, localcontext
from hashlib import sha256

from domino.engine.runner import Outcome, Report
from domino.schemas.approval import Review
from domino.schemas.evidence import Record
from domino.schemas.execution import Status
from domino.schemas.search import Ranking, SearchSpec, Strategy, TICKS

from .domain import Point, assignment


class Change(Record):
    variable: str
    absolute: Decimal
    relative: Decimal | None


class Observation(Record):
    point: Point
    strategy: Strategy
    status: Status
    tests: tuple[Outcome, ...]
    metrics: tuple[tuple[str, Decimal | None], ...]
    parent: Point | None = None

    @property
    def failed(self):
        return tuple(t for t in self.tests if t.status == Status.FAIL)


class Witness(Record):
    identifier: str
    authorization_ref: str
    baseline_ref: str
    scenario_id: str
    evidence: str
    observation: Observation
    assignments: dict[str, Decimal | None]
    changes: tuple[Change, ...]
    distance: Decimal
    failed_requirements: tuple[str, ...]
    isolated_passes: tuple[Point, ...]
    isolated_actuals: tuple[dict[str, Decimal], ...]


class Transition(Record):
    variable: str
    requirement: str
    passing: Decimal
    failing: Decimal
    adjacent_ticks: bool


class Summary(Record):
    identifier: str
    point: Point
    distance: Decimal
    strategy: Strategy
    assignments: dict[str, Decimal]
    actuals: dict[str, Decimal]
    violations: dict[str, Decimal]


class Robustness(Record):
    config: SearchSpec
    authorization: Review
    baseline: Report
    strategies: tuple[str, ...]
    iterations: int
    evaluated: int
    counts: dict[str, int]
    infeasible: int
    duplicates: int
    discovered: int
    retained: tuple[Witness, ...]
    # Compact replay keys for failures outside the detailed retention window.
    failure_index: tuple[tuple[Point, Strategy], ...]
    smallest: Summary | None
    worst: dict[str, Summary]
    verified_interactions: int
    smallest_interaction: Summary | None
    refined: Summary | None
    transitions: tuple[Transition, ...]
    transitions_omitted: int
    sample_failure_fraction: Decimal
    termination: str
    conclusion: str
    limitations: tuple[str, ...]


def changed(point, base):
    return tuple(i for i, x in enumerate(point) if base[i] != x)


def distance(point, base, last):
    with localcontext(TICKS):
        return sum((Decimal(abs(x-y)) / n for x, y, n in zip(point, base, last) if n), Decimal(0))


def eligible(obs):
    return obs.status == Status.FAIL and all(t.status in (Status.PASS, Status.FAIL) for t in obs.tests)


def rank_key(mode: Ranking, distance, count, failures, interaction, point, selected=None):
    if mode == "severity":
        if not selected:
            raise ValueError("select one requirement")
        primary = failures.get(selected, Decimal(-1)).copy_negate()
    elif mode == "fewest":
        primary = count
    elif mode == "violations":
        primary = -len(failures)
    elif mode == "interaction":
        primary = int(not interaction)
    elif mode == "distance":
        primary = distance
    else:
        raise ValueError("unknown mode")
    return primary, distance, count, point


def rank(witnesses, mode: Ranking, selected=None):
    def key(w):
        return rank_key(mode, w.distance, len(w.changes),
                        {t.requirement.identifier: t.violation for t in w.observation.failed},
                        w.isolated_passes, w.observation.point, selected)
    return sorted(witnesses, key=key)


def summarize(observation, fingerprint, base, last, spec):
    identifier = sha256(f"{fingerprint}:{observation.point}".encode()).hexdigest()
    return Summary(identifier=identifier, point=observation.point, strategy=observation.strategy,
                   distance=distance(observation.point, base, last),
                   assignments=assignment(spec, observation.point),
                   actuals={t.requirement.identifier: t.actual for t in observation.tests},
                   violations={t.requirement.identifier: t.violation for t in observation.failed})


def witness(spec, authorization, baseline, obs, summary, isolates, ledger):
    values = {v.identifier: v.value for v in baseline.inputs}
    changes = []
    with localcontext(TICKS):
        for key, value in assignment(spec, obs.point).items():
            start = values[key]
            if start != value:
                changes.append(Change(variable=key, absolute=abs(value-start),
                                      relative=(value-start)/abs(start) if start else None))
                values[key] = value
    return Witness(identifier=summary.identifier, authorization_ref=authorization.fingerprint,
                   baseline_ref=baseline.baseline_ref, scenario_id=baseline.scenario_id,
                   evidence="hypothetical_fixture" if spec.evidence == "hypothetical_fixture"
                   else "hypothetical_search", observation=obs, assignments=values,
                   changes=tuple(changes), distance=summary.distance,
                   failed_requirements=tuple(summary.violations), isolated_passes=isolates,
                   isolated_actuals=tuple({t.requirement.identifier: t.actual for t in ledger[p].tests}
                                          for p in isolates))
