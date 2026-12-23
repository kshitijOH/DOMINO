"""Offline rejection diagnostics. Every SDK send is intercepted below the guard."""
import json
from unittest.mock import patch

import httpx2
import pytest
from pydantic import SecretStr

from domino.config import Settings
from domino.generation.errors import DiscoveryError, Failure
from domino.generation.provider import MockProvider
from domino.generation.scenarios import PROMPT, ScenarioGemini, generate_scenarios
from domino.schemas.approval import Reviews
from scripts.demo_scenarios import SCENARIOS, reference

PRIVATE = "untrusted-sensitive-text"


@pytest.fixture
def data():
    return json.loads(SCENARIOS.read_text())


def run(provider):
    _, discovery = reference()
    return generate_scenarios(discovery, provider, Reviews(), fixture=True, allow_repair=False)


def rejected(raw):
    provider = MockProvider(raw, SCENARIOS.read_text())
    with pytest.raises(DiscoveryError) as failure:
        run(provider)
    assert failure.value.reason == Failure.INVALID_FIRST
    assert failure.value.requests == 1 and provider.calls == [False]
    assert failure.value.__context__ is None
    assert PRIVATE not in str(failure.value)
    return failure.value.detail


@pytest.mark.parametrize("raw,expected", [
    ("", "empty_response"), (" \n", "no_text"),
    ('{"scenarios":', "json_parse at $: syntax"),
    ('{"x":1,"x":2}', "duplicate_key"),
    ("[]", "provider_schema at $: expected_object"),
    ("{}", "$.scenarios: missing"),
    ("x" * 65537, "response_too_large"),
    (json.dumps({PRIVATE: 1, "scenarios": [], "interactions": []}), "$: unexpected_field"),
])
def test_safe_categories(raw, expected):
    assert expected in rejected(raw)


@pytest.mark.parametrize("path,value,stage,code", [
    ("category", "baseline", "provider_schema", "invalid_enum"),
    ("identifier", "Bad id", "domain_schema", "string_pattern_mismatch"),
    ("links.0.identifier", "splitting_0", "reference", "duplicate_link_id"),
    ("impact", PRIVATE, "provider_schema", "invalid_enum"),
    ("links.0.direction", "positive", "provider_schema", "invalid_enum"),
    ("links.0.delay", None, "provider_schema", "expected_string"),
    ("links.0.reasoning", "", "domain_schema", "string_too_short"),
    ("constraints.0", PRIVATE, "reference", "unknown_reference"),
    ("evidence_refs.0", PRIVATE, "reference", "unknown_reference"),
    ("links.0.cause", PRIVATE, "reference", "unresolved_cause"),
    ("links.0.effect", PRIVATE, "reference", "unknown_effect"),
    ("links.0.effect", "decision", "causal_graph", "feedback_to_root_or_self"),
    ("links.0.delay", "long_term", "causal_graph", "inconsistent_delay"),
    ("category", "indirect_consequence", "causal_graph", "invalid_depth"),
])
def test_located_error(data, path, value, stage, code):
    obj = data["scenarios"][0]
    *parts, key = path.split(".")
    for part in parts:
        obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    obj[int(key) if isinstance(obj, list) else key] = value
    detail = rejected(json.dumps(data))
    assert stage in detail and "$.scenarios[0]" in detail and code in detail


@pytest.mark.parametrize("field", ["evidence_status", "human_approved", PRIVATE])
def test_disallowed_claims_and_keys(data, field):
    data["scenarios"][0]["links"][0][field] = PRIVATE
    assert "$.scenarios[0].links[0]: unexpected_field" in rejected(json.dumps(data))


def test_missing_link_field(data):
    del data["scenarios"][0]["links"][0]["assumption_key"]
    assert "$.scenarios[0].links[0].assumption_key: missing" in rejected(json.dumps(data))


def test_cycle(data):
    links = data["scenarios"][1]["links"]
    links.append(dict(links[0], identifier="feedback", cause="aov", effect="order_splitting"))
    assert "causal_graph at $.scenarios[1].links: feedback_cycle" in rejected(json.dumps(data))


def test_unknown_nomination(data):
    data["interactions"][0]["left"] = "unknown"
    assert "reference at $.interactions[0].left: unknown_scenario_id" in rejected(json.dumps(data))


def test_invalid_nomination_not_silently_skipped(data):
    data["scenarios"][0]["constraints"] = ["c2"]
    assert "causal_graph at $.interactions[0]: incompatible_compound" in rejected(json.dumps(data))


def test_example_is_valid():
    example = next(line for line in PROMPT.splitlines() if line.startswith('{"scenarios"'))
    result = run(MockProvider(example))
    assert result.scenarios[1].changes[0].variable == "orders"
    assert result.scenarios[1].changes[0].value is None
    assert Reviews().status(result.scenarios[1]) == "pending"


def sdk_run(text, finish="STOP", status=200):
    provider = ScenarioGemini(Settings(api_key=SecretStr("offline-only-key"), model="test-model"))

    def respond(request):
        body = json.loads(request.content)
        context = json.loads(body["contents"][0]["parts"][0]["text"])
        assert "orders" in context["reference_ids"]["evidence_refs"]
        assert "contribution" in context["reference_ids"]["metrics"]
        assert "c0" in context["reference_ids"]["constraints"]
        assert body["generationConfig"]["responseJsonSchema"]["properties"]["scenarios"]
        payload = {
            "candidates": [{"finishReason": finish, "content": {"parts": [{"text": text}]}}],
            "usageMetadata": {"promptTokenCount": 52, "candidatesTokenCount": 12,
                              "totalTokenCount": 64},
        }
        if status != 200:
            payload = {"error": {"code": status, "message": PRIVATE + " offline-only-key"}}
        return httpx2.Response(status, request=request, json=payload)

    with patch.object(httpx2.Client, "_send_single_request", side_effect=respond) as send:
        try:
            return run(provider)
        finally:
            assert send.call_count == 1


@pytest.mark.parametrize("text,finish,stage", [
    ("", "STOP", "empty_response"),
    ('{"scenarios":', "MAX_TOKENS", "truncated_response"),
    (SCENARIOS.read_text(), "MAX_TOKENS", "truncated_response"),
    ('{"x":"é' + PRIVATE, "STOP", "json_parse"),
    ("{}", "STOP", "provider_schema"),
    (" ", "SAFETY", "incomplete_candidate"),
])
def test_response_metadata(text, finish, stage, caplog):
    with pytest.raises(DiscoveryError) as failure:
        sdk_run(text, finish)
    message = str(failure.value)
    assert stage in message and f"bytes={len(text.encode())}" in message
    assert f"finish={finish}" in message and "total_token_count=64" in message
    assert "prompt_token_count=52" in message and "candidates_token_count=12" in message
    assert PRIVATE not in message + caplog.text
    assert failure.value.requests == 1 and failure.value.__context__ is None


@pytest.mark.parametrize("status", [400, 401, 429, 503])
def test_http_category(status, caplog):
    with pytest.raises(DiscoveryError) as failure:
        sdk_run("", status=status)
    assert f"provider_http status={status}" in str(failure.value)
    for marker in (PRIVATE, "offline-only-key"):
        assert marker not in str(failure.value) + caplog.text
    assert failure.value.requests == 1


def test_complete_transformation():
    result = sdk_run(SCENARIOS.read_text())
    assert len(result.scenarios) == 11 and result.requests == 1
    assert len({item.category for item in result.scenarios}) == 8
    assert all(Reviews().status(item) == "pending" for item in result.scenarios)


def test_cross_scenario_collision_reports_both_locations(data):
    data["scenarios"][0]["identifier"] = data["scenarios"][1]["identifier"]
    detail = rejected(json.dumps(data))
    assert "$.scenarios[0].identifier" in detail and "$.scenarios[1].identifier" in detail


def test_metadata_does_not_echo_unknown_values():
    from types import SimpleNamespace

    from domino.generation.errors import ResponseInfo

    fake = SimpleNamespace(candidates=[SimpleNamespace(finish_reason=PRIVATE)],
                           usage_metadata=SimpleNamespace(total_token_count=PRIVATE))
    info = ResponseInfo(fake, PRIVATE)
    assert info.finish == "UNKNOWN" and info.tokens == {}
    assert PRIVATE not in str(info)
