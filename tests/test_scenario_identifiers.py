"""Synthetic wire responses only. The Phase 7.6 raw response is unavailable."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from domino.generation.errors import DiscoveryError
from domino.generation.provider import MockProvider
from domino.generation.scenarios import ScenarioGemini, generate_scenarios
from domino.lab import discovery
from domino.lab.configuration import INVENTORY
from domino.lab.workspace import Lab, create
from domino.persistence import storage
from domino.persistence.history import History
from domino.schemas.approval import Reviews
from scripts.demo_scenarios import SCENARIOS, reference


def slots():
    schema = ScenarioGemini.schema()["properties"]
    case = schema["scenarios"]["items"]["properties"]
    pair = schema["interactions"]["items"]["properties"]
    assert case["identifier"] == pair["left"] == pair["right"]
    return case["identifier"]["enum"]


def delivery(payload):
    provider = MockProvider(json.dumps(payload))
    try:
        return generate_scenarios(reference()[1], provider, Reviews(), fixture=True,
                                  allow_repair=False).scenarios
    finally:
        assert provider.calls == [False]


@pytest.mark.parametrize("reserved", ["baseline", "joint_", "joint_pair"])
def test_reserved_reproduction_and_prevention(reserved):
    payload = json.loads(SCENARIOS.read_text())
    payload["scenarios"] = payload["scenarios"][:1]
    payload["interactions"] = []
    case = payload["scenarios"][0]
    case["identifier"] = reserved
    with pytest.raises(DiscoveryError) as err:
        delivery(payload)
    assert "reference at $.scenarios[0].identifier: reserved_id" in str(err.value)
    assert reserved not in slots()
    case["identifier"] = slots()[0]
    baseline, proposal = delivery(payload)
    assert (baseline.identifier, proposal.identifier) == ("baseline", "s01")
    assert not baseline.links and baseline.evidence_status == "hypothetical_fixture"
    assert proposal.links[0].effect == case["links"][0]["effect"]


def test_catalog_and_compound_references():
    assert slots() == [f"s{i:02d}" for i in range(1, 24)]
    payload = json.loads(SCENARIOS.read_text())
    legacy = delivery(payload)
    ids = {}
    for case, slot in zip(payload["scenarios"], slots()):
        ids[case["identifier"]] = slot
        case["identifier"] = slot
    for pair in payload["interactions"]:
        for side in ("left", "right"):
            pair[side] = ids[pair[side]]
    records = delivery(payload)
    assert len(records) == len(legacy) == 11
    by_id = {r.identifier: r for r in records}
    for old in legacy[1:]:
        if old.components:
            components = {ids[name] for name in old.components}
            assert any(set(r.components) == components for r in records)
        else:
            new = by_id[ids[old.identifier]]
            assert new.links == old.links and new.changes == old.changes
    payload["scenarios"].reverse()
    assert [Reviews.fingerprint(r) for r in records] == [
        Reviews.fingerprint(r) for r in delivery(payload)]


@pytest.mark.parametrize("path,value,reason", [
    ("identifier", "splitting", "duplicate_id"),
    ("identifier", "s-01", "string_pattern_mismatch"),
    ("links.0.identifier", "splitting_0", "duplicate_link_id"),
    ("links.0.effect", "s01", "unknown_effect"),
    ("events", ["decision"], "ambiguous_node"),
    ("events", ["orders"], "ambiguous_node"),
])
def test_invalid_ids(path, value, reason):
    payload = json.loads(SCENARIOS.read_text())
    obj = payload["scenarios"][0]
    *parts, field = path.split(".")
    for part in parts:
        obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    obj[field] = value
    with pytest.raises(DiscoveryError, match=reason):
        delivery(payload)


@pytest.mark.parametrize("missing", ["baseline", "joint_example", "s23"])
def test_no_reference_aliases(missing):
    payload = json.loads(SCENARIOS.read_text())
    payload["interactions"][0]["left"] = missing
    with pytest.raises(DiscoveryError, match="unknown_scenario_id"):
        delivery(payload)


def test_inventory_receipt_and_failed_submission(monkeypatch):
    storage.location("probe")
    with TemporaryDirectory(dir=storage.DATA) as tmp:
        monkeypatch.setattr(storage, "DATA", Path(tmp))
        name = create(document=INVENTORY.read_bytes())
        with History(name) as db:
            lab = Lab.load(db)
            batch, = discovery.generate(lab, offline=True)
            mock = discovery.training_provider(lab, causal=True)
            payload = json.loads(mock.generate("", repair=False))
            case = payload["scenarios"][0]
            case["identifier"] = slots()[0]
            case["links"][0]["identifier"] = "s01_a"
            monkeypatch.setattr(discovery, "training_provider",
                                lambda *_: MockProvider(json.dumps(payload)))
            records, seq, key = discovery.submit_generation(lab, batch, offline=True)
            assert lab.saved(key).batch == Reviews.fingerprint(batch)
            assert lab.saved(key).source == "offline double"
            case["identifier"] = "baseline"
            with pytest.raises(DiscoveryError, match="reserved_id"):
                discovery.submit_generation(lab, batch, offline=True)
        with History(name) as db:
            lab = Lab.load(db)
            assert set(lab.scenario_runs()) == {seq}
            assert lab.scenario_runs()[seq] == lab.saved(key)
            assert all(lab.status(lab.root, x) == "pending"
                       for s in records for x in (s, *s.links))
            assert not any(lab.events(k) for k in ("execution", "search", "comparison"))
