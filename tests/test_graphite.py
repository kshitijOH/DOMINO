"""Graphite & Copper presentation checks using isolated, reviewed fixture records."""
from pathlib import Path
import tomllib
from xml.etree import ElementTree

import pytest

from domino.lab import charts
from domino.lab.design import ASSETS
from domino.lab.workspace import Lab, create
from domino.persistence import storage
from domino.persistence.history import History


@pytest.fixture(scope="module")
def comparison():
    from tempfile import TemporaryDirectory

    storage.location("probe")
    with TemporaryDirectory(dir=storage.DATA) as tmp, pytest.MonkeyPatch.context() as patch:
        patch.setattr(storage, "DATA", Path(tmp))
        with History(create(demo=True)) as store:
            lab = Lab.load(store)
            key, _ = lab.compare()
            yield lab.saved(key), store.history(lab.plan.identifier)


def test_palette_and_local_art():
    theme = tomllib.loads((Path(__file__).resolve().parents[1] / ".streamlit/config.toml").read_text())["theme"]
    assert theme["primaryColor"] == charts.COPPER == "#E57835"
    assert theme["backgroundColor"] == "#22272B"
    for asset in ASSETS.glob("*.svg"):
        for node in ElementTree.parse(asset).iter():
            assert not node.tag.endswith("script")
            assert all(v.startswith("#") for k, v in node.attrib.items() if k.endswith("href"))
    for name in ("lab.css", "chain.svg"):
        assert "prefers-reduced-motion" in (ASSETS / name).read_text()


@pytest.mark.parametrize("three", [True, False])
def test_selection_preserves_outcome_colors_and_points(comparison, three):
    report, _ = comparison
    axes = report.config.stress.axes
    envs = report.environments
    fig = charts.landscape(envs, axes[:2], report.requirements[0], three, axes, 0)
    assert {t.name: t.marker.color for t in fig.data} == {"PASS": "#4ADE80", "FAIL": "#F87171"}
    assert sorted(i for t in fig.data for i in t.customdata) == list(range(384))
    annotations = fig.layout.scene.annotations if three else fig.layout.annotations
    assert annotations[0].text == "#1" and annotations[0].bgcolor == charts.COPPER


def test_heat_selection_does_not_fill_blanks(comparison):
    report, _ = comparison
    spec = report.config.stress
    envs = report.environments
    args = charts.bins(envs, spec, *spec.axes[:2])
    selected = min(args[2])
    fig = charts.heat(envs, report.requirements[0], *args, selected)
    assert fig.layout.shapes[0].line.color == charts.COPPER
    for j, row in enumerate(fig.data[0].z):
        for i, value in enumerate(row):
            assert (value is None) == ((j, i) not in args[2])


def test_inspecting_version_does_not_mark_selected(comparison):
    report, versions = comparison
    fig = charts.timeline(versions, None, versions[-1])
    nodes = [t for t in fig.data if t.text]
    assert [n.marker.color for n in nodes].count(charts.COPPER) == 1
    assert not any("Selected" in n.text[0] for n in nodes)
    assert len(report.evaluated) == 6 and report.consumed == 2688
    assert report.original.counts["FAIL"] == 271
    best = min(report.evaluated, key=lambda alt: len(alt.remaining))
    assert (len(best.repaired), len(best.remaining), len(best.broken)) == (157, 114, 0)
