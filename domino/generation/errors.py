from enum import StrEnum


class Failure(StrEnum):
    CONFIG = "DOMINO requires GEMINI_API_KEY and a valid GEMINI_MODEL"
    AUTH = "authentication or permission denied"
    LIMIT = "rate limit or quota exhausted"
    TIMEOUT = "provider timeout"
    PROVIDER = "provider failed"
    INVALID_FIRST = "invalid structured output (repair disabled)"
    INVALID = "invalid structured output after repair"
    BUDGET = "request budget exhausted"


class DiscoveryError(Exception):
    def __init__(self, reason: Failure, requests: int = 0, detail: str = ""):
        self.reason = reason
        self.requests = requests
        self.detail = detail
        super().__init__(f"{detail} | {reason.value}" if detail else reason.value)


class ResponseInfo:
    """Allowlisted SDK metadata only. Do not retain candidates or request data."""

    def __init__(self, response, text):
        candidates = getattr(response, "candidates", None)
        reason = getattr(candidates[0], "finish_reason", None) if candidates else None
        reason = getattr(reason, "value", reason)
        if not isinstance(reason, str):
            reason = None
        self.finish = reason if reason in (
            "STOP", "MAX_TOKENS", "SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT",
            "SPII", "MALFORMED_RESPONSE", "OTHER", "FINISH_REASON_UNSPECIFIED",
        ) else ("UNKNOWN" if reason else None)
        self.size = len(text.encode())
        usage = getattr(response, "usage_metadata", None)
        self.tokens = {}
        for field in ("prompt_token_count", "candidates_token_count", "thoughts_token_count",
                      "total_token_count"):
            count = getattr(usage, field, None)
            if type(count) is int and 0 <= count < 10**9:
                self.tokens[field] = count

    def __str__(self):
        fields = {"bytes": self.size, "finish": self.finish, **self.tokens}
        return " ".join(f"{k}={v}" for k, v in fields.items() if v is not None)
