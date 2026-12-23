import json
import re

from domino.config import Settings

from .discovery import MAX_OUTPUT
from .errors import DiscoveryError, Failure, ResponseInfo
from .gemini_schema import response_schema, to_draft_json
from .prompts import REPAIR, SYSTEM


_LOCATION = re.compile(
    r"(?:generation_config|generationConfig|contents|systemInstruction|system_instruction|model)"
    r"(?:\[\d{1,3}\])?(?:\.(?:responseJsonSchema|response_json_schema|responseSchema|"
    r"response_schema|responseMimeType|response_mime_type|properties|items|type|required|"
    r"enum|anyOf|any_of|suggestions|questions|additionalProperties|parts|text|kind|name|"
    r"unit|value|role|operator|evidence|detail)(?:\[\d{1,3}\])?){0,14}", re.ASCII)


def _http_detail(code, details):
    """Never forward provider prose, arbitrary paths or ErrorInfo metadata."""
    result = [f"provider_http status={code}"]
    error = details.get("error") if isinstance(details, dict) else None
    if not isinstance(error, dict):
        return result[0]
    status = error.get("status")
    if status in ("INVALID_ARGUMENT", "PERMISSION_DENIED", "RESOURCE_EXHAUSTED",
                  "UNAVAILABLE", "UNAUTHENTICATED", "NOT_FOUND", "INTERNAL",
                  "FAILED_PRECONDITION", "DEADLINE_EXCEEDED"):
        result.append(f"category={status}")
    entries = error.get("details")
    for entry in entries[:8] if isinstance(entries, list) else ():
        if not isinstance(entry, dict):
            continue
        reason = entry.get("reason")
        if reason in ("API_KEY_INVALID", "SERVICE_DISABLED", "RATE_LIMIT_EXCEEDED",
                      "API_KEY_SERVICE_BLOCKED", "BILLING_DISABLED"):
            result.append(f"reason={reason}")
        violations = entry.get("fieldViolations")
        for issue in violations[:3] if isinstance(violations, list) else ():
            path = issue.get("field") if isinstance(issue, dict) else None
            if isinstance(path, str) and len(path) <= 180 and _LOCATION.fullmatch(path):
                result.append(f"field={path}")
    return " ".join(result[:5])


class GeminiProvider:
    instruction = SYSTEM
    repair_hint = REPAIR
    schema = staticmethod(response_schema)
    normalize = staticmethod(to_draft_json)

    def __init__(self, settings: Settings):
        if (not settings.api_key or not settings.api_key.get_secret_value().strip()
                or not re.fullmatch(r"[a-zA-Z0-9._-]{1,128}", settings.model or "")
                or settings.api_key.get_secret_value() in settings.model):
            raise DiscoveryError(Failure.CONFIG)
        self._settings = settings
        self.response_info = None

    def generate(self, data: str, *, repair: bool) -> str:
        from google import genai
        from google.genai import types
        from httpx2 import TimeoutException

        self.response_info = None
        detail = ""
        key = self._settings.api_key.get_secret_value()
        if key in data:
            raise DiscoveryError(Failure.CONFIG)
        sent = False

        def guard(request):
            nonlocal sent
            if (sent or request.method != "POST" or request.url.scheme != "https"
                    or request.url.host != "generativelanguage.googleapis.com"
                    or not request.url.path.endswith(f"/models/{self._settings.model}:generateContent")):
                raise DiscoveryError(Failure.BUDGET)
            sent = True

        options = types.HttpOptions(
            timeout=30000, retry_options=types.HttpRetryOptions(attempts=1),
            base_url="https://generativelanguage.googleapis.com",
            client_args={"trust_env": False, "follow_redirects": False,
                         "event_hooks": {"request": [guard]}},
        )
        config = types.GenerateContentConfig(
            system_instruction=self.instruction + (self.repair_hint if repair else ""),
            response_mime_type="application/json", response_json_schema=self.schema(),
            max_output_tokens=8192, candidate_count=1,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        try:
            with genai.Client(api_key=key, vertexai=False, http_options=options) as client:
                response = client.models.generate_content(
                    model=self._settings.model, contents=data, config=config
                )
                text = response.text or ""
                self.response_info = ResponseInfo(response, text)
                if self.response_info.size > MAX_OUTPUT:
                    return ""
                if "\\u" in text:
                    try:
                        decoded = json.dumps(json.loads(text), ensure_ascii=False)
                    except (ValueError, RecursionError):
                        decoded = ""
                    if key in decoded:
                        raise DiscoveryError(Failure.PROVIDER)
                if key not in text:
                    return text
                failure = Failure.PROVIDER
        except (TimeoutError, TimeoutException):
            failure = Failure.TIMEOUT
        except Exception as exc:
            code = getattr(exc, "code", None)
            if type(code) is int and 300 <= code <= 599:
                detail = _http_detail(code, getattr(exc, "details", None))
            if code == 400 and "API_KEY_INVALID" in str(exc):
                code = 401
            failure = {401: Failure.AUTH, 403: Failure.AUTH, 429: Failure.LIMIT,
                       408: Failure.TIMEOUT, 504: Failure.TIMEOUT}.get(code, Failure.PROVIDER)
        raise DiscoveryError(failure, detail=detail)
