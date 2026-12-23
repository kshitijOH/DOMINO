import json

import pytest
from pydantic import ValidationError

from domino.generation.budget import Budget
from domino.generation.discovery import MAX_OUTPUT, discover
from domino.generation.errors import DiscoveryError, Failure
from domino.generation.provider import MockProvider
from domino.schemas.discovery import DiscoveryInput


def test_discover(original, raw):
    result = discover(original, MockProvider(raw))
    assert result.original == original
    assert [(f.value, f.source) for f in result.original.facts][2] == (
        1000, "/decision/variables/2/value")
    assert [f.value for f in result.original.facts] == [
        10000, 14000, 1000, .25, 60, 60, 2500000, 1000000, 15000]
    assert len(result.draft.missing) == 4
    assert all(g.value is None for g in result.draft.missing)
    assert result.draft.models[2].references() == {"orders", "orders_limit"}
    assert result.requests == 1
    assert "2660000" not in result.model_dump_json()


def test_prose_only(payload):
    payload["models"] = [dict(identifier="share", version="1", output_metric="ratio",
                              expression=dict(kind="variable", identifier="order_splitting"))]
    payload["missing"][0]["estimate"] = .4
    result = discover(DiscoveryInput(decision="Offer free delivery?"),
                      MockProvider(json.dumps(payload)))
    assert not result.original.facts
    assert result.draft.missing[0].value is None
    assert result.draft.missing[0].evidence_status == "ai_hypothesis"


@pytest.mark.parametrize("path,value", [
    ("approval", True),
    ("assumptions.0.human_approved", False),
    ("proposed_bounds.0.approved", True),
    ("proposed_bounds.0.variable", "unknown"),
    ("proposed_bounds.0.bounds.lower", 5),
    ("models.0.approved", True),
    ("models.0.expression.operator", "^"),
    ("models.0.expression.left.identifier", "unknown"),
    ("models.0.expression.right", "print(1)"),
    ("models.0.output_metric", "orders"),
    ("missing.0.identifier", "aov"),
    ("missing.0.value", 42),
    ("missing.0.estimate", float("inf")),
    ("assumptions.0.evidence_status", "evidence_supported"),
    ("missing.0.evidence_status", "calculated"),
    ("missing.0.evidence_status", "user_provided"),
    ("warnings", ["x"] * 33),
    ("facts", []),
])
def test_invalid_draft(path, value, payload, original):
    obj = payload
    *parts, key = path.split(".")
    for part in parts:
        obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    obj[key] = value
    bad = json.dumps(payload)
    provider = MockProvider(bad, bad)
    with pytest.raises(DiscoveryError) as error:
        discover(original, provider)
    assert error.value.reason == Failure.INVALID
    assert error.value.requests == 2
    assert provider.calls == [False, True]


@pytest.mark.parametrize("bad", ["invalid", '{"summary":"a","summary":"b"}', " " * MAX_OUTPUT])
def test_repair(bad, raw, original):
    provider = MockProvider(bad + raw, raw)
    assert discover(original, provider).requests == 2
    assert provider.calls == [False, True]


def test_budget():
    budget = Budget()
    budget.charge()
    budget.charge()
    with pytest.raises(DiscoveryError) as error:
        budget.charge()
    assert error.value.reason == Failure.BUDGET


def test_input_limits(original):
    with pytest.raises(ValidationError):
        DiscoveryInput(decision="x" * 16385)
    with pytest.raises(ValidationError):
        DiscoveryInput(decision="test", facts=original.facts * 2)


def test_duplicate_key(raw, original):
    ambiguous = '{"summary":"other",' + raw[1:]
    assert discover(original, MockProvider(ambiguous, raw)).requests == 2


def test_depth_limit(payload, original, raw):
    expr = payload["models"][0]["expression"]
    for _ in range(16):
        expr = dict(kind="binary", operator="+", left=expr, right=dict(kind="constant", value=1))
    payload["models"][0]["expression"] = expr
    assert discover(original, MockProvider(json.dumps(payload), raw)).requests == 2
