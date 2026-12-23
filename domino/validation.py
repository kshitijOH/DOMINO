"""Validation locations must come from local schema fields and array indices only."""
from pydantic import ValidationError


class InvalidOutput(ValueError):
    def __init__(self, stage: str, path: str, code: str):
        # Never pass a provider-supplied key, value or exception message here.
        super().__init__(f"{stage} at {path}: {code}")


def domain_summary(error: ValidationError) -> str:
    issues = error.errors(include_input=False, include_context=True, include_url=False)
    details = []
    for issue in issues[:3]:
        cause = issue.get("ctx", {}).get("error")
        if isinstance(cause, InvalidOutput):
            return str(cause)
        loc = issue["loc"]
        # The unknown key at the end of an extra-field location is untrusted.
        if issue["type"] == "extra_forbidden":
            loc = loc[:-1]
        path = "$" + "".join(f"[{n}]" if isinstance(n, int) else f".{n}" for n in loc)
        details.append(f"{path}: {issue['type']}")
    return "domain_schema at " + ", ".join(details)
