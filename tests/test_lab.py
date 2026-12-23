from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from streamlit.testing.v1 import AppTest

from domino.engine.semantics import CompilationError
from domino.lab import charts, workspace
from domino.lab.design import PAGES
from domino.lab.pages import VIEWS
from domino.persistence import storage
from domino.persistence.history import History
from scripts.demo_mutations import mutation_fixture


@pytest.fixture
def private(monkeypatch):
    storage.location("probe")
    with TemporaryDirectory(dir=storage.DATA) as path:
        monkeypatch.setattr(storage, "DATA", Path(path))
        yield


@pytest.fixture(scope="module")
def recorded():
    storage.location("probe")
    with TemporaryDirectory(dir=storage.DATA) as path, pytest.MonkeyPatch.context() as patch:
        patch.setattr(storage, "DATA", Path(path))
        name = workspace.create(demo=True)
        with History(name) as store:
            lab = workspace.Lab.load(store)
            key, _ = lab.compare()
            report = lab.saved(key)
        with History(name) as store:
            lab = workspace.Lab.load(store)
            assert lab.saved(key) == report
            yield lab, report


def test_non_fixture_import_is_pending(private):
    p = mutation_fixture()[0]
    with pytest.raises(ValueError):
        workspace.create(plan_json=p.model_dump_json())
    custom = p.model_copy(update=dict(origin="user_provided",
        requirements=tuple(r.model_copy(update=dict(origin="user_provided")) for r in p.requirements)))
    name = workspace.create(plan_json=custom.model_dump_json())
    with History(name) as store:
        lab = workspace.Lab.load(store)
        assert all(lab.reviews.status(item) == "pending" for item in lab.items)
        with pytest.raises(CompilationError):
            lab.baseline()


def test_registry_and_history(recorded):
    lab, report = recorded
    assert list(VIEWS) == [name for pages in PAGES.values() for name, _ in pages]
    assert len(VIEWS) == 10
    versions = lab.store.history(lab.plan.identifier)
    assert len(versions) == len(report.evaluated) + 1 == 7
    assert not lab.store.selected(report.decision)
    assert all(lab.store.reviews(v.identifier).status(v) == "pending" for v in versions[1:])
    fig = charts.timeline(versions, None, versions[0])
    assert sum(t.mode == "lines" for t in fig.data) == len(versions) - 1
    assert list(charts.battle(report, report.evaluated[0]).data[0].y) == list(report.original.counts.values())


@pytest.mark.parametrize("three", [True, False])
def test_graph_is_backend_dag(three):
    for p in workspace.hypotheses():
        if not p.links:
            continue
        assert max(charts.depths(p).values()) == p.depth
        states = {e.identifier: "pending" for e in p.links}
        fig = charts.causal(p, states, "decision", three)
        edges = [t for t in fig.data if getattr(t, "mode", "") == "lines"]
        assert len(edges) == len(p.links)
        assert all(t.line.color == charts.AMBER for t in edges)
        assert sum(t.type == "cone" for t in fig.data) == (len(edges) if three else 0)


@pytest.mark.parametrize("metric", range(3))
def test_observations_and_bins(recorded, metric):
    lab, report = recorded
    spec = lab.config.stress
    x, y = spec.axes[:2]
    rule = report.requirements[metric]
    envs = report.environments
    fig = charts.landscape(envs, (x,y), rule)
    assert sum(len(t.x) for t in fig.data) == len(envs) == 384
    assert all(t.type == "scatter3d" for t in fig.data)
    for trace in fig.data:
        for i, a, b, z in zip(trace.customdata, trace.x, trace.y, trace.z, strict=True):
            env = envs[i]
            t = env.original.tests[rule.identifier]
            assert a == float(env.inputs[x.variable]) and b == float(env.inputs[y.variable])
            assert z == float(t.margin) and trace.name == t.status
    xs, ys, cells = charts.bins(envs, spec, x, y)
    assert sorted(i for c in cells.values() for i in c) == list(range(len(envs)))
    matrix = charts.heat(envs, rule, xs, ys, cells).data[0].z
    assert any(v is None for line in matrix for v in line)
    for (j, i), indices in cells.items():
        failed = sum(envs[k].original.tests[rule.identifier].status == "FAIL" for k in indices)
        assert matrix[j][i] == failed / len(indices)


def test_reviewed_draft_and_revocation(private):
    name = workspace.create(demo=True)
    with History(name) as store:
        lab = workspace.Lab.load(store)
        assert workspace.draft(lab.config, (10,)) is None
        for tick in (-1,11,True):
            with pytest.raises(ValueError):
                workspace.draft(lab.config,(tick,))
        draft = workspace.draft(lab.config,(5,))
        assert lab.reviews.status(draft) == "pending"
        with pytest.raises(CompilationError):
            lab.compare(draft)
        store.decide(lab.root,draft,"approved","review")
        with pytest.raises(CompilationError):
            lab.compare(workspace.draft(lab.config,(6,)))
        with History(name) as other:
            other.decide(lab.root,draft,"revoked","review")
        with pytest.raises(CompilationError):
            lab.compare(draft)
        assert not lab.events("comparison")


def test_streamlit_navigation_and_slider(private):
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1]/"app.py"), default_timeout=35).run()
    def click(label):
        next(b for b in app.button if b.label == label).click().run()
        assert not app.exception and not app.error
    click("Open offline demo")
    for name in VIEWS:
        click(name)
        if name == "Mutation Simulator":
            app.slider[0].set_value(75).run()
            assert app.number_input[0].value == 75
            assert next(b for b in app.button if b.label=="Evaluate authorized draft").disabled
            with History(app.session_state.workspace) as db:
                assert len(workspace.Lab.load(db).events("comparison")) == 1
    click("Switch workspace")
    click("Explore Existing Workspace")
    click("Open workspace")
    assert app.session_state.page == "Decision Studio"


def test_archived_hypotheses(recorded):
    lab, _ = recorded
    assert tuple(lab.scenarios()) == tuple(workspace.hypotheses())
    assert all(lab.reviews.status(p) == "pending" for p in lab.scenarios())


def test_parent_revocation_blocks_reviewed_draft(private):
    name = workspace.create(demo=True)
    with History(name) as store:
        lab = workspace.Lab.load(store)
        draft = workspace.draft(lab.config, (5,))
        store.decide(lab.root, draft, "approved", "fixture")
        with History(name) as other:
            other.decide(lab.root, lab.config, "revoked", "fixture")
        with pytest.raises(ValueError, match="parent review"):
            lab.compare(draft)
        assert not lab.events("comparison")
