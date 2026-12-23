"""Gemini generation hints and a bounded, data-only adapter to Draft JSON."""
import json
import math
from graphlib import CycleError, TopologicalSorter

from domino.schemas.model import MAX_DEPTH, MAX_NODES
from domino.validation import InvalidOutput

from .discovery import MAX_OUTPUT, _unique


def _object(required, **properties):
    return {"type": "object", "properties": properties, "required": required.split(),
            "additionalProperties": False}


def _array(items):
    return {"type": "array", "items": items}


def response_schema():
    """Keep serving grammar independent of Pydantic's recursive schemas."""
    text = {"type": "string"}
    number = {"type": "number"}
    node = _object("id", id=text, variable=text, constant=number,
                   operator={"type": "string", "enum": ["+", "-", "*", "/"]}, left=text, right=text)
    model = _object("identifier version output_metric nodes", identifier=text,
                    version=text, output_metric=text, nodes=_array(node))
    gap = _object("identifier description unit evidence_status", identifier=text,
                  description=text, unit=text, estimate=number, evidence_status=text)
    assumption = _object("identifier statement evidence_status", identifier=text,
                         statement=text, evidence_status=text)
    bounds = _object("identifier variable bounds evidence_status", identifier=text,
                     variable=text, bounds=_object("lower upper", lower=number, upper=number),
                     evidence_status=text)
    fields = dict(summary=text, objectives=_array(text), missing=_array(gap),
                  models=_array(model), constraints=_array(text),
                  assumptions=_array(assumption), proposed_bounds=_array(bounds),
                  questions=_array(text), limitations=_array(text), warnings=_array(text))
    return _object(" ".join(fields), **fields)


def _fields(value, expected, path):
    if not isinstance(value, dict):
        raise InvalidOutput("provider_schema", path, "expected_object")
    for field in expected:
        if field not in value:
            raise InvalidOutput("provider_schema", f"{path}.{field}", "missing")
    if value.keys() - set(expected):
        raise InvalidOutput("provider_schema", path, "unexpected_field")


def _tree(nodes, path):
    """Validate a model-local DAG and price every occurrence before expansion."""
    index = {}
    for i, node in enumerate(nodes):
        loc = f"{path}[{i}]"
        if not isinstance(node, dict):
            raise InvalidOutput("provider_schema", loc, "expected_object")
        name = node.get("id")
        if not isinstance(name, str) or not name or name != name.strip():
            raise InvalidOutput("provider_schema", loc + ".id", "invalid_node_id")
        if name in index:
            raise InvalidOutput("reference", loc + ".id", "duplicate_node_id")
        index[name] = (node, loc)

    graph, used = {}, set()
    for name, (node, loc) in index.items():
        if "variable" in node:
            _fields(node, ("id", "variable"), loc)
            variable = node["variable"]
            if not isinstance(variable, str) or not variable.strip():
                raise InvalidOutput("provider_schema", loc + ".variable", "expected_identifier")
        elif "constant" in node:
            _fields(node, ("id", "constant"), loc)
            value = node["constant"]
            if type(value) not in (int, float) or not -math.inf < value < math.inf:
                raise InvalidOutput("provider_schema", loc + ".constant", "expected_finite_number")
        else:
            _fields(node, ("id", "operator", "left", "right"), loc)
            if node["operator"] not in ("+", "-", "*", "/"):
                raise InvalidOutput("provider_schema", loc + ".operator", "unsupported_operator")
            for side in ("left", "right"):
                child = node[side]
                if not isinstance(child, str) or child not in index:
                    raise InvalidOutput("reference", loc + "." + side, "unknown_child")
                used.add(child)
            graph[name] = (node["left"], node["right"])

    try:
        order = tuple(TopologicalSorter(graph).static_order())
    except CycleError:
        raise InvalidOutput("reference", path, "cycle") from None
    roots = index.keys() - used
    if len(roots) != 1:
        raise InvalidOutput("reference", path, "disconnected_expression")
    # In a finite DAG a unique root implies reachability of every node.
    # Count both edges even when they refer to exactly the same child.
    costs = {name: (1, 1) for name in index if name not in graph}
    for name in order:
        if name not in graph:
            continue
        left, right = graph[name]
        nl, dl = costs[left]
        nr, dr = costs[right]
        count, depth = 1 + nl + nr, 1 + max(dl, dr)
        if count > MAX_NODES:
            raise InvalidOutput("provider_schema", index[name][1], "expanded_node_limit")
        if depth > MAX_DEPTH:
            raise InvalidOutput("provider_schema", index[name][1], "expression_too_deep")
        costs[name] = count, depth
    return _expand(index, roots.pop())


def _expand(index, name):
    """Only called after proving the full tree fits both domain limits."""
    node, _ = index[name]
    if "variable" in node:
        return {"kind": "variable", "identifier": node["variable"]}
    if "constant" in node:
        return {"kind": "constant", "value": node["constant"]}
    return {"kind": "binary", "operator": node["operator"],
            "left": _expand(index, node["left"]), "right": _expand(index, node["right"])}


def to_draft_json(raw: str) -> str:
    """Reconstruct expressions only. Discovery still validates Draft and all links."""
    if not isinstance(raw, str) or len(raw.encode()) > MAX_OUTPUT:
        raise InvalidOutput("provider_schema", "$", "invalid_response_size")
    data = json.loads(raw, object_pairs_hook=_unique)
    fields = response_schema()["properties"]
    _fields(data, fields, "$")
    for key in fields:
        if key == "summary":
            continue
        values = data[key]
        if not isinstance(values, list):
            raise InvalidOutput("provider_schema", f"$.{key}", "expected_array")
        if len(values) > (8 if key == "models" else 32):
            raise InvalidOutput("provider_schema", f"$.{key}", "collection_limit")
    model_fields = fields["models"]["items"]["properties"]
    for i, model in enumerate(data["models"]):
        path = f"$.models[{i}]"
        _fields(model, model_fields, path)
        if not isinstance(model["nodes"], list) or not 1 <= len(model["nodes"]) <= MAX_NODES:
            raise InvalidOutput("provider_schema", path + ".nodes", "invalid_node_count")
    for i, model in enumerate(data["models"]):
        model["expression"] = _tree(model.pop("nodes"), f"$.models[{i}].nodes")
    try:
        # Repeated long identifiers must not amplify the serialized byte budget.
        encoder = json.JSONEncoder(allow_nan=False, ensure_ascii=False, separators=(",", ":"))
        result = bytearray()
        for chunk in encoder.iterencode(data):
            result.extend(chunk.encode())
            if len(result) > MAX_OUTPUT:
                raise InvalidOutput("provider_schema", "$", "converted_response_too_large")
        return result.decode()
    except InvalidOutput:
        raise
    except ValueError:
        raise InvalidOutput("provider_schema", "$", "nonfinite_number") from None
