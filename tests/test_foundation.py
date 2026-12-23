import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from domino.config import load_settings
from domino.schemas.decision_test import Specification


@pytest.fixture
def data():
    return json.loads(Path("examples/free_delivery.json").read_text())


def validate(data):
    return Specification.model_validate_json(json.dumps(data))


def test_reference(data):
    spec = validate(data)
    assert [s.hypothetical_outputs["contribution"] for s in spec.scenarios] == [
        2660000, 2135000, 2415000]
    assert [(t.target_metric, t.operator, t.threshold) for t in spec.tests] == [
        ("contribution", ">=", 2500000), ("delivery_expenditure", "<=", 1000000),
        ("orders", "<=", 15000)]
    assert spec.models[0].references() == {"orders", "aov", "margin", "delivery_cost"}


def test_missing(data):
    del data["decision"]["variables"][0]["value"]
    var = validate(data).decision.variables[0]
    assert var.value is None and var.approved_bounds is None


@pytest.mark.parametrize("path,value", [
    ("decision.description", "  "),
    ("decision.extra", 1),
    ("decision.variables.0.value", "10"),
    ("decision.variables.0.value", True),
    ("decision.variables.0.value", float("inf")),
    ("decision.variables.0.identifier", " orders "),
    ("decision.variables.0.evidence_status", "verified"),
    ("decision.variables.0.approved_bounds", {"lower": 2, "upper": 1}),
    ("decision.variables.0.approved_bounds", {"lower": 0, "upper": 10}),
    ("decision.assumptions.0.human_approved", True),
    ("models.0.expression.left.identifier", "unknown"),
    ("models.0.expression.right", {"kind": "binary"}),
    ("models.0.expression.operator", "**"),
    ("models.0.expression", {"kind": "call"}),
    ("models.0.output_metric", "orders"),
    ("tests.0.threshold", float("nan")),
    ("tests.0.operator", "="),
    ("tests.0.identifier", "orders"),
    ("tests.0.target_metric", "profit"),
    ("tests.0.scenario_scope", "invalid"),
    ("scenarios.0.overrides.unknown", 1),
])
def test_invalid(data, path, value):
    obj = data
    *parts, key = path.split(".")
    for part in parts:
        obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    obj[key] = value
    with pytest.raises(ValidationError):
        validate(data)


@pytest.mark.parametrize("balanced,levels", [(True, 6), (False, 15)])
def test_tree_limits(data, balanced, levels):
    leaf = tree = {"kind": "constant", "value": 1}
    for level in range(levels + 1):
        tree = dict(kind="binary", operator="/", left=tree,
                    right=tree if balanced else leaf)
        data["models"][0]["expression"] = tree
        if level == levels - 1:
            validate(data)
    with pytest.raises(ValidationError, match="expression exceeds limits"):
        validate(data)


def test_optional(monkeypatch):
    monkeypatch.setattr(Path, "is_file", lambda self: False)
    for key in ("GEMINI_MODEL", "GEMINI_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    settings = load_settings()
    assert settings.api_key is None and settings.model is None


def test_redaction(monkeypatch, capsys):
    monkeypatch.setenv("GEMINI_API_KEY", "private-token")
    monkeypatch.setenv("GEMINI_MODEL", "sample")
    settings = load_settings()
    assert settings.model == "sample" and settings.api_key
    assert "private-token" not in repr(settings) + settings.model_dump_json()
    assert capsys.readouterr() == ("", "")
