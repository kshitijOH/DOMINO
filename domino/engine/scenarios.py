"""Bounded scenario assembly, independent of any AI provider."""
from hashlib import sha256

from domino.validation import InvalidOutput
from domino.graph.causal import build, catalog
from domino.schemas.discovery import DiscoveryResult
from domino.schemas.scenario import Batch, Candidate, Limits, Link, ScenarioProposal


def baseline_id(discovery: DiscoveryResult) -> str:
    return sha256(discovery.original.model_dump_json().encode()).hexdigest()


def _signature(item):
    # Ignore labels, explanatory prose and ordering, retain the causal mechanism.
    links = sorted((e.cause, e.effect, e.direction, e.assumption_key,
                    e.assumption, e.delay or "") for e in item.links)
    return (item.horizon, tuple(links), tuple(sorted(item.objectives)),
            tuple(sorted(item.constraints)), tuple(sorted(item.gaps)))


def merge_pair(left, right, reason, refs, limits):
    if not set(left.constraints).intersection(right.constraints):
        raise ValueError("unrelated risks")
    combined = {}
    for field in ("objectives", "constraints", "evidence_refs", "gaps", "events",
                  "feedback_limitations"):
        combined[field] = tuple(sorted(set(getattr(left, field)) | set(getattr(right, field))))
    edges = {}
    for edge in (*left.links, *right.links):
        key = edge.cause, edge.effect
        prior = edges.setdefault(key, edge)
        if prior.model_dump(exclude={"identifier"}) != edge.model_dump(exclude={"identifier"}):
            raise ValueError("incompatible explanations of shared link")
    ids = left.identifier, right.identifier
    suffix = sha256(":".join(ids).encode()).hexdigest()[:16]
    candidate = Candidate(
        identifier=f"joint_{suffix}", category="compound_consequence",
        description=reason, trigger=f"{left.trigger} AND {right.trigger}",
        horizon=max((left.horizon, right.horizon), key=("immediate", "short_term", "long_term").index),
        impact=max((left.impact, right.impact), key=("low", "medium", "high").index),
        uncertainty="Joint effects are unknown. Neither independence nor additivity is assumed.",
        links=tuple(Link(**e.model_dump(exclude={"baseline_ref", "evidence_status"}))
                    for e in edges.values()), **combined,
    )
    return build(candidate, refs, left.baseline_ref, limits, ids)


def assemble(discovery: DiscoveryResult, batch: Batch, limits: Limits, *, fixture=False, strict_pairs=False):
    if len(batch.scenarios) >= limits.scenarios:
        raise InvalidOutput("domain_schema", "$.scenarios", "scenario_limit_including_baseline")
    refs = catalog(discovery)
    base = baseline_id(discovery)
    baseline = ScenarioProposal(
        identifier="baseline", description=discovery.original.decision, category="baseline",
        trigger="Original decision inputs", horizon="immediate", uncertainty="Inputs may be projections",
        impact="low", objectives=tuple(refs["objectives"]), constraints=tuple(refs["constraints"]),
        gaps=tuple(sorted(refs["gaps"])), evidence_refs=tuple(sorted(refs["evidence_refs"])),
        events=(), baseline_ref=base, changes=(), links=(), depth=0,
        evidence_status="hypothetical_fixture" if fixture else "user_provided",
    )
    scenarios = [baseline]
    by_id = {}
    signatures = {}
    link_paths = {}
    scenario_paths = {}
    for index, item in sorted(enumerate(batch.scenarios), key=lambda x: x[1].identifier):
        path = f"$.scenarios[{index}]"
        if item.identifier == "baseline" or item.identifier.startswith("joint_"):
            raise InvalidOutput("reference", f"{path}.identifier", "reserved_id")
        if item.identifier in scenario_paths:
            first = scenario_paths[item.identifier]
            raise InvalidOutput("reference", f"{first}.identifier and {path}.identifier", "duplicate_id")
        scenario_paths[item.identifier] = path
        scenario = build(item, refs, base, limits, path=path)
        for i, edge in enumerate(scenario.links):
            loc = f"{path}.links[{i}].identifier"
            if edge.identifier in link_paths:
                first = link_paths[edge.identifier]
                raise InvalidOutput("reference", f"{first} and {loc}", "duplicate_link_id")
            link_paths[edge.identifier] = loc
        signature = _signature(scenario)
        if signature not in signatures:
            signatures[signature] = scenario
            scenarios.append(scenario)
        by_id[item.identifier] = signatures[signature]

    # Only nominated pairs with a common constraint qualify. Never build a cross product.
    pairs = []
    for index, pair in enumerate(batch.interactions):
        path = f"$.interactions[{index}]"
        for side in ("left", "right"):
            if getattr(pair, side) not in by_id:
                raise InvalidOutput("reference", f"{path}.{side}", "unknown_scenario_id")
        if pair.left == pair.right:
            raise InvalidOutput("reference", path, "self_interaction")
        a, b = sorted((by_id[pair.left].identifier, by_id[pair.right].identifier))
        if a != b:
            alias = sorted((pair.left, pair.right)) != [a, b]
            pairs.append((a, b, alias, pair.reasoning, path))
        elif strict_pairs:
            raise InvalidOutput("reference", path, "equivalent_components")
    remaining = min(limits.compounds, limits.scenarios - len(scenarios))
    for a, b, _, reason, path in sorted(pairs):
        if not remaining and not strict_pairs:
            break
        try:
            joint = merge_pair(by_id[a], by_id[b], reason, refs, limits)
        except ValueError:
            if strict_pairs:
                raise InvalidOutput("causal_graph", path, "incompatible_compound") from None
            # Local exploration skips incompatible pairs.
            continue
        signature = _signature(joint)
        if signature not in signatures:
            if not remaining:
                raise InvalidOutput("domain_schema", path, "compound_limit")
            signatures[signature] = joint
            scenarios.append(joint)
            remaining -= 1
    return tuple(scenarios)


def factors(item: ScenarioProposal) -> dict[str, int]:
    if item.category == "baseline":
        return {"reference": 0}
    return {
        "objectives": min(2, len(item.objectives)),
        "constraints": 2 * min(3, len(item.constraints)),
        "depth": min(4, item.depth),
        "interaction": 2 if item.components else 0,
        "input_grounding": int(bool(item.evidence_refs)),
        "missing_information": min(2, len(item.gaps)),
        "operational_impact": {"low": 0, "medium": 1, "high": 2}[item.impact],
    }


def prioritize(scenarios):
    return sorted(scenarios, key=lambda s: (-sum(factors(s).values()), s.identifier))
