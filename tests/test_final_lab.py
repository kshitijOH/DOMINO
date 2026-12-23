"""Phase 7.3 offline integration. Never open a non-test workspace."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from google import genai
from pydantic import SecretStr
from streamlit.testing.v1 import AppTest

from domino.config import Settings
from domino.engine.semantics import CompilationError
from domino.generation.errors import DiscoveryError
from domino.lab import charts, discovery
from domino.lab.configuration import INVENTORY, LIMIT, configuration, decode, portable
from domino.lab.studio import upload_bytes
from domino.lab.workspace import Lab, create, draft, hypotheses
from domino.mutation.engine import experiment
from domino.persistence import storage
from domino.persistence.history import History
from domino.schemas.approval import Reviews
from domino.schemas.mutation import MutationSpec

WORKSHOP = INVENTORY.with_name("workshop_lab.json")
ROOT = WORKSHOP.parents[1]


@pytest.fixture
def private(monkeypatch):
    storage.location("probe")
    with TemporaryDirectory(dir=storage.DATA) as tmp:
        monkeypatch.setattr(storage, "DATA", Path(tmp))
        yield


@pytest.fixture
def workshop(private):
    name = create(document=WORKSHOP.read_bytes())
    with History(name) as db:
        lab = Lab.load(db)
        for item in lab.items:
            db.decide(lab.root, item, "approved", "workshop-test")
        yield name, lab


@pytest.mark.parametrize("bad", ["missing_role","fixed","environmental","duplicate","derived",
    "no_bounds","widen","unit","step","type","wrong_baseline","role_overlap","boolean",
    "missing_source","missing_implementation","fake_approval","hidden_fixed_search"])
def test_invalid_policy_scope(bad):
    doc = decode(WORKSHOP.read_bytes())
    plan, spec = doc["plan"],doc["mutation"]
    control = spec["controls"][0]
    roles = plan["roles"]
    if bad == "missing_role":
        del plan["roles"]
    elif bad in ("fixed","environmental"):
        roles[0]["role"] = bad
    elif bad == "duplicate":
        roles.append(roles[0])
    elif bad == "derived":
        roles[0]["variable"] = control["variable"] = "coverage"
    elif bad == "no_bounds":
        plan["bounds"] = []
    elif bad == "widen":
        control["upper"] += 1
    elif bad == "unit":
        control["unit"] = "ratio"
    elif bad == "step":
        control["step"] = 0
    elif bad == "type":
        control["domain"] = "text"
    elif bad == "wrong_baseline":
        control["baseline"] = 7
    elif bad == "role_overlap":
        control["variable"] = "workload"
    elif bad == "boolean":
        control["step"] = True
    elif bad == "missing_source":
        del control["source"]
    elif bad == "missing_implementation":
        del spec["implementation"]
    elif bad == "fake_approval":
        control["approved"] = True
    else:
        roles[2]["role"] = "fixed"
    with pytest.raises(ValueError):
        configuration(json.dumps(doc))


def test_exact_reviews_and_shared_workshop_ledger(workshop):
    name, lab = workshop
    before = portable(lab)
    baseline = lab.saved(lab.baseline())
    assert baseline.status == "PASS"
    assert {t.requirement.identifier:t.actual for t in baseline.tests} == {"coverage_limit":0,"payroll_limit":750}
    key, _ = lab.compare()
    result = lab.saved(key)
    assert result.original.counts["FAIL"]==6 and len(result.environments)==9
    assert result.generated == 20 and len(result.evaluated)==19 and len(result.rejected)==1
    assert result.consumed == 180 <= lab.config.evaluations
    assert any(len(a.mutation.changes)==2 for a in result.evaluated)
    for alt in result.evaluated:
        assert set(alt.mutation.changes) <= {"crew_hours","relief_hours"}
        assert len(alt.rows)==9 and alt.cost is None
        assert alt.mutation.authorization == Reviews.fingerprint(lab.config)
    best = next(a for a in result.evaluated if a.mutation.identifier==result.ranked[0])
    assert best.mutation.changes == {"crew_hours":(6,9)}
    assert (len(best.repaired),len(best.remaining),len(best.broken)) == (3,3,0)
    assert not lab.store.selected(lab.plan.identifier)
    assert before == portable(lab)
    with History(name) as other:
        assert Lab.load(other).saved(key)==result
        other.decide(lab.root,lab.config,"revoked","workshop-test")
    with pytest.raises(CompilationError):
        lab.compare()


@pytest.mark.parametrize("change",["resolution","policy","constraint","budget"])
def test_changed_mutation_requires_fresh_authority(workshop, change):
    _,lab=workshop
    raw=lab.config.model_dump(mode="json")
    if change=="resolution":
        raw["controls"][0]["step"]=1
    elif change=="policy":
        raw["controls"][1]["policies"]["Extended"]=2
    elif change=="constraint":
        raw["implementation"][0]["threshold"]=11
    else:
        raw["evaluations"]-=1
    modified=MutationSpec.model_validate_json(json.dumps(raw))
    assert not lab.reviews.approval(modified)
    with pytest.raises(CompilationError):
        experiment(lab.plan,lab.anchor,modified,lab.reviews)


def test_compound_draft_and_bounds_revocation(workshop):
    _, lab = workshop
    with pytest.raises(ValueError):
        draft(lab.config,(4,2))
    cfg=draft(lab.config,(4,3))
    with pytest.raises(CompilationError):
        lab.compare(cfg)
    lab.store.decide(lab.root,cfg,"approved","workshop-test")
    result=lab.saved(lab.compare(cfg)[0])
    assert any(len(a.mutation.changes)==2 for a in result.evaluated)
    lab.store.decide(lab.root,lab.plan.bounds[0],"revoked","workshop-test")
    with pytest.raises(CompilationError):
        lab.compare(cfg)


def test_generic_identifiers_are_data():
    text=WORKSHOP.read_text().replace("crew_hours","line_A").replace("relief_hours","line_B")
    plan, _, _, config, _ = configuration(text)
    assert all(plan.permits(c.variable,"controlled") for c in config.controls)


def test_upload_size_before_access():
    upload = Mock(size=LIMIT+1)
    with pytest.raises(ValueError):
        upload_bytes(upload)
    upload.getvalue.assert_not_called()
    raw = WORKSHOP.read_bytes().ljust(LIMIT)
    assert configuration(upload_bytes(SimpleNamespace(size=LIMIT,getvalue=lambda:raw)))
    with pytest.raises(ValueError):
        configuration(raw+b" ")
    with pytest.raises(ValueError):
        configuration(b'{"title":')


def test_receipt_identity_and_graph_framing(private):
    name=create(document=INVENTORY.read_bytes())
    with History(name) as db:
        lab=Lab.load(db)
        batch,=discovery.generate(lab,offline=True)
        scenes, first, key=discovery.submit_generation(lab,batch,offline=True)
        same, second, repeated=discovery.submit_generation(lab,batch,offline=True)
        assert scenes==same and key==repeated and second>first
        assert set(lab.scenario_runs())=={first,second}
        assert lab.saved(key).batch==Reviews.fingerprint(batch)
        assert len(scenes)==2
        for s in (*scenes,*hypotheses()):
            if not s.links:
                continue
            fig=charts.causal(s,{e.identifier:"pending" for e in s.links},"decision")
            assert fig.layout.uirevision==Reviews.fingerprint(s)
            for t in fig.data:
                if t.type != "scatter3d" or t.mode != "markers+text":
                    continue
                assert t.marker.size<=12
                for a in "xyz":
                    lo,hi=fig.layout.scene[a+"axis"].range
                    assert lo < t[a][0] < hi
    with History(name) as db:
        assert set(Lab.load(db).scenario_runs())=={first,second}


@pytest.mark.parametrize("scenario",[False,True])
def test_live_path_mocked_single_invalid_submission(private,monkeypatch,scenario):
    monkeypatch.setattr(discovery,"load_settings",lambda:Settings(
        api_key=SecretStr("fake-credential-test"),model="gemini-3.5-flash-lite"))
    with History(create(document=INVENTORY.read_bytes())) as db:
        lab=Lab.load(db)
        batch=discovery.generate(lab,offline=True)[0] if scenario else None
        payload=discovery.preview(lab,batch)
        with patch.object(genai,"Client") as sdk:
            call=sdk.return_value.__enter__.return_value.models.generate_content
            call.return_value.text="{}"
            with pytest.raises(DiscoveryError) as exc:
                discovery.submit_generation(lab,batch,expected=payload)
            assert call.call_count==exc.value.requests==1
            assert call.call_args.kwargs["contents"]==payload
            assert call.call_args.kwargs["model"]=="gemini-3.5-flash-lite"
            assert ("scenarios" if scenario else "models") in call.call_args.kwargs["config"].response_json_schema["properties"]
            options=sdk.call_args.kwargs["http_options"]
            assert options.retry_options.attempts==1 and not options.client_args["follow_redirects"]
            assert "fake-credential-test" not in str(exc.value)
            assert not lab.scenario_runs()


def test_studio_receipt_navigation_and_failure(private,monkeypatch):
    monkeypatch.setattr(discovery,"load_settings",lambda:Settings())
    app=AppTest.from_file(str(ROOT/"app.py"),default_timeout=30).run()
    def click(label):
        next(b for b in app.button if b.label==label).click().run()
        assert not app.exception
    click("Initialize Simulation")
    click("Create pending inventory workspace")
    app.checkbox[0].check().run()
    click("Discover mathematical models · offline double")
    assert "Model submission" in app.success[0].value
    app.selectbox[0].select_index(1).run()
    click("Generate scenarios · offline double")
    assert "Scenario batch" in app.success[0].value and "1 hypothesis" in app.success[0].value
    click("Inspect generated scenarios")
    assert app.session_state.page=="Butterfly Effect"
    app.run()
    assert not app.success
    click("Decision Studio")
    app.selectbox[0].select_index(1).run()
    if app.checkbox[0].value:
        app.checkbox[0].uncheck().run()
    click("Generate scenarios · live Gemini")
    assert app.error and not app.success
    with History(app.session_state.workspace) as db:
        lab=Lab.load(db)
        assert len(lab.scenario_runs())==1 and not lab.events("search")


@pytest.mark.parametrize("bad_role",["fixed","environmental"])
def test_engine_rechecks_role_independently_of_import(workshop,bad_role):
    _,lab=workshop
    altered = lab.plan.roles[0].model_copy(update={"role":bad_role})
    plan = lab.plan.model_copy(update={"roles":(altered,*lab.plan.roles[1:])})
    assert Reviews.fingerprint(plan)!=lab.root
    anchor = lab.anchor.model_copy(update={"plan_ref":Reviews.fingerprint(plan)})
    spec = lab.stress.model_copy(update={"plan_ref":anchor.plan_ref,
                                         "scenario_ref":Reviews.fingerprint(anchor)})
    policy = lab.config.model_copy(update={"version":anchor.plan_ref,"stress":spec})
    reviews=Reviews()
    for item in (plan, anchor, spec, policy, *lab.plan.requirements, *lab.plan.bounds,
                 *(m.model for m in plan.models), *(f.spec.model for f in policy.implementation)):
        reviews.decide(item,"approved")
    with pytest.raises(CompilationError, match="controlled_fact_required"):
        experiment(plan,anchor,policy,reviews)


def test_legacy_encoding_and_reserved_names(workshop):
    assert "roles" not in configuration(INVENTORY.read_bytes())[0].model_dump()
    _,lab=workshop
    raw=lab.config.model_dump(mode="json")
    raw["controls"][0]["variable"]="policy_code"
    with pytest.raises(ValueError):
        MutationSpec.model_validate_json(json.dumps(raw))
