"""Execute only the exact reviewed hypothetical fixture, with private local receipts."""
import json
from hashlib import sha256
from pathlib import Path

from domino.engine.compiler import compile_tests
from domino.engine.runner import run
from domino.schemas.approval import Reviews
from domino.schemas.decision_test import Specification
from domino.schemas.discovery import DiscoveryInput, Fact, ProposedAssumption
from domino.schemas.execution import ModelSpec, NumericalScenario, Override, Plan, Requirement

FIXTURE = Path(__file__).resolve().parents[1] / "examples/free_delivery.json"
REVIEWED = "0deb7f5d4de105c209424d9e488eb41ee733b8992391ca2f60e3c397234c02b6"
ORIGIN = "hypothetical_fixture"


def reviewed_fixture():
    """The fixture review covers only these bytes, including all three override sets."""
    raw = FIXTURE.read_bytes()
    if sha256(raw).hexdigest() != REVIEWED:
        raise ValueError("fixture changed, new review required")
    spec = Specification.model_validate_json(raw)
    facts = tuple(Fact(identifier=v.identifier, description=v.description, unit=v.unit,
                       value=v.value, source=f"/decision/variables/{i}/value")
                  for i, v in enumerate(spec.decision.variables))
    original = DiscoveryInput(decision=spec.decision.description, context=spec.decision.context,
                              facts=facts)
    statements = {
        "contribution": ("Minimum monthly contribution", "INR"),
        "delivery_expenditure": ("Maximum monthly delivery expenditure", "INR"),
        "orders": ("Monthly orders within warehouse capacity", "orders"),
    }
    rules = tuple(Requirement(**t.model_dump(), origin=ORIGIN,
                              statement=statements[t.target_metric][0], unit=statements[t.target_metric][1],
                              evidence_refs=(f"/tests/{i}/threshold",))
                  for i, t in enumerate(spec.tests))
    assumption = ProposedAssumption(**spec.decision.assumptions[0].model_dump(exclude={"human_approved"}))
    plan = Plan(identifier="free_delivery", original=original, origin=ORIGIN, gaps=(),
                assumptions=(assumption,), bounds=(), requirements=rules,
                models=tuple(ModelSpec(model=m, unit="INR") for m in spec.models),
                per_order=("aov", "delivery_cost", "existing_fee"),
                objectives=spec.decision.objectives, constraints=spec.decision.requirements)
    cases = tuple(NumericalScenario(
        identifier=s.identifier, origin=ORIGIN, plan_ref=Reviews.fingerprint(plan),
        source=f"/scenarios/{i}",
        overrides=tuple(Override(variable=k, value=v, source=f"/scenarios/{i}/overrides/{k}")
                        for k, v in s.overrides.items())) for i, s in enumerate(spec.scenarios))

    # Demonstration of the explicit fixture-only review requested for this checkpoint.
    # No generated proposal, remote response or caller-supplied model enters this scope.
    reviews = Reviews(fixture_only=True)
    reviews.decide(plan, "approved")
    reviews.decide(spec.models[0], "approved")  # orders * (aov * margin - delivery_cost)
    reviews.decide(spec.models[1], "approved")  # orders * delivery_cost
    reviews.decide(assumption, "approved")
    for item in (*rules, *cases):
        reviews.decide(item, "approved")
    return plan, cases, reviews


def demo():
    plan, cases, reviews = reviewed_fixture()
    reports = [run(compile_tests(plan, case, reviews), reviews) for case in cases]
    return {"classification": ORIGIN, "reviewed_fixture_sha256": REVIEWED,
            "reports": [report.model_dump(mode="json") for report in reports]}


if __name__ == "__main__":
    print(json.dumps(demo(), indent=2))
