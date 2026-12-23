"""Offline only. Both the Phase 4 fixture and separate stress manifest are pinned."""
import json
from hashlib import sha256
from pathlib import Path

from domino.schemas.approval import Reviews
from domino.schemas.discovery import ProposedAssumption
from domino.schemas.execution import NumericalScenario, Plan
from domino.schemas.search import SearchSpec
from domino.search.engine import search
from scripts.demo_decision_tests import ORIGIN, reviewed_fixture

CONFIG = Path(__file__).resolve().parents[1] / "examples/free_delivery_search.json"
REVIEWED_CONFIG = "cca323cd722721c9c628eb46293da52d39ade9b831833f46423be48e60880375"


def search_fixture():
    raw = CONFIG.read_bytes()
    if sha256(raw).hexdigest() != REVIEWED_CONFIG:
        raise ValueError("changed stress fixture requires a new review")
    original, _, _ = reviewed_fixture()
    config = json.loads(raw)
    # The original fixed-volume assumption applied to the three reference cases.
    # This independent stress assignment explicitly varies volume across cases.
    assumption = ProposedAssumption(identifier="stress_volume", statement=config["rationale"],
                                    evidence_status="unverified_assumption")
    plan = Plan.model_validate(dict(original.model_dump(), identifier="free_delivery_stress",
                                    assumptions=(assumption,)))
    anchor = NumericalScenario(identifier="expected", origin=ORIGIN, source="free_delivery.json",
                               plan_ref=Reviews.fingerprint(plan), overrides=())
    spec = SearchSpec.model_validate_json(json.dumps(dict(
        config, plan_ref=anchor.plan_ref, scenario_ref=Reviews.fingerprint(anchor))))
    reviews = Reviews(fixture_only=True)
    for item in (plan, assumption, *plan.requirements, *(m.model for m in plan.models),
                 anchor, spec.constraints[0].spec.model, spec):
        reviews.decide(item, "approved")
    return plan, anchor, spec, reviews


if __name__ == "__main__":
    print(search(*search_fixture()).model_dump_json(indent=2))
