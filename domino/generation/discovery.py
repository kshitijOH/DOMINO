import json
from collections.abc import Callable

from pydantic import ValidationError

from domino.validation import InvalidOutput, domain_summary
from domino.schemas.discovery import DiscoveryInput, DiscoveryResult, Draft

from .budget import Budget
from .errors import DiscoveryError, Failure, ResponseInfo
from .provider import Provider

MAX_OUTPUT = 65536


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise InvalidOutput("json_parse", "$", "duplicate_key")
    return obj


def model_payload(original: DiscoveryInput, targets=()) -> str:
    if not targets:
        return original.model_dump_json()
    data = original.model_dump(mode="json")
    data["requested_outputs"] = [dict(output_metric=name, unit=unit) for name, unit in targets]
    raw = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(raw.encode()) > 16384:
        raise ValueError("input too large")
    return raw


def discover(
    original: DiscoveryInput, provider: Provider, *, allow_repair: bool = True, targets=()
) -> DiscoveryResult:
    def parse(raw: str, _decoded: object, requests: int) -> DiscoveryResult:
        draft = Draft.model_validate_json(raw)
        return DiscoveryResult(original=original, draft=draft, requests=requests)

    return generate_validated(model_payload(original, targets), provider, parse, allow_repair)


def generate_validated[T](
    data: str, provider: Provider, parse: Callable[[str, object, int], T], allow_repair: bool
) -> T:
    """One assignment budget for generation, raw validation and optional repair."""
    budget = Budget()
    attempts = (False, True) if allow_repair else (False,)
    for repair in attempts:
        budget.charge()
        failure = None
        detail = ""
        try:
            raw = provider.generate(data, repair=repair)
        except DiscoveryError as error:
            failure = error.reason
            detail = error.detail
        except TimeoutError:
            failure = Failure.TIMEOUT
        except Exception:
            failure = Failure.PROVIDER
        if failure:
            raise DiscoveryError(failure, budget.used, detail)

        info = getattr(provider, "response_info", None)
        metadata = ""
        try:
            if isinstance(info, ResponseInfo):
                metadata = str(info)
                if info.finish == "MAX_TOKENS":
                    raise InvalidOutput("truncated_response", "$", "token_limit")
                if info.size > MAX_OUTPUT:
                    raise InvalidOutput("provider_schema", "$", "response_too_large")
                if info.finish not in (None, "STOP", "FINISH_REASON_UNSPECIFIED") and raw:
                    raise InvalidOutput("provider_schema", "$", "incomplete_candidate")
            if not isinstance(raw, str):
                raise InvalidOutput("provider_schema", "$", "expected_text")
            size = len(raw.encode())
            metadata = metadata or f"bytes={size}"
            if size > MAX_OUTPUT:
                raise InvalidOutput("provider_schema", "$", "response_too_large")
            if not raw.strip():
                raise InvalidOutput("empty_response", "$", "no_text")
            # Convert inside the validation boundary so syntax and adapter errors
            # retain their safe paths and original SDK metadata.
            normalize = getattr(provider, "normalize", None)
            if normalize is not None:
                raw = normalize(raw)
                if len(raw.encode()) > MAX_OUTPUT:
                    raise InvalidOutput("provider_schema", "$", "converted_response_too_large")
            decoded = json.loads(raw, object_pairs_hook=_unique)
            return parse(raw, decoded, budget.used)
        except InvalidOutput as error:
            detail = str(error)
        except json.JSONDecodeError as error:
            detail = f"json_parse at $: syntax line={error.lineno} column={error.colno}"
        except ValidationError as error:
            detail = domain_summary(error)
        except RecursionError:
            detail = "json_parse at $: excessive_nesting"
        except ValueError:
            detail = "domain_schema at $: invalid_output"
    reason = Failure.INVALID if allow_repair else Failure.INVALID_FIRST
    raise DiscoveryError(reason, budget.used, f"{detail} | {metadata}")
