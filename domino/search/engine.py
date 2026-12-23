"""Deterministic finite exploration. Every strategy goes through one evaluation ledger."""
from decimal import Decimal, localcontext
from time import monotonic

from domino.engine.semantics import CompilationError
from domino.schemas.execution import Status
from domino.schemas.search import SearchSpec, TICKS

from .domain import Infeasible, _evaluate, assignment, authorize
from .results import (Observation, Robustness, Transition, changed, distance, eligible,
                      rank_key, summarize, witness)
from .strategies import explore, move

NO_FAILURE = "No counterexample found within the evaluated search domain and budget."


class _Stop(Exception):
    pass


class _Run:
    def __init__(self, plan, anchor, spec, reviews):
        suite, self.spec, self.receipt = authorize(plan, anchor, spec, reviews)
        self.plan, self.anchor, self.reviews = suite.plan, suite.scenario, reviews
        self.budget = self.spec.budget
        self.base = tuple(a.lattice[2] for a in self.spec.axes)
        self.last = tuple(a.lattice[3] for a in self.spec.axes)
        self.seen = {}
        self.strategies = {}
        self.iterations = self.duplicates = self.evaluated = 0
        self.deadline = monotonic() + self.budget.timeout_ms / 1000
        if self.visit(self.base, "baseline") is None:
            raise CompilationError("infeasible_baseline")

    def check(self):
        if self.evaluated >= self.budget.evaluations:
            raise _Stop("evaluation_budget")
        if self.iterations >= self.budget.iterations:
            raise _Stop("iteration_budget")
        if len(self.seen) >= self.budget.memory_points:
            raise _Stop("memory_limit")
        if monotonic() >= self.deadline:
            raise _Stop("timeout")

    def visit(self, point, strategy, parent=None):
        if self.iterations:
            self.check()
        self.iterations += 1
        self.strategies[strategy] = None
        if point in self.seen:
            self.duplicates += 1
            return self.seen[point]
        try:
            report = _evaluate(self.plan, self.anchor, self.spec, self.reviews, point)
        except Infeasible:
            self.seen[point] = None
            return None
        self.evaluated += 1
        if point == self.base:
            self.baseline = report
        # A partial Phase 4 failure cannot establish a complete search witness.
        status = Status.INCOMPLETE if report.incomplete and not report.invalid else report.status
        obs = Observation(point=point, strategy=strategy, status=status,
                          tests=report.tests, parent=parent,
                          metrics=tuple((m.spec.model.output_metric, m.evaluation.value)
                                        for m in report.models))
        self.seen[point] = obs
        return obs

    def brackets(self):
        # Single-axis slices only. Never infer monotonicity or bridge a known invalid sample.
        slices = [[self.base] for _ in self.base]
        for point in self.seen:
            axes = changed(point, self.base)
            if len(axes) == 1:
                slices[axes[0]].append(point)
        for axis, points in enumerate(slices):
            points.sort()
            for left, right in zip(points, points[1:]):
                a, b = self.seen[left], self.seen[right]
                if not a or not b or any(o.status in (Status.INVALID, Status.INCOMPLETE)
                                         for o in (a, b)):
                    continue
                for j, (x, y) in enumerate(zip(a.tests, b.tests, strict=True)):
                    if {x.status, y.status} == {Status.PASS, Status.FAIL}:
                        good, bad = (left, right) if x.status == Status.PASS else (right, left)
                        yield axis, j, good, bad

    def narrow(self):
        for axis, j, good, bad in list(self.brackets()):
            for _ in range(self.budget.refinement_depth):
                if abs(good[axis] - bad[axis]) <= 1:
                    break
                point = move(good, axis, (good[axis] + bad[axis]) // 2)
                obs = self.visit(point, "transition", bad)
                if not obs or obs.status not in (Status.PASS, Status.FAIL):
                    break
                if obs.tests[j].status == Status.PASS:
                    good = point
                else:
                    bad = point

    def isolated(self, point):
        if self.baseline.status != Status.PASS:
            return ()
        axes = changed(point, self.base)
        if len(axes) < 2:
            return ()
        points = tuple(move(self.base, i, point[i]) for i in axes)
        if all((obs := self.seen.get(p)) and obs.status == Status.PASS for p in points):
            return points
        return ()

    def refine(self):
        depth = self.budget.refinement_depth
        if not depth:
            return
        failures = [p for p, o in self.seen.items() if o and eligible(o)
                    and len(changed(p, self.base)) >= 2]
        failures.sort(key=lambda p: (not self.isolated(p), distance(p, self.base, self.last), p))
        for seed in failures:
            if self.evaluated >= self.budget.evaluations * 3 // 4:
                break
            current = seed
            for i in changed(seed, self.base):
                reset = move(current, i, self.base[i])
                trial = self.visit(reset, "refinement", current)
                if not trial:
                    continue
                if eligible(trial):
                    current = reset
                    continue
                if trial.status != Status.PASS:
                    continue
                good = reset[i]
                for _ in range(depth):
                    if abs(good - current[i]) <= 1:
                        break
                    mid = (good + current[i]) // 2
                    candidate = move(current, i, mid)
                    obs = self.visit(candidate, "refinement", current)
                    if obs and eligible(obs):
                        current = candidate
                    elif obs and obs.status == Status.PASS:
                        good = mid
                    else:
                        break

    def explore(self):
        stream = explore(self.base, self.last, self.spec)
        for strategy, point in stream:
            self.visit(point, strategy)
            if strategy == "compound" and self.baseline.status == Status.PASS:
                for i in changed(point, self.base):
                    self.visit(move(self.base, i, point[i]), "isolation")
            if self.evaluated >= self.budget.evaluations // 2:
                break
        self.narrow()
        self.refine()
        for strategy, point in stream:
            self.visit(point, strategy)
        self.check()

    def finish(self, reason, requested=None):
        counts = {s.value: 0 for s in Status}
        failures = []
        for p, obs in self.seen.items():
            if obs is None:
                continue
            counts[obs.status.value] += 1
            if p != self.base and eligible(obs):
                failures.append(summarize(obs, self.receipt.fingerprint, self.base, self.last, self.spec))

        def order(s):
            return s.distance, len(changed(s.point, self.base)), s.point

        failures.sort(key=order)
        interactions = [s for s in failures if self.isolated(s.point)]
        refined = [s for s in failures if s.strategy in ("transition", "refinement")
                   and s.distance < distance(self.seen[s.point].parent, self.base, self.last)]
        worst = {}
        for summary in failures:
            for key, value in summary.violations.items():
                if key not in worst or value > worst[key].violations[key]:
                    worst[key] = summary

        def priority(s):
            return rank_key(self.spec.ranking, s.distance, len(changed(s.point, self.base)),
                            s.violations, self.isolated(s.point), s.point,
                            self.spec.selected_requirement)

        # A replay must keep the requested failure even if an isolation ranks higher.
        top = sorted(failures, key=lambda s: (s.point != requested, priority(s)))[:self.budget.retain]
        retained = tuple(witness(self.spec, self.receipt, self.baseline, self.seen[s.point],
                                 s, self.isolated(s.point), self.seen) for s in top)
        intervals = []
        omitted = 0
        for i, j, good, bad in self.brackets():
            if len(intervals) >= 128:
                omitted += 1
                continue
            name = self.spec.axes[i].variable
            intervals.append(Transition(
                variable=name, requirement=self.baseline.tests[j].requirement.identifier,
                passing=assignment(self.spec, good)[name], failing=assignment(self.spec, bad)[name],
                adjacent_ticks=abs(good[i] - bad[i]) == 1))
        conclusion = (f"{len(failures)} feasible failing perturbations observed."
                      if failures else NO_FAILURE)
        if eligible(self.seen[self.base]):
            conclusion = "Baseline failed. " + (conclusion if failures else "No additional failing perturbation observed.")
        return Robustness(
            config=self.spec, authorization=self.receipt, baseline=self.baseline,
            strategies=tuple(self.strategies), iterations=self.iterations, evaluated=self.evaluated,
            counts=counts, infeasible=len(self.seen) - self.evaluated, duplicates=self.duplicates,
            discovered=len(failures), retained=retained, smallest=failures[0] if failures else None,
            failure_index=tuple((s.point, s.strategy) for s in failures),
            worst=worst, verified_interactions=len(interactions),
            smallest_interaction=interactions[0] if interactions else None,
            refined=refined[0] if refined else None,
            transitions=tuple(intervals), transitions_omitted=omitted,
            sample_failure_fraction=Decimal(counts["FAIL"]) / self.evaluated,
            termination=reason, conclusion=conclusion,
            limitations=("Observed sample including baseline, not a real-world probability.",
                         "Feasibility covers declared constraints only. No causal inference.",
                         "Local intervals and smallest observed changes are not global guarantees."))


def search(plan, anchor, spec, reviews):
    return sample(plan, anchor, spec, reviews)[0]


def sample(plan, anchor, spec, reviews):
    """Keep the bounded ledger for paired comparisons without resampling."""
    with localcontext(TICKS):
        run = _Run(plan, anchor, spec, reviews)
        reason = "strategies_exhausted"
        try:
            run.explore()
        except _Stop as stop:
            reason = str(stop)
        return run.finish(reason), tuple(o for o in run.seen.values() if o)


def replay(plan, anchor, spec, reviews, point):
    """Fresh authorized run for one tick tuple, including its baseline and any isolated checks."""
    with localcontext(TICKS):
        if type(spec) is not SearchSpec or type(point) is not tuple:
            raise CompilationError("expected_tick_tuple")
        assignment(SearchSpec.model_validate(spec.model_dump()), point)
        run = _Run(plan, anchor, spec, reviews)
        try:
            if point != run.base:
                run.visit(point, "replay")
                if len(changed(point, run.base)) > 1:
                    for i in changed(point, run.base):
                        run.visit(move(run.base, i, point[i]), "isolation")
        except _Stop as stop:
            return run.finish(str(stop), point)
        return run.finish("replay_complete", point)
