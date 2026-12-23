"""Small nonrecursive wire contract. Authority, scenario changes and graph checks stay local."""
from domino.schemas.scenario import Batch, MAX_CANDIDATES
from domino.validation import InvalidOutput

from .gemini_schema import _array, _object


# One slot per possible non-baseline proposal. Reuse the exact IDs in nominations.
SCENARIO_IDS = tuple(f"s{i:02d}" for i in range(1, MAX_CANDIDATES + 1))


def scenario_schema(*, constrain_ids=True):
    text = {"type": "string"}
    strings = _array(text)

    def choice(*options):
        return {"type": "string", "enum": list(options)}

    scenario_id = choice(*SCENARIO_IDS) if constrain_ids else text
    link = _object("identifier cause effect direction reasoning assumption_key assumption",
                   identifier=text, cause=text, effect=text, direction=choice("increase", "decrease"),
                   reasoning=text, assumption_key=text, assumption=text,
                   delay=choice("short_term", "long_term"))
    case = _object(
        "identifier description category trigger horizon uncertainty impact objectives "
        "constraints evidence_refs gaps events links",
        identifier=scenario_id, description=text,
        category=choice("direct_consequence", "indirect_consequence", "delayed_consequence",
                        "boundary_condition", "behavioral_adaptation", "external_disruption"),
        trigger=text, horizon=choice("immediate", "short_term", "long_term"),
        uncertainty=text, impact=choice("low", "medium", "high"), objectives=strings,
        constraints=strings, evidence_refs=strings, gaps=strings, events=strings,
        feedback_limitations=strings, links=_array(link))
    pair = _object("left right reasoning", left=scenario_id, right=scenario_id, reasoning=text)
    return _object("scenarios interactions", scenarios=_array(case), interactions=_array(pair))


def _convert(value, schema, path):
    """Traverse only the fixed local schema. Never interpolate provider keys in paths."""
    kind = schema["type"]
    if kind == "array":
        if not isinstance(value, list):
            raise InvalidOutput("provider_schema", path, "expected_array")
        return tuple(_convert(v, schema["items"], f"{path}[{i}]") for i, v in enumerate(value))
    if kind == "object":
        if not isinstance(value, dict):
            raise InvalidOutput("provider_schema", path, "expected_object")
        properties = schema["properties"]
        for name in schema["required"]:
            if name not in value:
                raise InvalidOutput("provider_schema", f"{path}.{name}", "missing")
        if value.keys() - properties.keys():
            raise InvalidOutput("provider_schema", path, "unexpected_field")
        return {name: _convert(value[name], spec, f"{path}.{name}")
                for name, spec in properties.items() if name in value}
    if kind != "string" or not isinstance(value, str):
        raise InvalidOutput("provider_schema", path, "expected_string")
    if "enum" in schema and value not in schema["enum"]:
        raise InvalidOutput("provider_schema", path, "invalid_enum")
    return value


def to_batch(decoded) -> Batch:
    # Keep valid historical/provider IDs verbatim. Batch and assemble still enforce
    # syntax, ownership, uniqueness and exact references even if serving ignores enums.
    return Batch.model_validate(_convert(decoded, scenario_schema(constrain_ids=False), "$"))
