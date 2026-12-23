"""Paired observations retain their position in the common stress ledger."""
from decimal import Decimal, localcontext
from hashlib import sha256

from pydantic import model_validator

from domino.engine.runner import REPORTING, compare
from domino.schemas.approval import Review, Reviews
from domino.schemas.evidence import Record
from domino.schemas.execution import Requirement, Status
from domino.schemas.mutation import Mutation, MutationSpec
from domino.search.domain import Point, assignment
from domino.search.engine import NO_FAILURE
from domino.search.results import distance


class Result(Record):
    status: Status
    actual: Decimal | None
    margin: Decimal | None
    violation: Decimal | None
    error: str | None


class Row(Record):
    status: Status
    tests: dict[str, Result]


def validate_row(record, rules):
    if record.tests.keys() != rules.keys():
        raise ValueError("missing requirement result")
    for key, test in record.tests.items():
        rule = rules[key]
        if test.status in (Status.INVALID, Status.INCOMPLETE):
            if not test.error or any(v is not None for v in (test.actual, test.margin, test.violation)):
                raise ValueError("inconsistent error")
        elif (test.actual is None or test.error or compare(
                test.actual, rule.operator, rule.threshold, rule.unit) != (
                test.status, test.actual, test.margin, test.violation)):
            raise ValueError("inconsistent threshold comparison")
    expected = next(s for s in (Status.INVALID, Status.INCOMPLETE, Status.FAIL, Status.PASS)
                    if any(t.status == s for t in record.tests.values()))
    if expected != record.status:
        raise ValueError("inconsistent assignment status")


def row(results):
    tests = {t.requirement.identifier: Result(status=t.status, actual=t.actual, margin=t.margin,
             violation=t.violation, error=t.error.code if t.error else None) for t in results}
    status = next(s for s in (Status.INVALID, Status.INCOMPLETE, Status.FAIL, Status.PASS)
                  if any(t.status == s for t in tests.values()))
    return Row(status=status, tests=tests)


class Environment(Record):
    ticks: Point
    inputs: dict[str, Decimal]
    additional: bool
    counterexample: str | None
    original: Row


class Summary(Record):
    counts: dict[str, int]
    worst: dict[str, Decimal]
    minimum_margin: dict[str, Decimal]


def summary(rows):
    worst, margins = {}, {}
    counts = {s.value: 0 for s in Status}
    for r in rows:
        counts[r.status.value] += 1
        for key, result in r.tests.items():
            if result.margin is not None:
                worst[key] = max(worst.get(key, Decimal(0)), result.violation)
                margins[key] = min(margins.get(key, result.margin), result.margin)
    return Summary(counts=counts, worst=worst, minimum_margin=margins)


class Alternative(Record):
    mutation: Mutation
    cost: Decimal | None
    rows: tuple[Row, ...]
    summary: Summary
    repaired: tuple[int, ...]
    broken: tuple[int, ...]
    remaining: tuple[int, ...]
    regressions: dict[str, tuple[int, ...]]
    margin_changes: dict[str, Decimal]
    conclusion: str
    incomplete: bool


class Comparison(Record):
    decision: str
    config: MutationSpec
    authorization: Review
    requirements: tuple[Requirement, ...]
    fixed_inputs: dict[str, Decimal | None]
    generated: int
    baseline_evaluations: int
    environments: tuple[Environment, ...]
    original: Summary
    evaluated: tuple[Alternative, ...]
    rejected: tuple[Mutation, ...]
    exclusions: dict[str, dict[str, tuple[int, ...]]]
    ranked: tuple[str, ...]
    nondominated: tuple[str, ...]
    dominated: tuple[str, ...]
    insufficient: tuple[str, ...]
    consumed: int
    termination: str
    search_stops: tuple[str, ...]

    @model_validator(mode="after")
    def check_ledger(self):
        cfg = self.config
        count = len(self.environments)
        auth = Reviews.fingerprint(cfg)
        if (self.authorization.fingerprint != auth or self.authorization.action != "approved"
                or self.exclusions.keys() != {m.identifier for m in self.rejected}
                or not count or len({e.ticks for e in self.environments}) != count
                or self.generated != len(self.evaluated) + len(self.rejected)
                or self.generated > cfg.candidates or self.baseline_evaluations < count
                or self.consumed != self.baseline_evaluations + count * len(self.evaluated)
                or self.consumed > cfg.evaluations):
            raise ValueError("invalid comparison ledger")
        rules = {r.identifier: r for r in self.requirements}
        if not rules or len(rules) != len(self.requirements):
            raise ValueError("invalid requirement list")
        for env in self.environments:
            validate_row(env.original, rules)
            if (env.inputs != assignment(cfg.stress, env.ticks)
                    or env.additional and not cfg.additional):
                raise ValueError("invalid environmental record")
        if self.original != summary(e.original for e in self.environments):
            raise ValueError("inconsistent baseline")
        with localcontext(REPORTING):
            seen = set()
            for mutation in (*self.rejected, *(a.mutation for a in self.evaluated)):
                validate_change(mutation, cfg, self.decision, auth)
                if mutation.identifier in seen:
                    raise ValueError("duplicate proposal")
                seen.add(mutation.identifier)
            for alt in self.evaluated:
                for item in alt.rows:
                    validate_row(item, rules)
                if (len(alt.rows) != count
                        or (alt.cost is None) != (cfg.cost is None)
                        or assess(alt.mutation, alt.cost, self.environments, self.original, alt.rows) != alt):
                    raise ValueError("inconsistent comparison")
            if any(getattr(self, k) != v for k, v in rankings(cfg, self.evaluated).items()):
                raise ValueError("inconsistent ranking")
        return self


def validate_change(item, cfg, decision, auth):
    if (item.parent != cfg.version or item.decision != decision or item.authorization != auth
            or item.evidence != cfg.evidence or not item.changes
            or not item.changes.keys() <= {a.variable for a in cfg.controls}):
        raise ValueError("invalid mutation provenance")
    point, baseline, last = [], [], []
    for axis in cfg.controls:
        low, step, start, end = axis.lattice
        value = low + step * start
        tick = start
        if axis.variable in item.changes:
            before, after = item.changes[axis.variable]
            if (before != value or before == after or not low <= after <= low + step * end
                    or (after - low) % step):
                raise ValueError("invalid mutation value")
            tick = int((after - low) / step)
            if axis.policies and tick not in axis.policies.values():
                raise ValueError("invalid policy alternative")
        point.append(tick)
        baseline.append(start)
        last.append(end)
    key = sha256(f"{auth}:{tuple(point)}".encode()).hexdigest()
    if key != item.identifier or item.distance != distance(point, baseline, last):
        raise ValueError("invalid mutation identity")


def assess(candidate, cost, envs, original, rows):
    pairs = [(e.original.status, r.status) for e, r in zip(envs, rows, strict=True)]
    stats = summary(rows)
    def indices(before, after):
        return tuple(i for i, pair in enumerate(pairs) if pair == (before, after))

    gaps = any(s in (Status.INVALID, Status.INCOMPLETE) for pair in pairs for s in pair)
    regressions = {key: tuple(i for i, r in enumerate(rows)
                             if r.tests[key].status == Status.FAIL and
                             envs[i].original.tests[key].status == Status.PASS)
                   for key in rows[0].tests}
    changes = {k: v - original.minimum_margin[k] for k, v in stats.minimum_margin.items()
               if k in original.minimum_margin}
    return Alternative(mutation=candidate, cost=cost, rows=tuple(rows), summary=stats,
                       repaired=indices(Status.FAIL, Status.PASS),
                       broken=indices(Status.PASS, Status.FAIL),
                       remaining=indices(Status.FAIL, Status.FAIL), regressions=regressions,
                       margin_changes=changes, incomplete=gaps,
                       conclusion="Insufficient information" if gaps else
                       "Observed failures" if stats.counts["FAIL"] else NO_FAILURE)


def rankings(spec, alternatives):
    scores, insufficient = {}, []
    for item in alternatives:
        key = item.mutation.identifier
        if item.incomplete or (spec.ranking == "cost" and item.cost is None):
            insufficient.append(key)
            continue
        score = dict(failures=item.summary.counts["FAIL"], repairs=-len(item.repaired),
                     regressions=len(item.broken), change=item.mutation.distance)
        if spec.cost:
            score["cost"] = item.cost
        if spec.requirement:
            score["margin"] = -item.margin_changes[spec.requirement]
        scores[key] = score

    def dominates(a, b):
        return all(a[k] <= b[k] for k in a) and any(a[k] < b[k] for k in a)

    dominated = tuple(sorted(k for k, v in scores.items()
                             if any(dominates(other, v) for other in scores.values())))
    front = tuple(sorted(set(scores) - set(dominated)))
    order = sorted(scores, key=lambda k: (k in dominated if spec.ranking == "pareto"
                                          else scores[k][spec.ranking], k))
    return dict(ranked=tuple(order), nondominated=front, dominated=dominated,
                insufficient=tuple(insufficient))
