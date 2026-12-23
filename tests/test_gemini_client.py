import json
from unittest.mock import patch

import httpx2
import pytest
from google import genai
from pydantic import SecretStr

from domino.config import Settings
from domino.generation.discovery import discover
from domino.generation.errors import DiscoveryError, Failure
from domino.generation.gemini_client import GeminiProvider

KEY = "offline-test-token"


@pytest.fixture
def provider():
    return GeminiProvider(Settings(api_key=SecretStr(KEY), model="test-model"))


def test_missing_key():
    with patch.object(genai, "Client") as client, pytest.raises(DiscoveryError) as error:
        GeminiProvider(Settings(model="test"))
    assert error.value.reason == Failure.CONFIG and error.value.requests == 0
    client.assert_not_called()


@pytest.mark.parametrize("code,reason", [
    (401, Failure.AUTH), (403, Failure.AUTH), (429, Failure.LIMIT),
    (500, Failure.PROVIDER), (None, Failure.TIMEOUT),
])
def test_sdk_failure(code, reason, original, provider, caplog):
    def respond(request, **kwargs):
        if code is None:
            raise httpx2.ReadTimeout(KEY)
        return httpx2.Response(code, request=request, json={"error": {"message": KEY, "code": code}})

    with patch.object(httpx2.Client, "send", side_effect=respond) as send:
        with pytest.raises(DiscoveryError) as error:
            discover(original, provider)
    assert send.call_count == 1
    assert error.value.requests == 1 and error.value.reason == reason
    assert error.value.__context__ is None
    assert KEY not in str(error.value) + caplog.text


def test_request_config(provider, original, raw, wire):
    with patch.object(genai, "Client") as factory:
        call = factory.return_value.__enter__.return_value.models.generate_content
        call.return_value.text = json.dumps(wire)
        result = discover(original, provider)
    options = factory.call_args.kwargs["http_options"]
    assert options.retry_options.attempts == 1 and options.timeout == 30000
    config = call.call_args.kwargs["config"]
    assert config.response_json_schema["properties"]["models"]
    assert config.response_mime_type == "application/json"
    assert call.call_args.kwargs["contents"] == original.model_dump_json()
    assert KEY not in result.model_dump_json()
    assert result.draft == type(result.draft).model_validate_json(raw)
    assert result.requests == 1


def test_echo_blocked(provider, original):
    with patch.object(genai, "Client") as factory:
        call = factory.return_value.__enter__.return_value.models.generate_content
        call.return_value.text = KEY
        with pytest.raises(DiscoveryError) as error:
            discover(original, provider)
        assert error.value.reason == Failure.PROVIDER
        assert call.call_count == 1


def test_repair_transport_failure(provider, original):
    with patch.object(genai, "Client") as factory:
        call = factory.return_value.__enter__.return_value.models.generate_content
        from types import SimpleNamespace
        call.side_effect = [SimpleNamespace(text="{}"), TimeoutError(KEY)]
        with pytest.raises(DiscoveryError) as error:
            discover(original, provider)
        assert error.value.reason == Failure.TIMEOUT
        assert call.call_count == error.value.requests == 2
        assert "Regenerate" in call.call_args.kwargs["config"].system_instruction


def test_escaped_key(provider, original, raw):
    with patch.object(genai, "Client") as factory:
        call = factory.return_value.__enter__.return_value.models.generate_content
        call.return_value.text = raw.replace("Assess", r"\u006fffline-test-token")
        with pytest.raises(DiscoveryError) as error:
            discover(original, provider)
        assert error.value.reason == Failure.PROVIDER
