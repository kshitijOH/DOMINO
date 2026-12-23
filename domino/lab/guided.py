"""Translate reviewed business fields into the same portable pending plan as the editor."""
import json
import math
import re
from decimal import Decimal, InvalidOperation
from typing import get_args

from domino.engine.semantics import CompilationError, dimension
from domino.schemas.mutation import LegacyName
from domino.schemas.search import Axis
from .configuration import configuration, decode

ROLES = {"controlled": "I can change it", "environmental": "Outside my control", "fixed": "Keep fixed"}
OPS = {">=": "At least", "<=": "At most", "==": "Exactly", ">": "More than",
       "<": "Less than", "!=": "Anything except"}
UNITS = {"Rupees": "INR", "Rupees per item": "INR/units", "Items": "units",
         "Customers": "customers", "Rupees per customer": "INR/customers",
         "Proportion (0.20 means 20%)": "ratio", "Hours": "hours", "Orders": "orders",
         "Rupees per order": "INR/orders"}


class Guidance(ValueError):
    """Only application-authored messages may be shown."""


def require(condition, message):
    if not condition:
        raise Guidance(message)


def amount(value):
    try:
        n = Decimal(str(value))
        result = float(n)
        if math.isfinite(result) and Decimal(str(result)) == n:
            return result
    except (InvalidOperation, ValueError, OverflowError):
        pass
    raise Guidance("Enter a finite number without currency symbols. Leave unknown amounts unresolved.")


def unit(label):
    value = (UNITS.get(label, label) or "").strip()
    if " per " in value:
        parts = value.split(" per ")
        if len(parts) == 2:
            known = {k.casefold(): v for k,v in UNITS.items()}
            value = "/".join(known.get(part.casefold(), part) for part in parts)
    try:
        dimension(value)
    except CompilationError:
        raise Guidance("Choose a unit or enter a short unit like rooms or INR/rooms.") from None
    return value


def slug(name, used):
    stem = re.sub("[^a-z0-9]+", "_", name.lower()).strip("_")[:48] or "quantity"
    candidate = stem
    i = 1
    while candidate in used:
        i += 1
        candidate = f"{stem}_{i}"
    used.add(candidate)
    return candidate


def description(d):
    result = {k: d.get(k, "").strip() for k in ("title", "decision", "objective", "context")}
    require(all(result[k] for k in ("title", "decision", "objective")),
            "Add a title, a decision and a business objective.")
    try:
        decode(json.dumps(result))
    except ValueError:
        raise Guidance("Remove credentials, file paths or executable content before continuing.") from None
    return result


def check_inputs(rows):
    names = set()
    for row in rows:
        name = (row.get("name") or "").strip().casefold()
        require(name and name not in names, "Give every input a different, non-empty business name.")
        names.add(name)
        unit(row.get("unit", ""))
        require(row.get("evidence") in ("User-provided", "AI-proposed", "Hypothetical", "Unknown"), "Choose the source classification for each input.")
        if row["evidence"] != "Unknown":
            amount(row.get("value"))
            require(row.get("source", "").strip(), "Tell us where each known value comes from.")
        require(not (row.get("ai") or row["evidence"] == "AI-proposed") or row.get("reviewed"),
                "Review each AI suggestion or remove it.")


def unresolved(row):
    return row["evidence"] == "Unknown" and row.get("answer") not in ("Provide a value", "Assume a value")


def baseline(row):
    return amount(row.get("answer_value" if row["evidence"] == "Unknown" else "value"))


def check_rules(rows):
    require(rows, "Add at least one measure of success.")
    for row in rows:
        require((row.get("name") or "").strip() and row.get("operator") in OPS,
                "Enter a metric name and choose how it should compare with the target.")
        unit(row.get("unit", ""))
        amount(row.get("value"))
        require(row.get("scope","all") in ("all","baseline"), "Choose all scenarios or the baseline.")
        require(not row.get("ai") or row.get("reviewed"), "Review each AI target or remove it.")


def axis_for(row, key, u):
    low, high, step = (amount(row.get(k)) for k in ("low", "high", "step"))
    base = baseline(row)
    require(low < high and low <= base <= high and step > 0,
            "Choose a positive increment and distinct limits that include the starting value.")
    require(row.get("range_evidence") in ("User-provided", "Hypothetical", "AI-proposed"), "Classify each proposed range.")
    try:
        axis = Axis(variable=key, unit=u, lower=low, upper=high, baseline=base, step=step,
                    direction="both", domain="integer" if row.get("whole") or u == "orders" else "continuous")
    except ValueError:
        raise Guidance("The increment must reach both the baseline and maximum from the minimum. "
                       "Use whole steps for counts and at most one million steps.") from None
    result = axis.model_dump(mode="json")
    if row["role"] == "controlled":
        result["source"] = "plan"
        names = [line.strip() for line in row.get("policies", "").splitlines() if line.strip()]
        if names:
            require(len(names) == axis.lattice[3]+1 and len(set(names)) == len(names) <= 16,
                    "Use one unique alternative name per step including both endpoints (up to 16).")
            result["policies"] = {label: i for i, label in enumerate(names)}
    return result


def document(d):
    desc = description(d)
    require(1 <= len(d["inputs"]) <= 24, "Include between one and 24 inputs.")
    check_inputs(d["inputs"])
    check_rules(d["rules"])
    reserved = set(get_args(LegacyName)) | {"baseline", "decision", "stress", "policy"}
    used = reserved | {f"{prefix}_{i}" for prefix in ("goal", "range", "note") for i in range(33)}
    identifiers = {}
    facts, roles, gaps, rules = [], [], [], []
    notes, bounds, axes, controls = [], [], [], []
    hypothetical = False

    def quantity(label, u):
        name = label.strip().casefold()
        if name not in identifiers:
            identifiers[name] = (slug(label, used), u)
        key, existing = identifiers[name]
        require(existing == u, "Use the same unit whenever you refer to the same metric.")
        return key

    for row in d["inputs"]:
        name, u = row["name"].strip(), unit(row["unit"])
        key = quantity(name, u)
        detail = name + (" — " + row["detail"] if row.get("detail") else "")
        if unresolved(row):
            gaps.append(dict(identifier=key, unit=u, description=detail+" · "+row.get("answer","Unknown"),
                             evidence_status="ai_hypothesis"))
            continue
        evidence = row["evidence"]
        source = row.get("source", "")
        if evidence == "Unknown":
            source = row.get("answer_source", "")
            require(source.strip(), "Give a source or reason for each clarified value.")
            evidence = "Hypothetical" if row["answer"] == "Assume a value" else "User-provided"
        hypothetical |= evidence != "User-provided"
        ai = row.get("ai") or evidence == "AI-proposed"
        prefix = "Reviewed AI suggestion · " if ai else ""
        facts.append(dict(identifier=key, unit=u, description=detail, value=baseline(row),
                          source=prefix+evidence+" · "+source))
        if evidence != "User-provided" or ai:
            notes.append((detail+" · "+facts[-1]["source"], bool(ai)))
        require(row.get("role") in ROLES, "Choose who controls each known input.")
        roles.append(dict(variable=key, role=row["role"]))
        if row["role"] != "fixed" and row.get("range"):
            axis = axis_for(row, key, u)
            proposed = row["range_evidence"] == "AI-proposed"
            bounds.append(dict(identifier=f"range_{len(bounds)}", variable=key,
                evidence_status="ai_hypothesis" if proposed else "unverified_assumption",
                bounds=dict(lower=axis["lower"], upper=axis["upper"])))
            notes.append((f"{name} · {row['range_evidence']} range · increment {axis['step']} {u}", proposed))
            hypothetical |= row["range_evidence"] != "User-provided"
            (axes if row["role"] == "environmental" else controls).append(axis)

    input_names = set(identifiers)
    for i, row in enumerate(d["rules"]):
        name, u = row["name"].strip(), unit(row["unit"])
        require(row.get("binding") != "new" or name.casefold() not in input_names,
                "This metric matches an input. Choose that input under Measure or use a distinct calculated name.")
        new = name.casefold() not in identifiers
        key = quantity(name, u)
        if new:
            gaps.append(dict(identifier=key, unit=u, description=name+" · formula needed",
                             evidence_status="ai_hypothesis"))
        rules.append(dict(identifier=f"goal_{i}", target_metric=key, operator=row["operator"],
            unit=u, threshold=amount(row["value"]), scenario_scope=row.get("scope", "all"),
            origin="ai_hypothesis" if row.get("ai") else "user_provided",
            statement=row.get("statement","").strip() or f"{name} {row['operator']} {row['value']} {u}",
            evidence_refs=["Reviewed AI proposal" if row.get("ai") else "User business target"]))
    for question in d.get("questions", []):
        if question.get("text","").strip():
            notes.append((question["text"]+" · "+question.get("response","").strip()
                          if question.get("response","").strip() else question["text"]+" · unresolved",
                          bool(question.get("ai"))))
    require(len(notes) <= 32 and len(gaps) <= 32, "Keep at most 32 assumptions and 32 unresolved quantities.")
    require(len(axes) <= 8 and len(controls) <= 4, "Use up to eight uncertainty ranges and four policy ranges.")
    plan = dict(identifier=slug(desc["title"], used), origin="user_provided",
        original=dict(decision=desc["decision"], context=desc["context"] or None, facts=facts),
        objectives=[desc["objective"]], gaps=gaps, models=[], roles=roles, requirements=rules, bounds=bounds,
        assumptions=[dict(identifier=f"note_{i}", statement=text,
                     evidence_status="ai_hypothesis" if ai else "unverified_assumption")
                     for i,(text,ai) in enumerate(notes)])
    result = dict(title=desc["title"], classification="hypothetical" if hypothetical else "user_input", plan=plan)
    if axes:
        result["search"] = dict(identifier="stress", rationale="Explore selected uncertainty ranges",
            axes=axes, constraints=[], seed=17, budget=dict(variables=len(axes), evaluations=96,
            iterations=2000, grid_levels=5, refinement_depth=5, retain=8, timeout_ms=30000, memory_points=96))
        if controls:
            result["mutation"] = dict(identifier="policy", controls=controls, implementation=[],
                limitations="No implementation cost or behavioural response supplied.",
                candidates=8, evaluations=864, ranking="failures")
    elif controls:
        result["alternatives"] = [f"{c['variable']} · {', '.join(c['policies'])}"
                                  for c in controls if c.get("policies")]
    raw = json.dumps(result, ensure_ascii=False)
    configuration(raw)
    return raw
