"""Phase 7.2 integrations. Only disposable, offline workflows are authorized here."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from streamlit.testing.v1 import AppTest

from domino.config import Settings
from domino.engine.semantics import CompilationError
from domino.generation.errors import DiscoveryError, Failure
from domino.lab import discovery, reporting
from domino.lab.configuration import INVENTORY, LIMIT, configuration, decode, portable
from domino.lab.workspace import Lab, create, names
from domino.persistence import storage
from domino.persistence.history import History
from domino.schemas.laboratory import Ledger, SamplePage


@pytest.fixture
def private(monkeypatch):
    storage.location("probe")
    with TemporaryDirectory(dir=storage.DATA) as path:
        monkeypatch.setattr(storage, "DATA", Path(path))
        yield


@pytest.fixture
def workspace(private):
    name = create(document=INVENTORY.read_bytes())
    with History(name) as db:
        yield name, Lab.load(db)


def authorize(lab):
    for item in lab.items:
        lab.store.decide(lab.root, item, "approved", "hypothetical-test")


@pytest.mark.parametrize("payload",["{", "null", "[]", '{"plan":1,"plan":2}', '{"approval":true}',
    '{"plan":NaN}', '{"plan":1e9999}', " "*(LIMIT+1), '["'+('x'*LIMIT)+'"]'])
def test_reject_import(private, payload):
    with pytest.raises(ValueError):
        create(document=payload)
    assert names() == []


@pytest.mark.parametrize("text",["/etc/config","../other","file:outside","exec(x)","<script>","password=example"])
def test_invalid_metadata(private,text):
    data = decode(INVENTORY.read_bytes())
    data["title"] = text
    with pytest.raises(ValueError):
        create(document=json.dumps(data))
    assert not names()


@pytest.mark.parametrize("key",["approved","authorization","reviewer","parent","api_key"])
def test_no_privilege_fields(private,key):
    data = decode(INVENTORY.read_bytes())
    data[key] = "claimed"
    with pytest.raises(ValueError):
        create(document=json.dumps(data))


@pytest.mark.parametrize("operator",["<","<=",">",">=","==","!="])
def test_standalone_plan_and_comparisons(private,operator):
    data = decode(INVENTORY.read_bytes())
    del data["search"], data["mutation"]
    data["plan"]["requirements"][0]["operator"] = operator
    with History(create(document=json.dumps(data))) as db:
        lab = Lab.load(db)
        assert lab.stress is None and lab.config is None
        authorize(lab)
        result = lab.saved(lab.baseline())
        assert result.tests[1].requirement.operator == operator


def test_import_round_trip_and_new_version(workspace):
    _, lab = workspace
    authorize(lab)
    key = lab.baseline()
    raw = portable(lab)
    assert "authorization" not in raw and configuration(raw)[0] == lab.plan
    data = decode(raw)
    data["plan"]["original"]["facts"][1]["value"] = 15
    with History(create(document=json.dumps(data),parent=lab.root)) as other:
        revision = Lab.load(other)
        assert revision.root != lab.root and revision.brief.parent == lab.root
        assert not revision.events("execution")
        assert all(revision.status(v,x)=="pending" for v,x in revision.register())
        with pytest.raises(CompilationError):
            revision.baseline()
    assert lab.saved(key).status == "PASS"


def test_explicit_hypotheses_and_independent_reviews(workspace):
    _, lab = workspace
    proposal, = discovery.generate(lab, offline=True)
    assert proposal.source == "offline double"
    assert "review" in discovery.preview(lab, proposal)
    scenes = discovery.generate(lab, proposal, offline=True)
    assert len(scenes) == 2 and lab.events("execution") == []
    scene = next(s for s in lab.scenarios() if s.links)
    assert all(c.value is None for c in scene.changes)
    lab.store.decide(lab.root, scene, "approved", "test")
    assert lab.status(lab.root,scene.links[0]) == "pending"
    lab.store.decide(lab.root, scene.links[0], "rejected","test")
    assert lab.status(lab.root,scene) == "approved"
    assert lab.status(lab.root,scene.links[0]) == "rejected"
    lab.store.decide(lab.root, proposal.draft.models[0],"approved","test")
    with pytest.raises(ValueError):
        discovery.generate(lab,offline=True)
    with pytest.raises(CompilationError):
        lab.baseline()


def test_missing_credentials_no_request(workspace,monkeypatch):
    _, lab = workspace
    monkeypatch.setattr(discovery,"load_settings",lambda:Settings())
    with pytest.raises(DiscoveryError) as exc:
        discovery.generate(lab)
    assert exc.value.reason == Failure.CONFIG and not exc.value.requests
    assert not list(lab.proposals())


def test_changed_preview_blocked(workspace):
    _,lab = workspace
    with pytest.raises(ValueError):
        discovery.generate(lab,offline=True,expected="stale")
    assert not list(lab.proposals())


def test_search_only_history_and_replay(private):
    data = decode(INVENTORY.read_bytes())
    del data["mutation"]
    name = create(document=json.dumps(data))
    with History(name) as db:
        lab = Lab.load(db)
        with pytest.raises(CompilationError):
            lab.search()
        authorize(lab)
        key, rows = lab.search()
        assert len(rows)==96
        transition, = reporting.boundaries(lab.saved(key), rows)
        assert transition["PASS"]["margin"]==0 and transition["FAIL"]["margin"]==-2
    with History(name) as db, History(name) as other:
        lab = Lab.load(db)
        ledger, = lab.records(Ledger)
        assert lab.observations(ledger)==rows
        point = lab.saved(key).failure_index[0][0]
        assert lab.replay(point).retained[0].observation.point==point
        other.decide(lab.root,lab.stress,"revoked","test")
        assert lab.status(lab.root,lab.stress)=="revoked"
        assert lab.observations(ledger)==rows
        with pytest.raises(CompilationError):
            lab.replay(point)
        with pytest.raises(CompilationError):
            lab.search()


def test_partial_ledger_rollback(workspace, monkeypatch):
    _, lab = workspace
    authorize(lab)
    save = lab.store.save
    def interrupted(root,obj):
        if isinstance(obj,SamplePage) and obj.offset:
            raise RuntimeError
        return save(root,obj)
    monkeypatch.setattr(lab.store,"save",interrupted)
    with pytest.raises(RuntimeError):
        lab.search()
    assert not lab.events("search") and not list(lab.records(SamplePage))


def test_history_recovery_read_only(workspace):
    _, lab = workspace
    authorize(lab)
    _, rows = lab.search()
    lab.store.copy_to("lab_recovered")
    with History("lab_recovered") as db:
        copy = Lab.load(db)
        assert copy.observations(next(copy.records(Ledger))) == rows
        with pytest.raises(CompilationError):
            copy.replay(rows[0].ticks)
        assert reporting.executive(copy)


def test_paired_results_and_separate_selection(workspace):
    name, lab = workspace
    authorize(lab)
    lab.baseline()
    key, _ = lab.compare()
    result = lab.saved(key)
    assert [len(a.broken) for a in result.evaluated]==[0,11,28]
    assert not lab.store.selected(lab.plan.identifier)
    branch = lab.store.history(lab.plan.identifier)[1]
    with pytest.raises(ValueError):
        lab.store.select(branch.identifier, "test")
    lab.store.decide(branch.identifier,branch,"approved","test")
    assert not lab.store.selected(lab.plan.identifier)
    lab.store.select(branch.identifier,"test")
    md, data = reporting.executive(lab)
    assert json.loads(data)["Decision"]["selected"]==branch.identifier
    assert "authorization" not in data and "approvals" not in md and "reviewer" not in data
    with History(name) as db:
        assert reporting.executive(Lab.load(db)) == (md,data)


def test_bounded_reports(workspace,monkeypatch):
    _,lab = workspace
    assert json.loads(reporting.executive(lab)[1])["Latest alternatives"] is None
    monkeypatch.setattr(reporting,"MAX_EXPORT",50)
    with pytest.raises(ValueError):
        reporting.executive(lab)


def test_apptest_navigation_and_offline_actions(private,monkeypatch):
    monkeypatch.setattr(discovery,"load_settings",lambda:pytest.fail("unexpected live request"))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1]/"app.py"),default_timeout=30).run()
    def click(name):
        next(b for b in app.button if b.label==name).click().run()
        assert not app.exception and not app.error
    click("Initialize Simulation")
    click("Create pending inventory workspace")
    name = app.session_state.workspace
    with History(name) as db:
        lab = Lab.load(db)
        assert not list(lab.proposals())
        app.checkbox[0].check().run()
        click("Discover mathematical models · offline double")
        app.run()
        assert len(list(lab.proposals()))==1
        authorize(lab)
        click("Command Centre")
        click("Run stress search")
        click("Risk Landscape")
        click("Vulnerability Heatmap")
        app.run()
        assert len(lab.events("search"))==1 and not lab.events("comparison")
        click("Switch workspace")
        click("Initialize Simulation")
        click("Create pending inventory workspace")
        assert app.session_state.workspace != name
        with History(app.session_state.workspace) as other:
            fresh = Lab.load(other)
            assert not fresh.events("search") and not list(fresh.proposals())


def test_ui_revision_preserves_original(private):
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1]/"app.py"), default_timeout=30).run()
    def click(label):
        next(b for b in app.button if b.label == label).click().run()
        assert not app.exception and not app.error
    click("Initialize Simulation")
    click("Create pending inventory workspace")
    original = app.session_state.workspace
    next(t for t in app.text_area if t.label=="Description").set_value("A different weekly policy")
    click("Save pending revision")
    with History(original) as old, History(app.session_state.workspace) as new:
        lab = Lab.load(new)
        assert lab.plan.original.decision=="A different weekly policy"
        assert Lab.load(old).root == lab.brief.parent != lab.root


def test_proposal_revision_requires_new_reviews(workspace):
    _, lab = workspace
    proposal, = discovery.generate(lab, offline=True)
    data = decode(portable(lab))
    models = {s.model.output_metric:s.unit for s in lab.plan.models}
    data["plan"].update(origin="ai_hypothesis", models=[dict(model=m.model_dump(mode="json"),
                        unit=models[m.output_metric]) for m in proposal.draft.models])
    with History(create(document=json.dumps(data), parent=lab.root)) as db:
        child = Lab.load(db)
        with pytest.raises(CompilationError):
            child.baseline()
        authorize(child)
        assert child.saved(child.baseline()).status == "PASS"


def test_ledger_rejects_wrong_page_order(workspace):
    _,lab = workspace
    authorize(lab)
    lab.search()
    ledger, = lab.records(Ledger)
    with pytest.raises(ValueError):
        lab.observations(ledger.model_copy(update={"pages":ledger.pages[::-1]}))


def test_unreviewed_search_change(workspace):
    _, lab = workspace
    authorize(lab)
    data = decode(portable(lab))
    data["search"]["seed"] += 1
    with History(create(document=json.dumps(data),parent=lab.root)) as other:
        revision = Lab.load(other)
        assert revision.stress != lab.stress
        with pytest.raises(CompilationError):
            revision.compare()
        assert not revision.events("comparison")


def test_invalid_axis_and_control_rejected(private):
    data = decode(INVENTORY.read_bytes())
    data["search"]["axes"][0]["unit"] = "INR"
    with pytest.raises(ValueError):
        configuration(json.dumps(data))
    data = decode(INVENTORY.read_bytes())
    data["mutation"]["controls"][0]["variable"] = "demand"
    with pytest.raises(ValueError):
        configuration(json.dumps(data))


@pytest.mark.parametrize("missing", [True,False])
def test_nonpassing_backend_states(private,missing):
    data = decode(INVENTORY.read_bytes())
    data.pop("mutation")
    data.pop("search")
    plan = data["plan"]
    if missing:
        gap = plan["original"]["facts"].pop(2)
        del gap["source"], gap["value"]
        gap["evidence_status"]="ai_hypothesis"
        plan["gaps"]=[gap]
    else:
        plan["models"][0]["model"]["expression"] = dict(kind="binary", operator="/",
            left=dict(kind="variable",identifier="pack"),right=dict(kind="constant",value=0))
    with History(create(document=json.dumps(data))) as db:
        lab = Lab.load(db)
        authorize(lab)
        assert lab.saved(lab.baseline()).status == ("INCOMPLETE" if missing else "INVALID")


def test_provider_failure_without_fallback(workspace, monkeypatch):
    _,lab = workspace
    class Timeout:
        def generate(self, data, *, repair):
            assert repair is False
            raise TimeoutError
    monkeypatch.setattr(discovery,"load_settings",lambda:Settings())
    monkeypatch.setattr(discovery,"GeminiProvider",lambda settings:Timeout())
    with pytest.raises(DiscoveryError) as exc:
        discovery.generate(lab)
    assert exc.value.reason==Failure.TIMEOUT and exc.value.requests==1
    assert not list(lab.proposals())
