"""Portable, privilege-free authoring. References are derived from exact typed inputs."""
import json
import re
from pathlib import Path

from pydantic import TypeAdapter

from domino.engine.inputs import resolve
from domino.engine.semantics import analyze
from domino.mutation.engine import validate_controls
from domino.persistence.storage import SECRET, safe
from domino.schemas.approval import Reviews
from domino.schemas.discovery import Items
from domino.schemas.execution import ModelSpec, NumericalScenario, Plan
from domino.schemas.laboratory import Brief
from domino.schemas.mutation import MutationSpec
from domino.schemas.search import SearchSpec

LIMIT = 256 * 1024
INVENTORY = Path(__file__).resolve().parents[2] / "examples/inventory_lab.json"
UNSAFE = re.compile(r"(?i)AIza[\w-]{20,}|\b(?:exec|eval|__import__|system|popen)\s*\(|"
                    r"<\s*(?:script|iframe)|^(?:/|[a-z]:[\\/]|~[/\\]|\.\.[/\\]|file:)|"
                    r"\b(?:drop table|import os|subprocess\.|authorization:|api[_ -]?key\b|password\b)")


def clean(text):
    # Restricted division token and the original fixture's JSON provenance pointers.
    if text == "/" or re.fullmatch(r"/(?:decision/variables/\d+/value|tests/\d+/threshold)", text):
        return text
    if SECRET.search(text) or UNSAFE.search(text.strip()):
        raise ValueError("sensitive or unsupported text")
    return text


def decode(raw):
    if not isinstance(raw, (str, bytes)) or len(raw if isinstance(raw, bytes) else raw.encode()) > LIMIT:
        raise ValueError("configuration exceeds 256 KiB")

    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("duplicate JSON field")
        return dict(pairs)

    def check(x, depth=0):
        if depth > 48:
            raise ValueError("excessive nesting")
        if isinstance(x, str):
            clean(x)
        if isinstance(x, dict):
            for k, v in x.items():
                clean(k)
                check(v, depth+1)
        if isinstance(x, list):
            for v in x:
                check(v, depth+1)
    try:
        result = json.loads(raw, object_pairs_hook=unique)
        json.dumps(result, allow_nan=False)
        check(result)
        return result
    except (RecursionError, OverflowError, UnicodeError):
        raise ValueError("invalid JSON") from None


def anchor_for(plan):
    return NumericalScenario(identifier="baseline", plan_ref=Reviews.fingerprint(plan),
        origin="user_provided", source="local plan", overrides=())


def configuration(raw):
    data = decode(raw)
    if not isinstance(data, dict) or set(data) - {"plan", "title", "alternatives", "classification",
                                                 "search", "mutation"}:
        raise ValueError("expected a laboratory configuration")
    plan = Plan.model_validate_json(json.dumps(data.pop("plan", None)))
    safe(plan.identifier)
    if "hypothetical_fixture" in (plan.origin, *(r.origin for r in plan.requirements)):
        raise ValueError("fixture scope is reserved")
    anchor = anchor_for(plan)
    units, _, inputs, _ = analyze(plan)
    resolve(plan, anchor, units, inputs)
    search = data.pop("search", None)
    mutation = data.pop("mutation", None)
    brief = Brief.model_validate_json(json.dumps(data))
    spec = cfg = None
    if search is not None:
        if not isinstance(search, dict) or search.keys() & {"plan_ref", "scenario_ref", "evidence"}:
            raise ValueError("reserved search fields")
        search.update(plan_ref=anchor.plan_ref, scenario_ref=Reviews.fingerprint(anchor),
                      evidence="user_provided")
        spec = SearchSpec.model_validate_json(json.dumps(search))
    if mutation is not None:
        if not spec or not isinstance(mutation, dict) or mutation.keys() & {"version", "stress", "evidence"}:
            raise ValueError("mutation requires a search and no reserved fields")
        mutation.update(version=anchor.plan_ref, stress=search, evidence="hypothetical_search")
        if mutation.get("additional") is not None:
            extra = mutation["additional"]
            if not isinstance(extra, dict) or set(extra)-{"identifier", "budget", "seed"}:
                raise ValueError("invalid additional search")
            mutation["additional"] = search | extra
        cfg = MutationSpec.model_validate_json(json.dumps(mutation))
        validate_controls(plan, cfg)
    if spec and plan.roles and any(not plan.permits(a.variable, "environmental") for a in spec.axes):
        raise ValueError("environmental role required")
    facts = {f.identifier: f.value for f in plan.original.facts}
    for axis in (*(spec.axes if spec else ()), *(cfg.controls if cfg else ())):
        if units.get(axis.variable) != axis.unit or facts.get(axis.variable) != axis.baseline:
            raise ValueError("axis and baseline must agree")
    return plan, anchor, spec, cfg, brief


def portable(lab):
    data = lab.brief.model_dump(mode="json", exclude={"parent"})
    data["plan"] = lab.plan.model_dump(mode="json")
    if lab.stress:
        data["search"] = lab.stress.model_dump(mode="json", exclude={"plan_ref","scenario_ref","evidence"})
    if lab.config:
        data["mutation"] = lab.config.model_dump(mode="json", exclude={"version","stress","evidence"})
        if lab.config.additional:
            data["mutation"]["additional"] = lab.config.additional.model_dump(
                mode="json", include={"identifier","budget","seed"})
    raw = json.dumps(data, indent=2, ensure_ascii=False)
    if len(raw.encode()) > LIMIT:
        raw = json.dumps(data, separators=(",",":"), ensure_ascii=False)
    configuration(raw)
    return raw


def expression(node):
    if node.kind == "constant":
        return str(node.value)
    if node.kind == "variable":
        return node.identifier
    return f"({expression(node.left)} {node.operator} {expression(node.right)})"


def proposal_revision(lab, draft, edits):
    """Prepare an unapproved document. Normal create() validation still applies."""
    data = decode(portable(lab))
    plan = data["plan"]
    plan["models"] = decode(edits)
    models = TypeAdapter(Items[ModelSpec]).validate_json(edits)
    outputs = {m.model.output_metric: m.unit for m in models}
    for gap in lab.plan.gaps:
        if gap.identifier in outputs and outputs[gap.identifier] != gap.unit:
            raise ValueError("gap unit mismatch")
    plan["gaps"] = [g for g in plan["gaps"] if g["identifier"] not in outputs]
    for key, proposals in (("gaps", draft.missing), ("assumptions", draft.assumptions),
                           ("bounds", draft.proposed_bounds)):
        for proposal in proposals:
            record = proposal.model_dump(mode="json")
            if record not in plan[key]:
                plan[key].append(record)
    plan["origin"] = "ai_hypothesis"
    return json.dumps(data)
