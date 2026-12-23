from decimal import Decimal, localcontext

import pytest
from pydantic import ValidationError

from domino.engine.semantics import CompilationError
from domino.schemas.approval import Reviews
from domino.schemas.search import Axis, SearchSpec
from domino.search.domain import assignment
from domino.search.engine import NO_FAILURE, replay, search
from domino.search.results import rank
from domino.search.strategies import explore, grid, random_points
from scripts.demo_adversarial_search import search_fixture


@pytest.fixture(scope="module")
def report():
    return search(*search_fixture())


def configure(**options):
    plan, anchor, original, reviews = search_fixture()
    data = original.model_dump()
    budget = options.pop("budget", {})
    data["budget"].update(budget)
    data.update(options)
    spec = SearchSpec.model_validate(data)
    reviews.decide(spec, "approved")
    return plan, anchor, spec, reviews


@pytest.mark.parametrize("field,value", [
    ("baseline", 1001), ("upper", 899), ("lower", 899.001), ("step", 0),
    ("step", -1), ("step", .000001), ("direction", "increase"), ("step", True),
    ("domain", "integer"), ("lower", float("nan")), ("upper", float("inf")),
    ("step", float("-inf")), ("direction", "fixed"), ("unit", ""),
])
def test_invalid_axis(field, value):
    data = search_fixture()[2].axes[0].model_dump()
    data[field] = value
    with pytest.raises(ValidationError):
        Axis.model_validate(data)


@pytest.mark.parametrize("field", ["lower", "upper", "step", "baseline", "unit", "domain"])
def test_no_invented_values(field):
    data = search_fixture()[2].axes[0].model_dump()
    del data[field]
    with pytest.raises(ValidationError):
        Axis.model_validate(data)


@pytest.mark.parametrize("field,value", [
    ("iterations", 20001), ("variables", 3), ("variables", 9), ("evaluations", 0),
    ("evaluations", 2049), ("refinement_depth", 25), ("retain", 129), ("grid_levels", 18),
    ("memory_points", 2049), ("timeout_ms", 0), ("timeout_ms", 120001),
])
def test_resource_caps(field, value):
    with pytest.raises(ValidationError):
        configure(budget={field: value})


@pytest.mark.parametrize("field,value", [("variable", "private"), ("unit", "USD"),
                                         ("baseline", 999), ("domain", "continuous")])
def test_mismatched_baseline(field, value):
    axes = list(search_fixture()[2].axes)
    i = 2 if field == "domain" else 0
    axes[i] = axes[i].model_copy(update={field: value, "direction": "both"})
    with pytest.raises(CompilationError):
        search(*configure(axes=tuple(axes)))


def test_forged_authorization():
    plan, anchor, spec, reviews = search_fixture()
    for key in ("human_approved", "authorization", "approved"):
        with pytest.raises(ValidationError):
            SearchSpec.model_validate(dict(spec.model_dump(), **{key: True}))
    with pytest.raises(CompilationError):
        search(plan, anchor, spec, Reviews(fixture_only=True))
    with pytest.raises(CompilationError):
        search(plan, anchor, spec, reviews.approval(spec))
    with pytest.raises(CompilationError):
        search(plan, anchor, spec.model_copy(update={"seed": 8}), reviews)
    with pytest.raises(CompilationError):
        search(*configure(plan_ref="unrelated"))
    with pytest.raises(CompilationError):
        search(*configure(scenario_ref="unrelated"))


@pytest.mark.parametrize("item", ["search", "anchor", "model", "plan", "rule", "constraint", "assumption"])
def test_revocation(item, monkeypatch):
    plan, anchor, spec, reviews = search_fixture()
    target = {"search": spec, "anchor": anchor, "model": plan.models[0].model, "plan": plan,
              "rule": plan.requirements[0], "constraint": spec.constraints[0].spec.model,
              "assumption": plan.assumptions[0]}[item]
    reviews.decide(target, "rejected")
    monkeypatch.setattr("domino.search.domain._execute", lambda _: pytest.fail("unauthorized"))
    with pytest.raises(CompilationError):
        search(plan, anchor, spec, reviews)


def test_config_changes_are_stale():
    plan, anchor, spec, reviews = search_fixture()
    for edited in (spec.model_copy(update={"budget": spec.budget.model_copy(update={"evaluations": 20})}),
                   spec.model_copy(update={"constraints": ()}),
                   spec.model_copy(update={"axes": spec.axes[:2]})):
        with pytest.raises(CompilationError):
            search(plan, anchor, edited, reviews)
    with pytest.raises(CompilationError):
        search(plan, anchor.model_copy(update={"source": "changed"}), spec, reviews)
    with pytest.raises(CompilationError):
        search(plan.model_copy(update={"constraints": ("changed",)}), anchor, spec, reviews)


@pytest.mark.parametrize("point", [(-1, 0, 0, 0), (1, 2001, 1, 0), (10, 0, 1, 1),
                                   (1, 0, 1.1, 0), (True, 1, 0, 0), (0,)])
def test_reject_outside_lattice(point, monkeypatch):
    monkeypatch.setattr("domino.search.domain._execute", lambda _: pytest.fail("outside domain"))
    with pytest.raises(CompilationError):
        replay(*search_fixture(), point)


def test_infeasible_candidate_never_runs(monkeypatch):
    from domino.search import domain
    called = []
    original = domain._execute

    def track(suite):
        values = {i.identifier: i.value for i in suite.inputs}
        assert values["aov"] * values["orders"] <= 17000000
        called.append(suite)
        return original(suite)

    monkeypatch.setattr(domain, "_execute", track)
    result = replay(*search_fixture(), (10000, 0, 6000, 0))
    assert result.infeasible == 1 and result.evaluated == len(called) == 1
    assert not result.retained


def test_infeasible_baseline():
    constraint = search_fixture()[2].constraints[0]
    with pytest.raises(CompilationError, match="infeasible_baseline"):
        search(*configure(constraints=(constraint.model_copy(update={"threshold": 1}),)))


def test_reproducibility_and_no_fabricated_reviews(report):
    plan, anchor, spec, reviews = search_fixture()
    raw = plan.model_dump_json(), anchor.model_dump_json()
    before = reviews._records.copy()
    with localcontext() as context:
        context.prec = 5
        assert search(plan, anchor, spec, reviews) == report
    assert before == reviews._records and raw == (plan.model_dump_json(), anchor.model_dump_json())
    assert report.authorization.fingerprint == reviews.fingerprint(spec)
    assert report.baseline.status == "PASS"
    assert report.config.evidence == "hypothetical_fixture"
    assert "search/" not in report.baseline.model_dump_json()


def test_strategies_and_counts(report):
    assert set(report.strategies) >= {"baseline", "single", "grid", "random", "corner",
                                      "compound", "refinement", "boundary", "transition"}
    assert report.evaluated == sum(report.counts.values()) == report.config.budget.evaluations
    assert report.iterations == report.evaluated + report.duplicates + report.infeasible
    assert report.duplicates and report.infeasible
    assert report.discovered == report.counts["FAIL"] == len(report.failure_index)
    assert len({p for p, _ in report.failure_index}) == report.discovered
    assert len(report.retained) == report.config.budget.retain
    assert report.verified_interactions and report.refined
    assert report.termination == "evaluation_budget"
    assert set(report.worst) == {"orders_limit", "contribution_limit", "delivery_expenditure_limit"}
    assert {s.variable for s in report.transitions} == {"orders", "aov", "delivery_cost"}


def test_seed_and_lazy_grid():
    first = list(random_points((12, 20), 42, 10))
    assert first == list(random_points((12, 20), 42, 10))
    assert first != list(random_points((12, 20), 43, 10))
    assert next(grid((1000000,) * 8, 17)) == (0,) * 8
    spec = search_fixture()[2]
    points = list(explore((1,), (2,), spec))
    assert all(len(p) == 1 and 0 <= p[0] <= 2 for _, p in points)


@pytest.mark.parametrize("key,reason", [("evaluations", "evaluation_budget"),
                                       ("iterations", "iteration_budget"),
                                       ("memory_points", "memory_limit")])
def test_small_budget(key, reason):
    report = search(*configure(budget={key: 1}))
    assert report.termination == reason and report.evaluated == 1
    assert report.conclusion == NO_FAILURE


def test_timeout(monkeypatch):
    clock = iter([0, 1000])
    monkeypatch.setattr("domino.search.engine.monotonic", lambda: next(clock))
    result = search(*search_fixture())
    assert result.termination == "timeout" and result.evaluated == 1


def test_fixed_zero_width():
    axis = search_fixture()[2].axes[-1]
    result = search(*configure(axes=(axis,), budget={"evaluations": 5}))
    assert result.evaluated == 1 and not result.discovered
    assert result.termination == "strategies_exhausted"
    assert result.conclusion == NO_FAILURE


def test_boundary_oracles(report):
    found = {(b.variable, b.requirement): (b.passing, b.failing) for b in report.transitions}
    assert found["aov", "contribution_limit"] == (Decimal("954.29"), Decimal("954.28"))
    for key in ("contribution_limit", "delivery_expenditure_limit"):
        assert found["delivery_cost", key] == (Decimal("71.42"), Decimal("71.43"))
    assert found["orders", "orders_limit"] == (15000, 15001)
    assert all(t.adjacent_ticks for t in report.transitions)
    assert Decimal("954.28") < (Decimal(2500000)/14000+60)/Decimal(".25") < Decimal("954.29")
    for value in (Decimal(1000000)/14000, Decimal(250)-Decimal(2500000)/14000):
        assert Decimal("71.42") < value < Decimal("71.43")


def test_compound_oracle():
    args = search_fixture()
    point = (7000, 500, 2000, 0)
    values = assignment(args[2], point)
    assert values["aov"] == 970 and values["delivery_cost"] == 65
    result = replay(*args, point)
    assert result.counts == {"PASS": 3, "FAIL": 1, "INVALID": 0, "INCOMPLETE": 0}
    witness, = result.retained
    assert witness.isolated_passes == ((7000, 0, 2000, 0), (10000, 500, 2000, 0))
    failure, = witness.observation.failed
    assert (failure.actual, failure.margin, failure.violation) == (2485000, -15000, 15000)
    assert failure.model_versions == ("1",)
    assert [c.absolute for c in witness.changes] == [30, 5]
    assert witness.changes[0].relative == Decimal("-0.03")


def test_replay_preserves_target_under_cap():
    point = (0, 2000, 0, 0)
    result = replay(*configure(budget={"retain": 1}), point)
    witness, = result.retained
    assert witness.observation.point == point
    assert not witness.isolated_passes
    assert witness.observation.failed[0].violation == 760000


def test_refined_and_interaction_reproduction(report):
    for sample in (report.refined, report.smallest_interaction, *report.worst.values()):
        witness = replay(*search_fixture(), sample.point).retained[0]
        assert witness.identifier == sample.identifier
        assert witness.distance == sample.distance
        assert witness.failed_requirements == tuple(sample.violations)
    assert report.smallest.distance == Decimal("0.1405")
    assert report.smallest_interaction.assignments["orders"] == 13334


@pytest.mark.parametrize("mode", ["severity", "fewest", "distance", "violations", "interaction"])
def test_ranking(report, mode):
    items = [*report.retained, replay(*search_fixture(), (2500, 2000, 6000, 0)).retained[0],
             replay(*search_fixture(), report.smallest.point).retained[0]]
    ordered = rank(items, mode, "delivery_expenditure_limit")
    assert ordered == rank(reversed(items), mode, "delivery_expenditure_limit")
    if mode in ("fewest", "distance"):
        assert len(ordered[0].changes) == 1
    if mode in ("severity", "violations"):
        assert len(ordered[0].failed_requirements) == 2
    if mode == "interaction":
        assert ordered[0].isolated_passes


@pytest.mark.parametrize("metric", ["orders", "contribution"])
def test_joint_output_cannot_shadow_plan(metric):
    data = search_fixture()[2].constraints[0].model_dump()
    data["spec"]["model"]["output_metric"] = metric
    args = configure(constraints=(data,))
    args[3].decide(args[2].constraints[0].spec.model, "approved")
    with pytest.raises(CompilationError, match="duplicate_identifier"):
        search(*args)


def test_refinement_removes_redundant_axis():
    from domino.search.engine import _Run

    run = _Run(*search_fixture())
    seed = (0, 2000, 2000, 0)
    run.visit(seed, "compound")
    run.refine()
    reset = run.seen[(10000, 2000, 2000, 0)]
    assert reset.parent == seed and reset.status.value == "FAIL"
    assert run.seen[(10000, 1143, 2000, 0)].status.value == "FAIL"
    assert run.seen[(10000, 1142, 2000, 0)].status.value == "PASS"
