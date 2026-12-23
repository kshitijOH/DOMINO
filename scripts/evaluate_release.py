"""Offline release study. Only the three pinned hypothetical fixtures may run."""
import hashlib
import json
import os
import platform
import statistics
import subprocess
import sys
import tracemalloc
from collections import Counter, deque
from decimal import Decimal as D, ROUND_HALF_EVEN, localcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

from domino.engine.compiler import compile_tests
from domino.engine.runner import run
from domino.lab.configuration import INVENTORY, expression
from domino.lab.workspace import Lab, create
from domino.mutation.engine import experiment
from domino.mutation.results import row
from domino.persistence import storage
from domino.persistence.history import History
from domino.schemas.search import TICKS
from domino.search.domain import assignment
from domino.search.engine import _Run, _Stop, sample
from domino.search.strategies import move

ROOT = INVENTORY.parents[1]
PINS = {
    "inventory": "1448caf0dc49006b5996b3b1035b82cd9093cc0dbb3f083333b7a1528744af07",
    "workshop": "d5bd59eec45b2c7c348d685c08312538abec90b48dede44cbb83441009a99de4",
}
CASES = ("delivery", *PINS)


def check(condition, message):
    if not condition:
        raise ValueError(message)


def workspace(case):
    if case == "delivery":
        return create(demo=True)  # Existing digest-pinned subsidy fixture.
    pin = PINS[case]
    document = INVENTORY.with_name(case + "_lab.json").read_bytes()
    check(hashlib.sha256(document).hexdigest() == pin, "fixture changed")
    name = create(document=document)
    with History(name) as db:
        lab = Lab.load(db)
        check(lab.brief.classification == "hypothetical", "fixture only")
        for item in lab.items:
            db.decide(lab.root, item, "approved", "release-fixture-only")
    return name


def slices(base, last):
    """Endpoints first, then breadth-first integer bisection, independent of results."""
    queue = deque()
    for i, (b, end) in enumerate(zip(base, last, strict=True)):
        for target in (0, end):
            if b != target:
                yield move(base, i, target)
                queue.append((i, min(b, target), max(b, target)))
    while queue:
        i, lo, hi = queue.popleft()
        if hi - lo > 1:
            mid = (lo + hi) // 2
            yield move(base, i, mid)
            queue.extend(((i, lo, mid), (i, mid, hi)))


def sensitivity(args):
    # Reuse the engine's authorized visit path, including infeasibility and budget checks.
    with localcontext(TICKS):
        ledger = _Run(*args)
        reason = "slices_exhausted"
        try:
            for point in slices(ledger.base, ledger.last):
                ledger.visit(point, "single")
        except _Stop as exc:
            reason = str(exc)
        return ledger.finish(reason), tuple(x for x in ledger.seen.values() if x)


def oracle(case, x):
    """Independent closed forms for these fixtures only. Signed slack is positive inside."""
    if case == "delivery":
        carrier = x["orders"] * x["delivery_cost"]
        expense = carrier * x["subsidy_fraction"]
        gross = x["orders"] * x["margin"] * x["aov"]
        check(x["orders"] * x["aov"] <= 17000000, "infeasible revenue")
        return {"contribution_limit": (gross - expense, 2500000, 1),
                "delivery_expenditure_limit": (expense, 1000000, -1),
                "orders_limit": (x["orders"], 15000, -1)}
    if case == "inventory":
        return {"stock": (x["pack"] * x["policy_code"] - x["demand"], 0, 1),
                "budget": (x["price"] * x["policy_code"], 4000, -1)}
    check(case == "workshop", "unknown oracle")
    hours = x["crew_hours"] + x["relief_hours"]
    check(hours <= 12, "infeasible staffing")
    pay = sum(x[k+"_rate"] * x[k+"_hours"] for k in ("crew", "relief"))
    return {"coverage_limit": (hours - x["workload"], 0, 1),
            "payroll_limit": (pay, 1100, -1)}


def verify_row(case, inputs, result):
    expected = oracle(case, inputs)
    check(result.tests.keys() == expected.keys(), "requirement mismatch")
    passed = True
    for key, (value, limit, sign) in expected.items():
        value = value.quantize(D(".01"), rounding=ROUND_HALF_EVEN)
        margin = (value - limit) * sign
        actual = result.tests[key]
        check((actual.actual, actual.margin, actual.violation, actual.status) ==
              (value, margin, max(0, -margin), "PASS" if margin >= 0 else "FAIL"), key)
        passed &= margin >= 0
    check(result.status == ("PASS" if passed else "FAIL"), "aggregate status")
    return passed


def compact(rows):
    violations = Counter(t.requirement.identifier for o in rows for t in o.tests if t.status == "FAIL")
    return dict(evaluated=len(rows), counts=dict(Counter(o.status.value for o in rows)),
                failed_tests=sum(violations.values()), violations=dict(violations))


def summary(report, observations):
    check(report.termination != "timeout", "timed out")
    return dict(**compact(observations), attempts=report.iterations, infeasible=report.infeasible,
                duplicates=report.duplicates, termination=report.termination, counts_all=report.counts,
                interactions=report.verified_interactions, counterexamples=report.discovered,
                worst={k:v.violations[k] for k,v in report.worst.items()},
                boundaries=[t.model_dump(mode="json") for t in report.transitions],
                strategies=report.strategies)


def verify_search(case, facts, result, rows):
    spec = result.config
    by_point = {o.point: o for o in rows}
    check(len(by_point) == result.evaluated == len(rows), "duplicate evaluation")
    base = tuple(a.lattice[2] for a in spec.axes)
    check(rows[0].point == base and rows[0].status == "PASS", "unexpected baseline")
    interactions = []
    for point, obs in by_point.items():
        passed = verify_row(case, facts | assignment(spec, point), row(obs.tests))
        isolated = [move(base, i, t) for i,t in enumerate(point) if t != base[i]]
        if not passed and len(isolated) > 1 and all(
                p in by_point and by_point[p].status == "PASS" for p in isolated):
            interactions.append(point)
    check(len(interactions) == result.verified_interactions, "interaction mismatch")
    for transition in result.transitions:
        i = next(i for i,a in enumerate(spec.axes) if a.variable == transition.variable)
        lo, step, _, _ = spec.axes[i].lattice
        for value, expected in ((transition.passing, "PASS"), (transition.failing, "FAIL")):
            ticks = (value - lo) / step
            check(ticks == int(ticks), "off lattice")
            obs = by_point[move(base, i, int(ticks))]
            check(row(obs.tests).tests[transition.requirement].status == expected, "boundary")
        check(transition.adjacent_ticks == (abs(transition.passing-transition.failing) == step),
              "incorrect adjacency")
    return by_point


def alternatives(case, facts, result, lookup):
    envs = result.environments
    check(len(envs) == len(lookup) and result.consumed ==
          len(envs)*(1+len(result.evaluated)) <= result.config.evaluations, "unpaired budget")
    check({e.ticks: e.original for e in envs} == {p:row(o.tests) for p,o in lookup.items()},
          "different shared samples")
    options = {}
    for alt in result.evaluated:
        changes = {k:v[1] for k,v in alt.mutation.changes.items()}
        repaired, remaining, broken = [], [], []
        for i,(env, observed) in enumerate(zip(envs, alt.rows, strict=True)):
            check(env.inputs == assignment(result.config.stress, env.ticks), "unpaired input")
            passed = verify_row(case, facts | env.inputs | changes, observed)
            if env.original.status == "FAIL":
                (repaired if passed else remaining).append(i)
            elif not passed:
                broken.append(i)
        check(tuple(map(tuple,(repaired,remaining,broken))) ==
              (alt.repaired,alt.remaining,alt.broken), "paired outcomes")
        options[alt.mutation.identifier] = dict(changes=changes, repaired=len(repaired),
            remaining=len(remaining), introduced=len(broken), worst=alt.summary.worst,
            counts=alt.summary.counts, cost=alt.cost)
    return [options[k] for k in result.ranked]


def measure(metrics, label, fn, trace):
    if trace:
        tracemalloc.start()
    start = perf_counter_ns()
    try:
        return fn()
    finally:
        metrics[label] = tracemalloc.get_traced_memory()[1] if trace else (perf_counter_ns()-start)/1e6
        if trace:
            tracemalloc.stop()


def evaluate(case, trace=False):
    metrics = {}
    def timed(label, fn):
        return measure(metrics, label, fn, trace)

    name = workspace(case)
    with History(name) as db:
        lab = Lab.load(db)
        p, anchor, spec, reviews = lab.plan, lab.anchor, lab.stress, lab.reviews
        facts = {x.identifier:D(str(x.value)) for x in p.original.facts}
        args = p, anchor, spec, reviews
        suite = compile_tests(p, anchor, reviews)
        baseline = timed("execute", lambda: run(suite, reviews))
        verify_row(case, facts, row(baseline.tests))
        oat, singles = timed("oat", lambda: sensitivity(args))
        stress, observations = timed("search", lambda: sample(*args))
        comparison, repeated = timed("paired", lambda: experiment(p, anchor, lab.config, reviews))
        check(repeated == stress and baseline.tests == stress.baseline.tests, "reproduction")
        verify_search(case, facts, oat, singles)
        lookup = verify_search(case, facts, stress, observations)
        options = alternatives(case, facts, comparison, lookup)
        key, _ = timed("archive", lambda: db.archive(comparison, stress))

    def reopen():
        with History(name) as db:
            lab = Lab.load(db)
            check(lab.saved(key) == comparison and not db.selected(p.identifier), "history")
    timed("reopen", reopen)
    with History(name) as db:
        lab = Lab.load(db)
        point = stress.smallest.point
        replay = timed("replay", lambda: lab.replay(point))
        check(row(replay.retained[0].observation.tests) == row(lookup[point].tests), "replay")
    witness = stress.smallest_interaction
    n = min(len(singles), len(observations))
    return dict(objectives=p.objectives, facts=facts,
        models={m.model.output_metric:expression(m.model.expression) for m in p.models},
        requirements={r.identifier:[r.target_metric,r.operator,r.threshold,r.unit] for r in p.requirements},
        specification=lab.config.model_dump(mode="json"), baseline=row(baseline.tests).model_dump(mode="json"),
        oat=summary(oat,singles), search=summary(stress,observations),
        matched=dict(oat=compact(singles[:n]), search=compact(observations[:n])),
        interaction=witness.model_dump(mode="json") if witness else None,
        replay=stress.smallest.model_dump(mode="json"), replay_evaluations=replay.evaluated,
        paired=dict(consumed=comparison.consumed, generated=comparison.generated,
                    rejected=len(comparison.rejected), termination=comparison.termination,
                    ranked=options), limitations=lab.config.limitations), metrics


def isolated():
    storage.location("probe")
    return TemporaryDirectory(dir=storage.DATA)


def distribution(values):
    return dict(median=statistics.median(values), minimum=min(values), maximum=max(values),
                samples=values)


def cold():
    with isolated() as tmp, patch.object(storage, "DATA", Path(tmp)):
        with History(workspace("inventory")) as db:
            lab = Lab.load(db)
            check(lab.saved(lab.baseline()).status == "PASS", "cold baseline")


def main():
    check(not tracemalloc.is_tracing(), "start without global tracing")
    cold_times = []
    for _ in range(3):
        start = perf_counter_ns()
        subprocess.run([sys.executable, "-m", "scripts.evaluate_release", "--cold"],
                       cwd=ROOT, check=True)
        cold_times.append((perf_counter_ns()-start)/1e6)
    system = dict(python=platform.python_version(), system=platform.system(),
                  release=platform.release(), macOS=platform.mac_ver()[0],
                  architecture=platform.machine(), logical_cpus=os.cpu_count())
    bench = dict(system=system, cold_inventory_ms=distribution(cold_times),
                 milliseconds={}, peak_python_bytes={})
    cases = {}
    with isolated() as tmp, patch.object(storage, "DATA", Path(tmp)):
        for case in CASES:
            reference, _ = evaluate(case)
            cases[case] = reference
            for trace, group in [(False,"milliseconds"), (True,"peak_python_bytes")]:
                runs = []
                for _ in range(3):
                    result, metrics = evaluate(case, trace)
                    check(reference == result, "non-repeatable release result")
                    runs.append(metrics)
                bench[group][case] = {k:distribution([r[k] for r in runs]) for k in runs[0]}
            print(case, reference["search"]["counts_all"], reference["paired"]["consumed"])
    for path, content in [(ROOT/"docs/evaluation.json", dict(hypothetical=True, cases=cases)),
                          (storage.DATA/"release_benchmark.json", bench)]:
        check(not path.is_symlink(), "unsafe output")
        with TemporaryDirectory(dir=path.parent) as tmp:
            output = Path(tmp)/path.name
            output.write_text(json.dumps(content, sort_keys=True, indent=2, default=str,
                                         allow_nan=False)+"\n", encoding="utf-8")
            output.replace(path)
    print("Checked arithmetic, shared assignments, replay, reopening and repeatability.")


if __name__ == "__main__":
    if sys.argv[1:] == ["--cold"]:
        cold()
    else:
        main()
