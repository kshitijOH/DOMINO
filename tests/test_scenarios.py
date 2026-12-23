import json
from copy import deepcopy

import pytest
from pydantic import ValidationError

from domino.engine.scenarios import assemble, factors, prioritize
from domino.generation.discovery import MAX_OUTPUT
from domino.generation.errors import DiscoveryError, Failure
from domino.generation.provider import MockProvider
from domino.generation.scenarios import generate_scenarios, scenario_context, scenario_schema
from domino.schemas.approval import Reviews
from domino.schemas.scenario import Batch, Limits
from scripts.demo_scenarios import SCENARIOS, demo, reference


@pytest.fixture
def source():
    return reference()[1]


@pytest.fixture
def payload3():
    return json.loads(SCENARIOS.read_text())


def compile_batch(source, data, **limits):
    return assemble(source, Batch.model_validate_json(json.dumps(data)), Limits(**limits), fixture=True)


def test_complete_demo():
    report = demo()
    rows = report["scenarios"]
    assert len(rows) == 11
    assert len({r["proposal"]["category"] for r in rows}) == 8
    assert all(r["review"] == "pending" and set(r["link_reviews"].values()) <= {"pending"}
               for r in rows)
    assert report["scenario_requests"] == 1
    spec, _ = reference()
    assert report["hypothetical_references_only"] == [s.model_dump() for s in spec.scenarios]
    assert report["hypothetical_fixture_inputs"]["facts"][2]["value"] == 1000


def test_transform_and_baseline(source, payload3):
    original = source.model_dump_json()
    scenarios = compile_batch(source, payload3)
    baseline = scenarios[0]
    assert baseline.evidence_status == "hypothetical_fixture"
    assert not baseline.links and not baseline.changes
    assert all(s.baseline_ref == baseline.baseline_ref for s in scenarios)
    assert all(s.evidence_status == "ai_hypothesis" for s in scenarios[1:])
    split = next(s for s in scenarios if s.identifier == "splitting")
    assert split.depth == 4
    assert [e.effect for e in split.links] == [
        "order_splitting", "aov", "delivery_burden", "contribution"]
    assert all(e.evidence_status == "ai_hypothesis" for e in split.links)
    assert all(c.value is None for s in scenarios for c in s.changes)
    with pytest.raises(ValidationError):
        split.changes[0].value = 850
    assert original == source.model_dump_json()
    assert all(m.value is None for m in source.draft.missing)


def test_review_workflow(source, payload3):
    reviews = Reviews()
    proposal = compile_batch(source, payload3)[1]
    link = proposal.links[0]
    reviews.decide(proposal, "approved")
    assert reviews.status(link) == "pending"
    reviews.decide(link, "rejected")
    assert reviews.status(proposal) == "approved"
    assert reviews.status(link) == "rejected"
    assert reviews.status(link.model_copy(update={"reasoning": "Different rationale"})) == "pending"
    assert reviews.status(proposal.model_copy(update={"trigger": "New trigger"})) == "pending"
    assert Reviews().status(proposal) == "pending"


def test_source_context(source):
    reviews = Reviews()
    draft = source.draft
    reviews.decide(draft.models[1], "rejected")
    reviews.decide(draft.assumptions[0], "approved")
    reviews.decide(draft.proposed_bounds[0], "approved")
    data = json.loads(scenario_context(source, reviews, Limits(), True))
    assert data["source"] == "hypothetical_fixture"
    assert [m["review"] for m in data["models"]] == ["pending", "rejected", "pending"]
    assert data["assumptions"][0]["review"] == data["proposed_bounds"][0]["review"] == "approved"
    assert data["original"] == source.original.model_dump(mode="json")
    assert "hypothetical_outputs" not in data
    assert data["missing"][0]["value"] is None


@pytest.mark.parametrize("path,value", [
    ("identifier", "baseline"), ("identifier", "splitting"),
    ("category", "forecast"), ("category", "compound_consequence"),
    ("category", "delayed_consequence"), ("category", "indirect_consequence"),
    ("category", "baseline"), ("trigger", ""), ("impact", "certain"),
    ("objectives", ["unknown"]), ("constraints", ["c0", "c0"]),
    ("constraints", ["unknown"]), ("evidence_refs", ["invented"]),
    ("gaps", ["orders"]), ("events", ["orders"]), ("events", ["orphan"]),
    ("links", []), ("links.0.cause", "alien"), ("links.0.effect", "fiction"),
    ("links.0.effect", "order_splitting"), ("links.0.effect", "decision"),
    ("links.0.direction", "multiply"), ("links.0.assumption", " "),
    ("links.0.delay", "long_term"), ("links.0.identifier", "splitting_0"),
    ("links.0.reasoning", 123), ("links.0.probability", 0.9),
    ("links.0.evidence_status", "evidence_supported"), ("links.0.review", "approved"),
    ("links.0.value", 12345), ("human_approved", False), ("approval", "approved"),
    ("evidence_status", "user_provided"), ("baseline_ref", "other"),
    ("components", ["foo"]), ("bounds", {"lower": 0, "upper": 1}),
    ("changes", [{"variable": "aov", "value": 1}]), ("overrides", {"aov": 1}),
])
def test_invalid_response(source, payload3, path, value):
    obj = payload3["scenarios"][0]
    *parts, last = path.split(".")
    for part in parts:
        obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    obj[last] = value
    provider = MockProvider(json.dumps(payload3))
    with pytest.raises(DiscoveryError) as error:
        generate_scenarios(source, provider, Reviews(), allow_repair=False)
    assert provider.calls == [False] and error.value.reason == Failure.INVALID_FIRST


def test_feedback(source, payload3):
    delayed = next(s for s in compile_batch(source, payload3) if s.identifier == "habit_shift")
    assert delayed.feedback_limitations and delayed.links[0].delay == "long_term"
    links = payload3["scenarios"][1]["links"]
    links.append(dict(links[0], identifier="feedback", cause="aov", effect="order_splitting"))
    with pytest.raises(ValueError, match="feedback"):
        compile_batch(source, payload3)


@pytest.mark.parametrize("limits", [{"depth": 3}, {"nodes": 4}, {"edges": 3}, {"scenarios": 7}])
def test_limits(source, payload3, limits):
    with pytest.raises(ValueError):
        compile_batch(source, payload3, **limits)


def test_compound_budget(source, payload3):
    assert len(compile_batch(source, payload3, compounds=0)) == 8
    assert len(compile_batch(source, payload3, compounds=1)) == 9
    assert len(compile_batch(source, payload3, scenarios=10)) == 10
    assert len(compile_batch(source, payload3, nodes=5)) == 10


def test_interaction_and_shared_nodes(source, payload3):
    cases = {s.components: s for s in compile_batch(source, payload3)}
    joint = cases["demand_growth", "splitting"]
    assert {c.variable: c.direction for c in joint.changes} == {
        "orders": "increase", "order_splitting": "increase",
        "aov": "decrease", "contribution": "decrease"}
    assert "additivity" in joint.uncertainty
    shared = cases["delivery_spend", "warehouse_pressure"]
    assert len(shared.links) == 3
    assert len([e for e in shared.links if e.effect == "orders"]) == 1
    converging = cases["carrier_surcharge", "delivery_spend"]
    assert len([e for e in converging.links if e.effect == "delivery_expenditure"]) == 2


@pytest.mark.parametrize("conflict", ["direction", "assumption", "unrelated"])
def test_incompatible_pair(source, payload3, conflict):
    payload3["interactions"] = payload3["interactions"][:1]
    growth, split = payload3["scenarios"][:2]
    link = growth["links"][0]
    if conflict == "direction":
        link.update(effect="aov", direction="increase")
    elif conflict == "assumption":
        link.update(assumption_key="basket", assumption="Customers abandon planned spending.")
    else:
        growth["constraints"] = ["c2"]
    assert not any(s.components for s in compile_batch(source, payload3))


def test_missing_component(source, payload3):
    payload3["interactions"][0]["left"] = "unknown"
    with pytest.raises(ValueError):
        compile_batch(source, payload3)


def test_dedup_and_priority(source, payload3):
    before = compile_batch(source, payload3)
    duplicate = deepcopy(payload3["scenarios"][1])
    duplicate.update(identifier="z_copy", description="A paraphrase")
    duplicate["links"].reverse()
    for edge in duplicate["links"]:
        edge["identifier"] = "dup_" + edge["identifier"]
    payload3["scenarios"].append(duplicate)
    payload3["interactions"].append(dict(left="demand_growth", right="z_copy", reasoning="Same"))
    payload3["scenarios"].reverse()
    payload3["interactions"].reverse()
    after = compile_batch(source, payload3)
    assert before == after
    ranking = prioritize(reversed(after))
    assert ranking == prioritize(before)
    assert ranking[0].components == ("demand_growth", "splitting")
    assert sum(factors(ranking[0]).values()) == 18
    assert [s.identifier for s in ranking if sum(factors(s).values()) == 11] == [
        "carrier_surcharge", "delivery_spend", "warehouse_pressure"]


@pytest.mark.parametrize("bad", ["{", "[]" , "x" * (MAX_OUTPUT + 1),
                                 '{"scenarios":[],"scenarios":[],"interactions":[]}'])
def test_budget_and_size(source, bad):
    provider = MockProvider(bad, bad, SCENARIOS.read_text())
    with pytest.raises(DiscoveryError) as failure:
        generate_scenarios(source, provider, Reviews())
    assert failure.value.requests == 2 and provider.calls == [False, True]


def test_repaired(source):
    provider = MockProvider("{}", SCENARIOS.read_text())
    result = generate_scenarios(source, provider, Reviews())
    assert result.requests == 2 and provider.calls == [False, True]
    assert result.scenarios[0].evidence_status == "user_provided"


def test_provider_schema():
    schema = json.dumps(scenario_schema())
    for key in ("$ref", "anyOf", "oneOf", "approval", "probability", "value", "bounds"):
        assert key not in schema


def test_changed_baseline_invalidates_reviews(source, payload3):
    first = compile_batch(source, payload3)[1]
    changed = source.original.model_copy(update={"decision": "Offer free delivery only to members"})
    second = compile_batch(source.model_copy(update={"original": changed}), payload3)[1]
    reviews = Reviews()
    reviews.decide(first, "approved")
    reviews.decide(first.links[0], "approved")
    assert first.baseline_ref != second.baseline_ref
    assert reviews.status(second) == reviews.status(second.links[0]) == "pending"


def test_scenario_cannot_relabel_origin(source, payload3):
    proposal = compile_batch(source, payload3)[1]
    data = proposal.model_dump(mode="json")
    data["evidence_status"] = "user_provided"
    with pytest.raises(ValidationError):
        type(proposal).model_validate_json(json.dumps(data))


def test_approved_bounds_are_unchanged(source, payload3):
    reviews = Reviews()
    bounds = source.draft.proposed_bounds[0]
    reviews.decide(bounds, "approved")
    payload3["scenarios"][1]["proposed_bounds"] = [{"variable": "order_splitting", "upper": 5}]
    with pytest.raises(DiscoveryError):
        generate_scenarios(source, MockProvider(json.dumps(payload3)), reviews, allow_repair=False)
    assert reviews.trusted_bounds(bounds) == bounds.bounds


def test_reject_cycle_even_when_merging_individually_valid_chains(source, payload3):
    a, b = payload3["scenarios"][:2]
    a["links"].append(dict(a["links"][0], identifier="to_aov", cause="orders",
                           effect="aov", direction="decrease"))
    b["links"].append(dict(b["links"][0], identifier="to_orders", cause="aov", effect="orders"))
    payload3["scenarios"] = [a, b]
    payload3["interactions"] = payload3["interactions"][:1]
    assert len(compile_batch(source, payload3)) == 3


def test_input_limit_precedes_request(source):
    data = source.model_dump(mode="json", exclude_computed_fields=True)
    data["draft"]["summary"] = "x" * 65536
    oversized = type(source).model_validate_json(json.dumps(data))
    provider = MockProvider()
    with pytest.raises(ValueError, match="64 KiB"):
        generate_scenarios(oversized, provider, Reviews())
    assert provider.calls == []
