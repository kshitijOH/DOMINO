"""Compile a single rooted DAG without propagating values or enumerating paths."""
from graphlib import CycleError, TopologicalSorter

from domino.validation import InvalidOutput
from domino.schemas.discovery import DiscoveryResult
from domino.schemas.scenario import Candidate, Change, Limits, Relationship, ScenarioProposal


def catalog(discovery: DiscoveryResult):
    draft = discovery.draft
    return {
        "objectives": {f"o{i}": v for i, v in enumerate(draft.objectives)},
        "constraints": {f"c{i}": v for i, v in enumerate(draft.constraints)},
        "evidence_refs": {f.identifier for f in discovery.original.facts},
        "gaps": {g.identifier for g in draft.missing},
        "metrics": {m.output_metric for m in draft.models},
    }


def build(candidate: Candidate, refs: dict, baseline_ref: str, limits: Limits,
          components: tuple[str, ...] = (), *, path: str = "$") -> ScenarioProposal:
    if candidate.category == "baseline" or (candidate.category == "compound_consequence") != bool(components):
        raise InvalidOutput("domain_schema", f"{path}.category", "reserved_category")
    for field in ("objectives", "constraints", "evidence_refs", "gaps", "events"):
        values = getattr(candidate, field)
        seen = set()
        for i, name in enumerate(values):
            if name in seen:
                raise InvalidOutput("reference", f"{path}.{field}[{i}]", "duplicate_reference")
            if field != "events" and name not in refs[field]:
                raise InvalidOutput("reference", f"{path}.{field}[{i}]", "unknown_reference")
            seen.add(name)

    variables = refs["evidence_refs"] | refs["gaps"] | refs["metrics"]
    events = set(candidate.events)
    if events & (variables | {"decision"}) or "decision" in variables:
        raise InvalidOutput("reference", f"{path}.events", "ambiguous_node")
    parents = {"decision": set()}
    directions = {}
    assumptions = {}
    links = candidate.links
    graph = f"{path}.links"
    if len(links) > limits.edges:
        raise InvalidOutput("causal_graph", graph, "edge_limit")
    link_ids = set()
    for i, edge in enumerate(links):
        loc = f"{graph}[{i}]"
        if edge.identifier in link_ids:
            raise InvalidOutput("reference", f"{loc}.identifier", "duplicate_link_id")
        link_ids.add(edge.identifier)
        if edge.effect == "decision" or edge.cause == edge.effect:
            raise InvalidOutput("causal_graph", f"{loc}.effect", "feedback_to_root_or_self")
        if edge.effect not in variables | events:
            raise InvalidOutput("reference", f"{loc}.effect", "unknown_effect")
        incoming = parents.setdefault(edge.effect, set())
        if edge.cause in incoming:
            raise InvalidOutput("causal_graph", loc, "duplicate_edge")
        incoming.add(edge.cause)
        if directions.setdefault(edge.effect, edge.direction) != edge.direction:
            raise InvalidOutput("causal_graph", f"{loc}.direction", "conflicting_direction")
        if assumptions.setdefault(edge.assumption_key, edge.assumption) != edge.assumption:
            raise InvalidOutput("causal_graph", f"{loc}.assumption", "conflicting_assumption")
    if len(parents) > limits.nodes:
        raise InvalidOutput("causal_graph", graph, "node_limit")
    for i, edge in enumerate(links):
        if edge.cause not in parents:
            raise InvalidOutput("reference", f"{graph}[{i}].cause", "unresolved_cause")
    causes = {e.cause for e in links}
    if events - parents.keys() or events - causes:
        raise InvalidOutput("causal_graph", f"{path}.events", "unused_or_dead_end_event")
    if (parents.keys() & refs["gaps"]) - set(candidate.gaps):
        raise InvalidOutput("reference", f"{path}.gaps", "missing_gap_reference")

    depths = {"decision": 0}
    try:
        for node in TopologicalSorter(parents).static_order():
            if parents[node]:
                depths[node] = 1 + max(depths[p] for p in parents[node])
    except CycleError:
        raise InvalidOutput("causal_graph", graph, "feedback_cycle") from None
    depth = max(depths.values())
    if depth > limits.depth or (candidate.category == "indirect_consequence" and depth < 2):
        raise InvalidOutput("causal_graph", graph, "invalid_depth")
    delays = {e.delay for e in links if e.delay}
    if ((candidate.category == "delayed_consequence" and not delays)
            or (delays and candidate.horizon == "immediate")
            or ("long_term" in delays and candidate.horizon != "long_term")):
        raise InvalidOutput("causal_graph", f"{path}.horizon", "inconsistent_delay")
    changes = tuple(Change(variable=v, direction=directions[v])
                    for v in sorted(variables & directions.keys()))
    return ScenarioProposal(
        **candidate.model_dump(exclude={"links"}), baseline_ref=baseline_ref,
        components=components, depth=depth, changes=changes, evidence_status="ai_hypothesis",
        links=tuple(Relationship(baseline_ref=baseline_ref, **e.model_dump()) for e in links),
    )
