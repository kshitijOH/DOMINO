import json
from unittest.mock import patch

import httpx2
import pytest
from google import genai
from pydantic import SecretStr

from domino.config import Settings
from domino.generation.discovery import MAX_OUTPUT, discover
from domino.generation.errors import DiscoveryError, Failure
from domino.generation.gemini_client import GeminiProvider
from domino.generation.gemini_schema import response_schema, to_draft_json
from domino.schemas.approval import Reviews
from domino.schemas.discovery import Draft
from domino.schemas.model import MAX_DEPTH, MAX_NODES
from scripts import test_discovery as demo


@pytest.fixture
def settings():
    return Settings(api_key=SecretStr("offline-placeholder"), model="test-model")


def test_schema_complexity():
    schema = response_schema()
    encoded = json.dumps(schema, separators=(",", ":"))
    assert len(encoded.encode()) < 0.65 * 3618  # measured rejected projection
    for token in ("$defs", "$ref", "oneOf", "anyOf", "allOf", "maxItems",
                  "minItems", "minimum", "maximum"):
        assert token not in encoded
    assert set(schema["required"]) == set(Draft.model_fields)
    assert "nodes" in schema["properties"]["models"]["items"]["properties"]


def test_deterministic_round_trip(wire, raw):
    encoded = json.dumps(wire)
    result = to_draft_json(encoded)
    assert to_draft_json(encoded) == result
    assert Draft.model_validate_json(result) == Draft.model_validate_json(raw)


def chain(depth):
    nodes = [dict(id="v", variable="orders")]
    for i in range(1, depth):
        nodes += [dict(id=f"k{i}", constant=1),
                  dict(id=f"b{i}", operator="-", left=nodes[-1]["id"], right=f"k{i}")]
    return nodes


def test_depth_boundary_and_constant(wire):
    wire["models"][0]["nodes"] = chain(MAX_DEPTH)
    expr = Draft.model_validate_json(to_draft_json(json.dumps(wire))).models[0].expression
    assert expr.operator == "-" and expr.right.value == 1


@pytest.mark.parametrize("nodes", [
    [], None, [None], [{"id": "", "constant": 0}],
    [{"id": "x", "variable": "orders", "constant": 1}],
    [{"id": "x", "constant": 1}, {"id": "x", "constant": 2}],
    [{"id": "a", "constant": 1}, {"id": "b", "constant": 2}],
    [{"id": "a", "operator": "+", "left": "a", "right": "b"},
     {"id": "b", "operator": "+", "left": "a", "right": "a"}],
    chain(2)[:-1] + [dict(id="c", operator="+", left="v", right="unknown")],
    chain(2)[:-1] + [dict(id="c", operator="+", left="v", right="v")],
    chain(2)[:-1] + [dict(id="c", operator="**", left="v", right="k1")],
    chain(2) + [dict(id="d", operator="+", left="v")],
    chain(MAX_DEPTH + 1), [dict(id=str(i), constant=i) for i in range(MAX_NODES + 1)],
    [dict(id="a", constant=float("inf"))], [dict(id="v", variable="aov", approved=True)],
])
def test_bad_nodes(wire, nodes):
    wire["models"][0]["nodes"] = nodes
    with pytest.raises(ValueError):
        to_draft_json(json.dumps(wire))


@pytest.mark.parametrize("path,value", [
    ("models.0.nodes.0.variable", "undeclared"),
    ("models.0.nodes.0.variable", 12),
    ("models.0.identifier", "orders"),
    ("models.0.expression", {}),
    ("models.0.human_approved", False),
    ("assumptions.0.approved", True),
    ("assumptions.0.evidence_status", "evidence_supported"),
    ("missing.0.evidence_status", "calculated"),
    ("missing.0.value", 10),
    ("missing.0.estimate", float("nan")),
    ("missing.0.identifier", "aov"),
    ("proposed_bounds.0.variable", "unknown"),
    ("proposed_bounds.0.bounds.lower", 2),
    ("proposed_bounds.0.bounds.upper", float("-inf")),
    ("proposed_bounds.0.approved", True),
    ("questions", ["?"] * 33),
    ("review", "approved"),
])
def test_reject_untrusted_data(path, value, original, wire, settings):
    obj = wire
    *parts, key = path.split(".")
    for part in parts:
        obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    obj[key] = value
    with patch.object(genai, "Client") as factory:
        call = factory.return_value.__enter__.return_value.models.generate_content
        call.return_value.text = json.dumps(wire)
        with pytest.raises(DiscoveryError) as error:
            discover(original, GeminiProvider(settings), allow_repair=False)
        assert call.call_count == error.value.requests == 1
        assert error.value.reason == Failure.INVALID_FIRST


def test_preflight_limits(wire):
    raw = json.dumps(wire)
    for bad in ("{", '{"summary":"override",' + raw[1:], " " * MAX_OUTPUT + raw,
                json.dumps(dict(wire, models=wire["models"] * 3))):
        with patch("domino.generation.gemini_schema._tree") as build:
            with pytest.raises(ValueError):
                to_draft_json(bad)
            build.assert_not_called()


def test_sdk_wire_and_review(original, settings, wire):
    wire["missing"][0]["estimate"] = 0.1

    def respond(request):
        body = json.loads(request.content)
        assert body["generationConfig"]["responseJsonSchema"] == response_schema()
        part = {"text": json.dumps(wire)}
        return httpx2.Response(200, request=request,
                               json={"candidates": [{"content": {"parts": [part]}}]})

    with patch.object(httpx2.Client, "_send_single_request", side_effect=respond) as send:
        result = discover(original, GeminiProvider(settings), allow_repair=False)
    assert send.call_count == result.requests == 1
    assert result.original == original
    draft = result.draft
    assert draft.missing[0].estimate == 0.1
    assert all(g.value is None and g.evidence_status == "ai_hypothesis" for g in draft.missing)
    reviews = Reviews()
    assert all(reviews.status(p) == "pending"
               for p in (*draft.models, *draft.assumptions, *draft.proposed_bounds))
    assert reviews.trusted_bounds(draft.proposed_bounds[0]) is None


@pytest.mark.parametrize("status", [200, 307, 429, 503])
def test_live_cli_one_attempt(monkeypatch, settings, status):
    monkeypatch.setattr(demo, "load_settings", lambda: settings)
    monkeypatch.setattr("sys.argv", ["test_discovery", "--live"])

    def respond(request):
        return httpx2.Response(status, request=request, headers={"Location": str(request.url)},
                               json={"candidates": [{"content": {"parts": [{"text": "{}"}]}}]})

    with patch.object(httpx2.Client, "_send_single_request", side_effect=respond) as send:
        with pytest.raises(SystemExit) as exit_info:
            demo.main()
        assert exit_info.value.code == 1
        assert send.call_count == 1


def test_http_guard(settings, original):
    with patch.object(genai, "Client") as factory:
        call = factory.return_value.__enter__.return_value.models.generate_content
        call.return_value.text = "{}"
        GeminiProvider(settings).generate(original.model_dump_json(), repair=False)
    options = factory.call_args.kwargs["http_options"]
    assert options.client_args["follow_redirects"] is False
    guard, = options.client_args["event_hooks"]["request"]
    request = httpx2.Request("POST", options.base_url + "/v1beta/models/test-model:generateContent")
    guard(request)
    with pytest.raises(DiscoveryError):
        guard(request)


def test_full_tree(wire):
    nodes = [dict(id=str(i), variable="orders") for i in range(64)]
    for i in range(0, 126, 2):
        nodes.append(dict(id=str(len(nodes)), operator="+", left=str(i), right=str(i + 1)))
    assert len(nodes) == MAX_NODES
    wire["models"][0]["nodes"] = nodes
    assert Draft.model_validate_json(to_draft_json(json.dumps(wire))).models[0].references() == {"orders"}


def test_normal_repair(settings, original, wire):
    from types import SimpleNamespace

    with patch.object(genai, "Client") as factory:
        call = factory.return_value.__enter__.return_value.models.generate_content
        call.side_effect = [SimpleNamespace(text="{}"), SimpleNamespace(text=json.dumps(wire))]
        result = discover(original, GeminiProvider(settings))
    assert call.call_count == result.requests == 2
    assert "Regenerate" in call.call_args.kwargs["config"].system_instruction


def doubling(levels):
    nodes = [dict(id="0", variable="orders")]
    for i in range(levels):
        nodes.append(dict(id=str(i+1), operator="+", left=str(i), right=str(i)))
    return nodes[::-1]


def test_shared_exact_limit(wire):
    wire["models"][0]["nodes"] = doubling(6)
    tree = Draft.model_validate_json(to_draft_json(json.dumps(wire))).models[0].expression
    stack, seen = [tree], set()
    while stack:
        node = stack.pop()
        assert id(node) not in seen
        seen.add(id(node))
        if node.kind == "binary":
            stack.extend([node.left, node.right])
    assert len(seen) == MAX_NODES


def skew(depth):
    return [dict(id="0", constant=1)] + [
        dict(id=str(i), operator="-", left=str(i-1), right="0") for i in range(1, depth)]


@pytest.mark.parametrize("nodes,reason", [
    (doubling(7), "expanded_node_limit"),
    (doubling(MAX_NODES-1), "expanded_node_limit"),
    (skew(MAX_DEPTH+1), "expression_too_deep"),
    (doubling(1)+[dict(id="x", constant=2)], "disconnected_expression"),
    (doubling(1)+[dict(id="x", operator="-", left="0", right="0")], "disconnected_expression"),
    (doubling(1)+[dict(id="x", operator="+", left="x", right="0")], "cycle"),
    (doubling(1)+[dict(id="x", operator="+", left="y", right="0"),
                  dict(id="y", operator="-", left="0", right="x")], "cycle"),
    (doubling(1)+[dict(id="0", constant=3)], "duplicate_node_id"),
    (doubling(1)+[dict(id="x", operator="+", left="1", right="bad")], "unknown_child"),
    (doubling(1)+[dict(id="x", operator="^", left="1", right="1")], "unsupported_operator"),
    (doubling(1)+[dict(id="x", operator="+", left="1")], "right: missing"),
    (doubling(1)+[dict(id="x", operator="+", left="1", right="1", third="1")], "unexpected_field"),
])
def test_invalid_graph_never_expands(wire, nodes, reason):
    wire["models"][0]["nodes"] = nodes
    with patch("domino.generation.gemini_schema._expand") as expand:
        with pytest.raises(ValueError, match=reason):
            to_draft_json(json.dumps(wire))
        expand.assert_not_called()


def test_shared_constant_depth_limit(wire):
    wire["models"][0]["nodes"] = skew(MAX_DEPTH)
    Draft.model_validate_json(to_draft_json(json.dumps(wire)))


def test_shared_text_budget(wire):
    nodes = doubling(6)
    nodes[-1]["variable"] = "a"*2000
    wire["models"][0]["nodes"] = nodes
    with pytest.raises(ValueError, match="converted_response_too_large"):
        to_draft_json(json.dumps(wire))


def test_previous_valid_reuse_case(wire):
    wire["models"][0]["nodes"] = chain(2) + [dict(id="d", operator="+", left="v", right="b1")]
    tree = Draft.model_validate_json(to_draft_json(json.dumps(wire))).models[0].expression
    assert tree.left == tree.right.left and tree.left is not tree.right.left
