"""Intercept the official SDK below its request hooks. Never load live settings."""
import json
from unittest.mock import patch

import httpx2
import pytest
from pydantic import SecretStr

from domino.config import Settings
from domino.generation.errors import DiscoveryError, Failure
from domino.generation.scenarios import ScenarioGemini, generate_scenarios, scenario_schema
from domino.schemas.approval import Reviews
from scripts.demo_scenarios import SCENARIOS, reference


@pytest.fixture
def provider():
    return ScenarioGemini(Settings(api_key=SecretStr("scenario-test-secret"), model="test-model"))


def test_scenario_sdk(provider):
    _, source = reference()

    def respond(request):
        body = json.loads(request.content)
        assert body["generationConfig"]["responseJsonSchema"] == scenario_schema()
        assert "business hypotheses" in body["systemInstruction"]["parts"][0]["text"]
        data = json.loads(body["contents"][0]["parts"][0]["text"])
        assert data["models"][0]["review"] == "pending"
        assert data["source"] == "hypothetical_fixture"
        assert "hypothetical_outputs" not in request.content.decode()
        assert "scenario-test-secret" not in request.content.decode()
        part = {"text": SCENARIOS.read_text()}
        return httpx2.Response(200, request=request,
                               json={"candidates": [{"content": {"parts": [part]}}]})

    with patch.object(httpx2.Client, "_send_single_request", side_effect=respond) as send:
        result = generate_scenarios(source, provider, Reviews(), fixture=True, allow_repair=False)
    assert result.requests == send.call_count == 1
    assert len(result.scenarios) == 11
    assert "scenario-test-secret" not in result.model_dump_json()


@pytest.mark.parametrize("status", [200, 307, 401, 429, 503, None])
def test_no_second_send_or_secret(provider, status, caplog):
    _, source = reference()

    def respond(request):
        if status is None:
            raise httpx2.ReadTimeout("scenario-test-secret")
        return httpx2.Response(status, request=request, headers={"Location": str(request.url)},
                               json={"candidates": [{"content": {"parts": [{"text": "{}"}]}}],
                                     "error": {"message": "scenario-test-secret"}})

    with patch.object(httpx2.Client, "_send_single_request", side_effect=respond) as send:
        with pytest.raises(DiscoveryError) as exc:
            generate_scenarios(source, provider, Reviews(), fixture=True, allow_repair=False)
    assert exc.value.requests == send.call_count == 1
    assert "scenario-test-secret" not in str(exc.value) + caplog.text
    if status is None:
        assert exc.value.reason == Failure.TIMEOUT
