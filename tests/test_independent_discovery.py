"""Invented wire fixtures only. No rejected live payload is available."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from google import genai
from pydantic import SecretStr

from domino.config import Settings
from domino.engine.interpreter import evaluate
from domino.engine.semantics import CompilationError
from domino.generation.errors import DiscoveryError
from domino.generation.gemini_schema import response_schema, to_draft_json
from domino.lab import discovery
from domino.lab.configuration import configuration, proposal_revision
from domino.lab.workspace import Lab, create
from domino.persistence import storage
from domino.persistence.history import History


def garment():
    return ("monthly_profit", "INR", 150000, 200000,
            {"discount_rate": (.20, "ratio"), "selling_price": (1500, "INR/units"),
             "unit_cost": (800, "INR/units"), "monthly_sales": (1000, "units"),
             "fixed_expenses": (200000, "INR")},
            [dict(id="profit", operator="-", left="gross", right="fixed_expenses"),
             dict(id="gross", operator="*", left="margin", right="monthly_sales"),
             dict(id="margin", operator="-", left="price", right="unit_cost"),
             dict(id="price", operator="*", left="selling_price", right="rate"),
             dict(id="rate", operator="-", left="one", right="discount_rate"),
             dict(id="one", constant=1)])


def gap(name, unit):
    return dict(identifier=name, description="Unknown", unit=unit, evidence_status="ai_hypothesis")


def example(case):
    target, unit, threshold, _, inputs, nodes = case
    facts = [dict(identifier=k, description=k, value=v, unit=u, source="Hypothetical")
             for k, (v, u) in inputs.items()]
    rule = dict(identifier="goal", target_metric=target, operator=">=", threshold=threshold,
                unit=unit, statement="Maintain minimum " + target, scenario_scope="all",
                origin="user_provided", evidence_refs=["Hypothetical target"])
    plan = dict(identifier="trial", origin="user_provided", models=[], assumptions=[], bounds=[],
                gaps=[gap(target, unit), gap("unrelated", "ratio")], requirements=[rule],
                original=dict(decision="Consider a change to " + target, facts=facts))
    wire = {k: [] for k in response_schema()["properties"]}
    wire.update(summary="Synthetic", objectives=["Meet target"], models=[dict(
        identifier="formula", version="1", output_metric=target,
        nodes=nodes + [dict(id=k, variable=k) for k in inputs])])
    return json.dumps(dict(title="Independent", classification="hypothetical", plan=plan)), wire


@pytest.fixture
def isolated(monkeypatch):
    storage.location("probe")
    with TemporaryDirectory(dir=storage.DATA) as path:
        monkeypatch.setattr(storage, "DATA", Path(path))
        with patch.object(genai, "Client") as factory:
            monkeypatch.setattr(discovery, "load_settings", lambda: Settings(
                api_key=SecretStr("synthetic-placeholder"), model="offline"))
            yield factory.return_value.__enter__.return_value.models.generate_content


def respond(call, wire):
    call.return_value = SimpleNamespace(text=json.dumps(wire),
        candidates=[SimpleNamespace(finish_reason="STOP")],
        usage_metadata=SimpleNamespace(total_token_count=123))


@pytest.mark.parametrize("case", [
    garment(),
    ("net_energy", "kWh", 10, 18, {"generated": (23, "kWh"), "loss": (5, "kWh")},
     [dict(id="root", operator="-", left="generated", right="loss")]),
    ("places", "seats", 40, 48, {"main": (30, "seats"), "annex": (18, "seats")},
     [dict(id="root", operator="+", left="main", right="annex")]),
])
def test_pending_revision(isolated, case):
    target, unit, _, expected, inputs, _ = case
    document, wire = example(case)
    respond(isolated, wire)
    forward = to_draft_json(json.dumps(wire))
    wire["models"][0]["nodes"].reverse()
    assert to_draft_json(json.dumps(wire)) == forward
    name = create(document=document)
    with History(name) as db:
        lab = Lab.load(db)
        payload = discovery.preview(lab)
        assert json.loads(payload)["requested_outputs"] == [dict(output_metric=target, unit=unit)]
        batch, = discovery.generate(lab, expected=payload)
        assert isolated.call_count == 1 and isolated.call_args.kwargs["contents"] == payload
        model, = batch.draft.models
        assert lab.status(lab.root, model) == "pending"
        # Low-level interpreter oracle, never an authorized business execution.
        assert evaluate(model, {k: v for k, (v, _) in inputs.items()}).value == expected
        edits = json.dumps([dict(model=model.model_dump(mode="json"), unit=unit)])
        revision = proposal_revision(lab, batch.draft, edits)
        child = create(document=revision, parent=lab.root)
        assert Lab.load(db).plan == configuration(document)[0]
    with History(child) as db:
        new = Lab.load(db)
        assert new.plan.original == lab.plan.original
        assert new.plan.requirements == lab.plan.requirements
        assert [g.identifier for g in new.plan.gaps] == ["unrelated"]
        assert new.plan.origin == "ai_hypothesis"
        assert new.status(new.root, model) == "pending"
        with pytest.raises(CompilationError):
            new.baseline()
    if target == "monthly_profit":
        with pytest.raises(CompilationError, match="incompatible_addition"):
            configuration(revision.replace("INR/units", "INR"))


@pytest.mark.parametrize("problem,detail", [
    ("missing", "models[0].nodes[0].left: unknown_child"),
    ("duplicate", "nodes[1].id: duplicate_node_id"),
    ("cycle", "nodes: cycle"),
    ("reuse", "nodes: disconnected_expression"),
    ("operator", "nodes[0].operator: unsupported_operator"),
    ("inline", "nodes[0].left: unknown_child"),
    ("extra", "nodes[0]: unexpected_field"),
    ("variable", "models[0].expression: unknown_variable"),
    ("shadow", "models[0].output_metric: output_shadows_input"),
    ("gap", "models[0].output_metric: output_shadows_input"),
    ("output", "models[1].output_metric: duplicate_output"),
    ("identifier", "models[0].identifier: duplicate_identifier"),
])
def test_safe_failure_no_receipt(isolated, problem, detail):
    document, wire = example(garment())
    model = wire["models"][0]
    nodes = model["nodes"]
    private = "untrusted_content"
    if problem == "missing":
        nodes[0]["left"] = private
    elif problem == "duplicate":
        nodes[1]["id"] = nodes[0]["id"]
    elif problem == "cycle":
        nodes[0]["id"] = "loop"
        nodes[0]["left"] = "loop"
    elif problem == "reuse":
        nodes[0]["right"] = nodes[0]["left"]
    elif problem == "operator":
        nodes[0]["operator"] = private
    elif problem == "inline":
        nodes[0]["left"] = {"variable": private}
    elif problem == "extra":
        nodes[0][private] = True
    elif problem == "variable":
        nodes[-1]["variable"] = private
    elif problem == "shadow":
        model["output_metric"] = "unit_cost"
    elif problem == "gap":
        wire["missing"].append(gap("monthly_profit", "INR"))
    elif problem == "output":
        wire["models"].append(dict(model, identifier="second"))
    else:
        model["identifier"] = "unit_cost"
    respond(isolated, wire)
    with History(create(document=document)) as db:
        lab = Lab.load(db)
        with pytest.raises(DiscoveryError) as failure:
            discovery.generate(lab)
        assert isolated.call_count == failure.value.requests == 1
        message = failure.value.detail
        assert detail in message and private not in message
        assert "bytes=" in message and "finish=STOP total_token_count=123" in message
        assert not list(lab.proposals())


@pytest.mark.parametrize("mode", ["tree", "shared", "cycle"])
def test_studio_synthetic_clothing_revision(isolated, mode):
    from streamlit.testing.v1 import AppTest

    document, wire = example(garment() if mode == "tree" else shared_retail())
    if mode == "cycle":
        wire["models"][0]["nodes"][3]["left"] = "profit"
    respond(isolated, wire)
    parent = create(document=document)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=30)
    app.session_state.workspace = parent
    app.session_state.page = "Decision Studio"
    app.run()
    # The SDK is replaced by a local double throughout this test.
    for label in ("Discover mathematical models · live Gemini", "Prepare proposal revision"):
        next(b for b in app.button if b.label == label).click().run()
        if mode == "cycle":
            assert app.error and not app.success and not app.exception
            assert any("reference at $.models[0].nodes: cycle" in field.value for field in app.text)
            assert isolated.call_count == 1 and app.session_state.workspace == parent
            with History(parent) as db:
                assert not list(Lab.load(db).proposals())
            return
        assert not app.exception and not app.error
    assert isolated.call_count == 1
    assert app.session_state.workspace != parent
    with History(app.session_state.workspace) as db:
        child = Lab.load(db)
        entry, = child.plan.models
        assert entry.unit == "INR" and entry.model.output_metric == "monthly_profit"
        assert child.status(child.root, entry.model) == "pending"
        with pytest.raises(CompilationError):
            child.baseline()
        assert [g.identifier for g in child.plan.gaps] == ["unrelated"]


def shared_retail():
    # Synthetic price minus the discount amount. The same price leaf is used twice.
    *fields, nodes = garment()
    nodes[3:] = [dict(id="price", operator="-", left="selling_price", right="discount"),
                 dict(id="discount", operator="*", left="selling_price", right="discount_rate")]
    return (*fields, nodes)


@pytest.mark.parametrize("case", [
    shared_retail(),
    ("energy", "kWh", 50, 72, {"generated": (23, "kWh"), "loss": (5, "kWh")},
     [dict(id="four", operator="+", left="pair", right="pair"),
      dict(id="pair", operator="+", left="net", right="net"),
      dict(id="net", operator="-", left="generated", right="loss")]),
    ("places", "seats", 25, 30, {"row": (10, "seats")},
     [dict(id="total", operator="*", left="row", right="three"),
      dict(id="three", operator="+", left="two", right="one"),
      dict(id="two", operator="+", left="one", right="one"), dict(id="one", constant=1)]),
])
def test_shared_matches_explicit_tree(case):
    from domino.schemas.discovery import Draft

    document, wire = example(case)
    nodes = wire["models"][0]["nodes"]
    index = {n["id"]: n for n in nodes}
    expanded = []

    def copy_node(key):
        node = index[key].copy()
        for side in ("left", "right"):
            if side in node:
                node[side] = copy_node(node[side])
        node["id"] = str(len(expanded))
        expanded.append(node)
        return node["id"]

    copy_node(nodes[0]["id"])
    def convert():
        return Draft.model_validate_json(to_draft_json(json.dumps(wire))).models[0]
    model = convert()
    wire["models"][0]["nodes"] = expanded
    assert model == convert()
    plan = configuration(document)[0]
    inputs = {f.identifier: f.value for f in plan.original.facts}
    value = evaluate(model, inputs).value
    assert value == case[3]
    if case[0] == "monthly_profit":
        assert int(plan.requirements[0].threshold) == 150000
        assert value - 150000 == 50000
        for rate, price, cost, units, fixed in [(0, 800, 300, 200, 1500), (.5, 700, 500, 300, 10000)]:
            actual = evaluate(model, dict(discount_rate=rate, selling_price=price,
                unit_cost=cost, monthly_sales=units, fixed_expenses=fixed)).value
            assert actual == (price * (1-rate) - cost) * units - fixed
