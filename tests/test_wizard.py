"""Disposable hypothetical decisions. Provider SDK calls never reach the network."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from google import genai
from pydantic import SecretStr
from streamlit.testing.v1 import AppTest

from domino.config import Settings
from domino.engine.interpreter import evaluate
from domino.engine.semantics import CompilationError
from domino.generation.errors import DiscoveryError
from domino.generation.gemini_schema import response_schema
from domino.generation.interpretation import interpret, schema
from domino.generation.provider import MockProvider
from domino.lab import discovery, wizard
from domino.lab.configuration import configuration, proposal_revision
from domino.lab.guided import Guidance, document
from domino.lab.workspace import Lab, create, names
from domino.persistence import storage
from domino.persistence.history import History


@pytest.fixture
def isolated(monkeypatch):
    storage.location("probe")
    with TemporaryDirectory(dir=storage.DATA) as tmp, patch.object(genai, "Client") as sdk:
        monkeypatch.setattr(storage, "DATA", Path(tmp))
        def settings():
            return Settings(api_key=SecretStr("offline-placeholder"), model="offline")
        for module in (discovery, wizard):
            monkeypatch.setattr(module, "load_settings", settings)
        yield sdk.return_value.__enter__.return_value.models.generate_content


def fact(name, value, unit="Items", role="fixed", **kw):
    return dict(name=name, value=str(value), unit=unit, role=role, source="Case estimate",
                evidence="Hypothetical", **kw)


def case(inputs=None, metric="Output", target=80, unit="Items"):
    return dict(title="Trial", decision="Test an alternative", objective="Meet the delivery target",
                inputs=inputs or [fact("Capacity",100)], questions=[],
                rules=[dict(name=metric, value=str(target), unit=unit, operator=">=")])


def synthetic(metric, expr):
    nodes = []
    def add(x):
        if isinstance(x, tuple):
            op, a, b = x
            node = dict(operator=op, left=add(a), right=add(b))
        else:
            node = dict(variable=x) if isinstance(x,str) else dict(constant=x)
        nodes.append(dict(node, id=str(len(nodes))))
        return nodes[-1]["id"]
    add(expr)
    data = {k: [] for k in response_schema()["properties"]}
    data.update(summary="Synthetic only", objectives=["Other proposed objective"], models=[
        dict(identifier="m", version="1", output_metric=metric, nodes=nodes)])
    return SimpleNamespace(text=json.dumps(data))


@pytest.mark.parametrize("draft,metric,expr,expected", [
    (case([fact("Discount rate",.2,"ratio","controlled",range=True,low="0",high=".3",step=".1",
                range_evidence="AI-proposed", policies="Full price\nSmall\nMedium\nLarge"),
           fact("Selling price",1500,"Rupees per item"),fact("Unit cost",800,"Rupees per item"),
           fact("Monthly sales",1000,"Items","environmental",range=True,low="600",high="1400",
                step="100",range_evidence="Hypothetical"), fact("Fixed expenses",200000,"Rupees")],
          "Monthly profit",150000,"Rupees") | dict(title="Clothing",objective="Maintain minimum profit",
          questions=[dict(text="Does the discount change demand?")]),
     "monthly_profit",("-",("*",("-",("*","selling_price",("-",1,"discount_rate")),"unit_cost"),
                       "monthly_sales"),"fixed_expenses"),200000),
    (case([fact("Line capacity",500),fact("Rejects",35,role="environmental"),
           fact("Shift cost",12000,"INR","controlled")],"Saleable output",450) |
     dict(title="Manufacturing", decision="Schedule a production shift", objective="Supply at least 450 items"),
     "saleable_output",("-","line_capacity","rejects"),465),
    (case([fact("Room rate",4000,"INR/rooms","controlled"),fact("Bookings",32,"rooms","environmental")],
          "Nightly revenue",120000,"Rupees") | dict(title="Hospitality",decision="Change hotel rates",
          objective="Maintain nightly revenue"),"nightly_revenue",("*","room_rate","bookings"),128000),
])
def test_guided_discovery(isolated,draft,metric,expr,expected):
    raw = document(draft)
    with History(create(document=raw)) as db:
        lab = Lab.load(db)
        assert lab.plan.gaps[0].identifier == metric
        assert lab.plan.objectives == (draft["objective"],)
        assert not isolated.called
        isolated.return_value = synthetic(metric,expr)
        batch, = discovery.generate(lab, expected=discovery.preview(lab))
        m, = batch.draft.models
        assert isolated.call_count == 1
        edits = json.dumps([dict(model=m.model_dump(mode="json"),unit=lab.plan.requirements[0].unit)])
        child = create(document=proposal_revision(lab,batch.draft,edits),parent=lab.root)
        if metric=="monthly_profit":
            assert lab.config.controls[0].policies["Medium"] == 2
            assert lab.plan.bounds[0].evidence_status == "ai_hypothesis"
            assert "unresolved" in lab.plan.assumptions[-1].statement
        assert lab.plan.gaps
    with History(child) as db:
        new = Lab.load(db)
        assert not new.plan.gaps and new.plan.objectives == (draft["objective"],)
        assert evaluate(m,{f.identifier:f.value for f in new.plan.original.facts}).value == expected
        assert all(new.status(new.root,x)=="pending" for x in new.items)
        with pytest.raises(CompilationError):
            new.baseline()


@pytest.mark.parametrize("answer",["Defer","Keep unknown","Provide a value","Assume a value"])
def test_unknown(answer):
    draft = case([dict(name="Returns",unit="Items",evidence="Unknown",answer=answer,
                       answer_value="7",answer_source="Estimate",role="fixed")])
    p = configuration(document(draft))[0]
    if answer in ("Keep unknown","Defer"):
        assert not p.original.facts and p.gaps[0].value is None and answer in p.gaps[0].description
    else:
        assert p.original.facts[0].value == 7


def test_collision_and_exact_binding():
    d = case([fact("A B",3),fact("A-B",4),fact("Goal 0",2)],"A-B")
    p = configuration(document(d))[0]
    assert [v.identifier for v in p.original.facts] == ["a_b","a_b_2","goal_0_2"]
    assert p.requirements[0].target_metric == "a_b_2" and not p.gaps


@pytest.mark.parametrize("changes",[dict(value=""),dict(value="NaN"),dict(value="1e999"),
    dict(value="1e-999"),dict(role=None),dict(source=""),dict(unit="INR/**"),
    dict(ai=True),dict(evidence="AI-proposed"),dict(role="controlled",range=True),
    dict(role="environmental",range=True,low=1,high=5,step=2,range_evidence="Hypothetical"),
    dict(role="controlled",range=True,low=0,high=10,step=3,range_evidence="Hypothetical")])
def test_reject_bad_fields(changes):
    with pytest.raises(Guidance):
        document(case([fact("Units",4) | changes]))


def proposal():
    return dict(suggestions=[dict(name="Bookings",detail="Confirmed nights",unit="rooms",
        kind="input",role="environmental",value=30,evidence="ai_hypothesis"),
        dict(name="Occupancy",detail="Maintain occupancy",unit="rooms",kind="requirement",
             operator=">=",value=20,evidence="ai_hypothesis")],questions=["What about cancellations?"])


@pytest.mark.parametrize("bad",[dict(approval=True),dict(evidence="user_provided"),dict(value=9999),
    dict(role="automatic"),dict(kind="missing"),dict(operator="=="),dict(kind="relationship"),
    dict(name=""),dict(detail="PRIVATE_MARKER eval(1)"),dict(unit="/private/file"),dict(unit="*invalid*")])
def test_unsafe_suggestion(bad):
    out = proposal()
    out["suggestions"][0].update(bad)
    provider = MockProvider(json.dumps(out))
    with pytest.raises(DiscoveryError) as err:
        interpret(json.dumps(dict(decision="30 rooms, minimum 20")),provider)
    assert err.value.requests == 1 and provider.calls == [False]
    assert "PRIVATE_MARKER" not in str(err.value)


def start():
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1]/"app.py"), default_timeout=20).run()

    def click(label):
        next(b for b in app.button if b.label==label).click().run()
        assert not app.error and not app.exception

    def set_field(label,value):
        next(x for t in ("text_input","text_area","selectbox","checkbox")
             for x in getattr(app,t) if x.label==label).set_value(value).run()
        assert not app.error and not app.exception

    click("Initialize Simulation")
    click("Create a guided decision")
    set_field("Decision title","Hotel")
    set_field("What are you considering?","We have 30 bookings and need at least 20 occupied rooms.")
    set_field("Business objective","Maintain minimum occupancy")
    return app,click,set_field


def test_manual_navigation_and_deferred_input(isolated):
    app,click,edit=start()
    click("Continue")
    click("Add input")
    edit("Display name","Cancellation count")
    edit("Classification","Unknown")
    edit("Unit","Items")
    click("Continue")
    edit("How should we handle it?","Defer")
    click("Add a question")
    edit("Question or unknown relationship","Will a price increase change demand?")
    click("Continue")
    click("Add requirement")
    edit("Metric name","Occupied rooms")
    edit("Comparison",">=")
    edit("Target","20")
    edit("Unit","Items")
    click("Continue")
    click("Continue")
    click("Back")
    click("Back")
    assert next(x for x in app.text_input if x.label=="Target").value == "20"
    click("Continue")
    click("Continue")
    assert not names()
    click("Create pending workspace")
    app.run()
    name, = names()
    with History(name) as h:
        lab = Lab.load(h)
        assert [g.identifier for g in lab.plan.gaps] == ["cancellation_count","occupied_rooms"]
        assert "Defer" in lab.plan.gaps[0].description and lab.plan.gaps[0].value is None
        assert not lab.plan.original.facts
        assert "unresolved" in lab.plan.assumptions[0].statement
    assert not isolated.called


def test_interpretation_explicit_review_and_pending_revision(isolated):
    app,click,edit=start()
    isolated.return_value=SimpleNamespace(text=json.dumps(proposal()))
    app.run()
    assert not isolated.called
    click("Interpret with Gemini")
    assert isolated.call_count==1
    config=isolated.call_args.kwargs["config"]
    assert config.response_json_schema==schema() and config.candidate_count==1
    assert "objective" in json.loads(isolated.call_args.kwargs["contents"])
    edit("Include suggestion 1",True)
    edit("Include suggestion 2",True)
    click("Add selected suggestions and questions")
    click("Continue")
    assert app.warning and not names()
    edit("I reviewed this AI suggestion for my draft",True)
    edit("Numerical value","31")
    click("Continue")
    assert app.warning
    edit("I reviewed this AI suggestion for my draft",True)
    click("Continue")
    click("Continue")
    edit("I reviewed this proposed target",True)
    click("Continue")
    click("Continue")
    assert not names() and isolated.call_count==1
    click("Create pending workspace")
    app.run()
    parent, = names()
    with History(parent) as h:
        lab=Lab.load(h)
        assert lab.plan.original.facts[0].value==31
        assert "AI" in lab.plan.original.facts[0].source
        assert lab.plan.requirements[0].origin=="ai_hypothesis"
        assert lab.plan.objectives==("Maintain minimum occupancy",)
        assert lab.plan.roles[0].role=="environmental"
    isolated.return_value=synthetic("occupancy","bookings")
    click("Discover mathematical models · live Gemini")
    click("Prepare proposal revision")
    app.run()
    assert len(names())==2 and isolated.call_count==2
    with History(app.session_state.workspace) as h:
        child=Lab.load(h)
        assert not child.plan.gaps
        assert all(child.status(child.root,i)=="pending" for i in child.items)
        with pytest.raises(CompilationError):
            child.baseline()


def test_stale_interpretation_and_failure(isolated):
    app, click, edit = start()
    isolated.return_value=SimpleNamespace(text=json.dumps(proposal()))
    click("Interpret with Gemini")
    edit("Business objective","Maintain occupancy while limiting costs")
    assert "proposal" not in app.session_state.guide
    isolated.return_value=SimpleNamespace(text="{}")
    next(b for b in app.button if b.label=="Interpret with Gemini").click().run()
    assert app.error and not app.success and not names()
    app.run()
    assert isolated.call_count==2 and not app.session_state.guide["inputs"]


def test_percent_and_missing_questions():
    data=proposal()
    data["suggestions"]=[dict(name="Discount",kind="input",detail="Price reduction",value=.2,
        unit="ratio",role="controlled",evidence="ai_hypothesis"),dict(name="Cost",kind="missing",
        unit="INR",detail="Unknown",evidence="ai_hypothesis"),dict(name="Elasticity",kind="relationship",
        detail="Effect on demand unknown",evidence="ai_hypothesis")]
    result=interpret(json.dumps(dict(decision="20% discount")),MockProvider(json.dumps(data)))
    assert result.suggestions[0].value==.2 and result.suggestions[1].value is None
    assert result.suggestions[2].role is None


@pytest.mark.parametrize("scope",["all","baseline"])
@pytest.mark.parametrize("operator",[">=", "<=", "==", "!=", "<", ">"])
def test_comparison_and_scope(scope,operator):
    data=case()
    data["rules"][0].update(operator=operator,scope=scope,statement="Keep the exact target")
    plan=configuration(document(data))[0]
    rule,=plan.requirements
    assert (rule.scenario_scope,rule.operator,rule.statement)==(scope,operator,"Keep the exact target")


def test_no_implicit_metric_and_unknowns_not_zero():
    d=case(metric="Capacity")
    d["rules"][0]["binding"]="new"
    with pytest.raises(Guidance):
        document(d)


def test_control_range_without_environment():
    d=case([fact("Weekly budget",500,"INR","controlled",range=True,low="400",high="600",
                 step="100",range_evidence="User-provided",policies="Low\nMedium\nHigh")])
    plan,_,stress,cfg,brief=configuration(document(d))
    assert stress is None and cfg is None
    assert plan.bounds[0].bounds.upper==600 and "Medium" in brief.alternatives[0]
    d["inputs"][0]["policies"]="Low\nLow\nHigh"
    with pytest.raises(Guidance):
        document(d)


def test_missing_settings_cannot_create_success(isolated,monkeypatch):
    app,_,_=start()
    monkeypatch.setattr(wizard,"load_settings",lambda:Settings())
    next(b for b in app.button if b.label=="Interpret with Gemini").click().run()
    assert not isolated.called and app.error and not app.success and not names()


def test_no_cross_session_drafts(isolated):
    first,click,edit=start()
    click("Continue")
    click("Add input")
    edit("Display name","Session One")
    second,_,_=start()
    assert not second.session_state.guide["inputs"]
    assert first.session_state.guide["inputs"][0]["name"]=="Session One"
    assert not names() and not isolated.called


RESTAURANT = (
    "A restaurant is considering a 15% discount on its average customer bill. "
    "The original average bill is INR 800 per customer, the variable service cost is INR 350 per customer, "
    "monthly customer volume is 2000, and monthly fixed expenses are INR 400000. "
    "The restaurant wants to maintain monthly operating profit of at least INR 200000. "
    "Customer demand and variable costs may change. The restaurant can adjust its discount percentage. "
    "There is no verified relationship between discount and customer demand.")
OBJECTIVE = "Maintain monthly operating profit of at least INR 200000."
RESTAURANT_INPUTS = [
    ("Discount rate", .15, "ratio", "controlled", ("0", "0.25", "0.05")),
    ("Average bill", 800, "INR/customers", "fixed", None),
    ("Variable cost", 350, "INR/customers", "environmental", ("300", "450", "5")),
    ("Customer volume", 2000, "customers", "environmental", ("1500", "2500", "25")),
    ("Fixed expenses", 400000, "INR", "fixed", None),
]


def mixed():
    def suggestion(kind, name, **fields):
        return dict(kind=kind, name=name, detail=name, evidence="ai_hypothesis", **fields)
    return dict(suggestions=[
        *(suggestion("input", name, value=value, unit=u, role=role)
          for name, value, u, role, _ in RESTAURANT_INPUTS),
        suggestion("requirement", "Monthly profit", value=200000, unit="INR", operator=">="),
        suggestion("relationship", "Discount and customer demand are not verified"),
    ], questions=["How does demand respond?"])


def test_mixed_dashboard(isolated):
    app, click, edit = start()
    edit("What are you considering?", RESTAURANT)
    edit("Business objective", OBJECTIVE)
    isolated.return_value = SimpleNamespace(text=json.dumps(mixed()))
    click("Interpret with Gemini")
    assert not app.session_state.guide["inputs"]
    for i in range(1,8):
        edit(f"Include suggestion {i}",True)
    click("Add selected suggestions and questions")
    click("Continue")
    assert app.warning
    for _ in range(5):
        next(c for c in app.checkbox if not c.value).check().run()
    click("Continue")
    click("Continue")
    edit("I reviewed this proposed target",True)
    for _ in range(2):
        click("Continue")
    assert not names()
    click("Create pending workspace")
    assert isolated.call_count == 1
    with History(app.session_state.workspace) as h:
        lab = Lab.load(h)
        p = lab.plan
        assert p.objectives == (OBJECTIVE,)
        assert [(f.value,f.unit,r.role) for f,r in zip(p.original.facts,p.roles,strict=True)] == [
            (v,u,r) for _,v,u,r,_ in RESTAURANT_INPUTS]
        assert p.requirements[0].threshold == 200000 and p.requirements[0].operator == ">="
        assert p.gaps[0].value is None and len(p.gaps)==1
        assert any("demand" in a.statement and "unresolved" in a.statement for a in p.assumptions)
        assert all(lab.status(lab.root,item)=="pending" for item in lab.items)
        with pytest.raises(CompilationError):
            lab.baseline()


def test_atomic_diagnostics(isolated):
    app, click, edit = start()
    edit("What are you considering?",RESTAURANT)
    click("Continue")
    click("Add input")
    edit("Display name","Keep this draft")
    click("Back")
    bad = mixed()
    relation = bad["suggestions"].pop()
    bad["suggestions"].extend([relation|dict(role="fixed"), relation|dict(value=0), relation|dict(unit="INR")])
    isolated.return_value = SimpleNamespace(text=json.dumps(bad))
    next(b for b in app.button if b.label=="Interpret with Gemini").click().run()
    assert app.error and not app.success and not app.exception
    detail = app.text[-1].value
    for i, field in enumerate(("role","value","unit"),6):
        assert f"$.suggestions[{i}].{field}: unexpected_{field}_for_relationship" in detail
    assert RESTAURANT not in detail and not names()
    click("Continue")
    assert [r["name"] for r in app.session_state.guide["inputs"]] == ["Keep this draft"]
    assert isolated.call_count==1


def test_restaurant_offline_end_to_end(isolated):
    from decimal import Decimal
    from domino.lab.reporting import executive
    from domino.schemas.laboratory import Ledger

    app,click,edit=start()
    edit("Decision title","Synthetic restaurant • offline test only")
    edit("What are you considering?",RESTAURANT)
    edit("Business objective",OBJECTIVE)
    click("Continue")

    def set_row(label, value, i=-1):
        widget = [x for t in ("text_input","selectbox","checkbox")
                  for x in getattr(app,t) if x.label==label][i]
        widget.set_value(value).run()
        assert not app.error and not app.exception

    for name,value,u,_,_ in RESTAURANT_INPUTS:
        click("Add input")
        set_row("Display name",name)
        set_row("Classification","Hypothetical")
        set_row("Numerical value",str(value))
        set_row("Unit", next((k for k,v in wizard.UNITS.items() if v==u),u))
        set_row("Source or reason","Synthetic offline case")
    click("Continue")
    click("Add a question")
    edit("Question or unknown relationship","Discount and customer demand?")
    click("Continue")
    click("Add requirement")
    edit("Metric name","Monthly profit")
    edit("Comparison",">=")
    edit("Target","200000")
    edit("Unit","Rupees")
    click("Continue")
    for i, (_,_,_,role,limits) in enumerate(RESTAURANT_INPUTS):
        set_row("Who controls this?",role,i)
        if limits:
            set_row("Propose a range",True)
            for k,v in zip(("Minimum","Maximum","Increment"),limits):
                set_row(k,v)
            set_row("Range evidence","Hypothetical")
    click("Continue")
    assert not names() and not isolated.called
    click("Create pending workspace")
    parent=app.session_state.workspace
    isolated.return_value=synthetic("monthly_profit",("-",("*",("-",("*","average_bill",
        ("-",1,"discount_rate")),"variable_cost"),"customer_volume"),"fixed_expenses"))
    click("Discover mathematical models · live Gemini")  # SDK is replaced by the isolated fixture
    click("Prepare proposal revision")
    child=app.session_state.workspace
    assert isolated.call_count==1 and set(names())=={parent,child}
    with History(parent) as h:
        original = Lab.load(h)
        assert original.plan.gaps[0].identifier=="monthly_profit"
    with History(child) as h:
        lab=Lab.load(h)
        assert lab.brief.parent==original.root and not lab.plan.gaps
        assert lab.plan.objectives==(OBJECTIVE,)
        assert lab.plan.original==original.plan.original
        assert lab.stress.budget.evaluations==96
        assert all(lab.status(lab.root,i)=="pending" for i in lab.items)
        for fn in (lab.baseline,lab.search,lab.compare):
            with pytest.raises(CompilationError):
                fn()
        for item in lab.items:
            h.decide(lab.root,item,"approved","isolated-restaurant-fixture")

    click("Decision Tests")
    click("Evaluate baseline")
    click("Command Centre")
    click("Run stress search")
    click("Compare policies")
    click("Time Machine")
    with History(child) as h:
        lab=Lab.load(h)
        baseline=lab.saved(lab.events("execution")[0][3])
        assert (baseline.tests[0].actual,baseline.tests[0].margin)==(260000,60000)
        ledger,=lab.records(Ledger)
        rows=lab.observations(ledger)
        search=lab.saved(ledger.report)
        comparison=lab.saved(lab.events("comparison")[0][3])
        assert len(rows)==search.evaluated==96
        assert {x.ticks:(x.inputs,x.original) for x in comparison.environments} == {x.ticks:(x.inputs,x.original) for x in rows}
        assert not h.selected(lab.plan.identifier)
        assert len(h.history(lab.plan.identifier))==1+len(comparison.evaluated)
        assert search.counts == {"PASS":57,"FAIL":39,"INCOMPLETE":0,"INVALID":0}
        assert search.smallest.assignments == {"customer_volume":1800,"variable_cost":350}
        assert search.smallest.violations["goal_0"] == 6000
        assert search.worst["goal_0"].violations["goal_0"] == 255000
        assert search.verified_interactions == 5
        assert {(t.variable,t.passing,t.failing,t.adjacent_ticks) for t in search.transitions} == {
            ("variable_cost",380,385,True), ("customer_volume",1825,1800,True)}
        assert comparison.consumed == 576
        def profit(x,discount):
            return (800*(1-discount)-x["variable_cost"])*x["customer_volume"]-400000
        for r in rows:
            assert r.original.tests["goal_0"].actual==profit(r.inputs,Decimal(".15"))
        observed={}
        sample={(r.inputs["variable_cost"],r.inputs["customer_volume"]):r.original.status for r in rows}
        assert sum(c != 350 and n != 2000 and status=="FAIL" and
                   sample.get((350,n))=="PASS" and sample.get((c,2000))=="PASS"
                   for (c,n),status in sample.items())==5
        for a in comparison.evaluated:
            rate=a.mutation.changes["discount_rate"][1]
            observed[rate]=(len(a.repaired),len(a.remaining),len(a.broken))
            for env,outcome in zip(comparison.environments,a.rows,strict=True):
                assert outcome.tests["goal_0"].actual==profit(env.inputs,rate)
        assert observed == {Decimal("0"):(37,2,0),Decimal(".05"):(35,4,0),
                            Decimal(".10"):(26,13,0),Decimal(".20"):(0,39,34),Decimal(".25"):(0,39,50)}
        replay=lab.replay(search.smallest.point)
        assert replay.smallest.actuals==search.smallest.actuals
        md,raw=executive(lab)
        result=json.loads(raw)
        assert result["Decision"]["brief"]["classification"]=="hypothetical"
        assert result["Observed vulnerabilities"]["evaluations"]==96
        assert len(result["Latest alternatives"]["alternatives"])==5
        assert "260000" in md and "hypothetical" in md
        assert result["Decision"]["selected"] is None
        assert result["Approved assumptions"] and result["Latest baseline"]["status"]=="PASS"
        assert len(result["Observed vulnerabilities"]["boundaries"])==2
        assert len(lab.events("comparison"))==1 and lab.events("counterexample")
        assert len(names())==2
