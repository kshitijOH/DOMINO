from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts import evaluate_release as study


@pytest.mark.parametrize("base,end", [((0,), (0,)), ((2,0,4), (5,3,4))])
def test_slices_cover_each_nonbaseline_tick_once(base, end):
    points = list(study.slices(base, end))
    assert len(points) == len(set(points)) == sum(end)
    assert all(sum(a != b for a,b in zip(p, base)) == 1 for p in points)
    for i, limit in enumerate(end):
        assert {p[i] for p in [base, *points]} == set(range(limit+1))


def test_unknown_fixture_never_reviewed():
    with pytest.raises(KeyError):
        study.workspace("other")


def test_oracle_rejects_infeasible_hours():
    with pytest.raises(ValueError, match="infeasible"):
        study.oracle("workshop", dict(crew_hours=9, relief_hours=4, workload=10))


def test_independent_interaction_arithmetic():
    inputs = dict(orders=14000, delivery_cost=65, aov=970,
                  margin=Decimal("0.25"), subsidy_fraction=1)
    actual, threshold, sign = study.oracle("delivery", inputs)["contribution_limit"]
    assert actual == 2485000 and sign*(actual-threshold) == -15000


@pytest.mark.parametrize("case,n,failed,isolated,interactions,paired", [
    ("delivery",384,271,384,18,2688),
    ("inventory",96,68,35,0,384),
    ("workshop",9,6,9,0,180),
])
def test_paired_study(case,n,failed,isolated,interactions,paired):
    with study.isolated() as tmp, patch.object(study.storage, "DATA", Path(tmp)):
        data, times = study.evaluate(case)
    assert data["search"]["evaluated"] == n
    assert data["search"]["counterexamples"] == failed
    assert data["search"]["interactions"] == interactions
    assert data["oat"]["interactions"] == 0
    assert {x["evaluated"] for x in data["matched"].values()} == {isolated}
    assert data["paired"]["consumed"] == paired
    assert all(x >= 0 for x in times.values())
    if case == "workshop":
        assert data["matched"]["oat"] == data["matched"]["search"]
