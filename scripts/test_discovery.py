"""Offline by default. Live mode requires explicit authorization and configuration."""
import argparse
from pathlib import Path

from domino.config import load_settings
from domino.generation.discovery import discover
from domino.generation.errors import DiscoveryError
from domino.generation.gemini_client import GeminiProvider
from domino.generation.provider import MockProvider
from domino.schemas.approval import Reviews
from domino.schemas.decision_test import Specification
from domino.schemas.discovery import DiscoveryInput, Fact


def fixture():
    path = Path(__file__).resolve().parents[1] / "examples/free_delivery.json"
    spec = Specification.model_validate_json(path.read_bytes())
    facts = [Fact(identifier=v.identifier, description=v.description, unit=v.unit,
                  value=v.value, source=f"/decision/variables/{i}/value")
             for i, v in enumerate(spec.decision.variables)]
    for i, test in enumerate(spec.tests):
        facts.append(Fact(identifier=test.identifier, description=f"{test.target_metric} {test.operator}",
                          unit="orders" if test.target_metric == "orders" else "INR",
                          value=test.threshold, source=f"/tests/{i}/threshold"))
    return spec, DiscoveryInput(decision=spec.decision.description,
                                context=spec.decision.context, facts=tuple(facts))


def mock_draft(spec):
    gaps = [
        ("demand_sensitivity", "Demand sensitivity to free delivery"),
        ("order_splitting", "Share of customers splitting orders"),
        ("delivery_variability", "Delivery cost variability"),
        ("margin_variability", "Product margin variability"),
    ]
    capacity = dict(identifier="capacity_model", version="1", output_metric="capacity_utilisation",
                    expression=dict(kind="binary", operator="/",
                                    left=dict(kind="variable", identifier="orders"),
                                    right=dict(kind="variable", identifier="orders_limit")))
    return dict(
        summary="Assess free delivery against contribution, budget and capacity.",
        objectives=list(spec.decision.objectives),
        missing=[dict(identifier=name, description=description,
                      unit="INR" if name == "delivery_variability" else "fraction",
                      value=None, evidence_status="ai_hypothesis") for name, description in gaps],
        models=[m.model_dump() for m in spec.models] + [capacity],
        constraints=[f"{t.target_metric} {t.operator} {t.identifier}" for t in spec.tests],
        assumptions=[a.model_dump(exclude={"human_approved"}) for a in spec.decision.assumptions],
        proposed_bounds=[dict(identifier="split_range", variable="order_splitting",
                              bounds=dict(lower=0, upper=1), evidence_status="unverified_assumption")],
        questions=[f"What data is available for {description.lower()}?" for _, description in gaps],
        limitations=["Demand response and customer behaviour are unknown."],
        warnings=["Projected orders are hypothetical. No models have been run."],
    )


def main():
    import json

    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--live", action="store_true")
    modes.add_argument("--approve-demo", action="store_true",
                       help="Approve only the offline contribution proposal for this run")
    args = parser.parse_args()
    spec, original = fixture()
    try:
        provider = (GeminiProvider(load_settings()) if args.live else
                    MockProvider(json.dumps(mock_draft(spec))))
        result = discover(original, provider, allow_repair=not args.live)
    except DiscoveryError as exc:
        parser.exit(1, f"{exc} (requests={exc.requests})\n")
    print(result.model_dump_json(indent=2))
    reviews = Reviews()
    draft = result.draft
    for item in (*draft.models, *draft.assumptions, *draft.proposed_bounds):
        print(item.identifier, reviews.status(item))
    if args.approve_demo:
        print(reviews.decide(draft.models[0], "approved").model_dump_json())
    if not args.live:
        print("Hypothetical fixture scenarios only", [s.model_dump() for s in spec.scenarios])


if __name__ == "__main__":
    main()
