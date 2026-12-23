"""Offline subsidy comparison. Only the pinned hypothetical plan is reviewed here."""
import json
from pathlib import Path

from domino.mutation.engine import experiment
from domino.persistence.history import History, temporary_history
from domino.schemas.approval import Reviews
from domino.schemas.execution import NumericalScenario, Plan
from domino.schemas.mutation import MutationSpec
from domino.schemas.search import SearchSpec
from scripts.demo_adversarial_search import search_fixture

SOURCE = Path(__file__).resolve().parents[1] / "examples/free_delivery_mutation.json"
PIN = "f7343e362c739e0d30282c364d88bd93740262f481c74a1550d8ebbce17e4c54"


def fixture_definitions():
    plan, _, stress, _ = search_fixture()
    data = plan.model_dump(mode="json")
    data["identifier"] = "delivery_subsidy"
    data["original"]["facts"].append(dict(identifier="subsidy_fraction", unit="fraction",
        value=1, description="Business share of carrier cost", source="free_delivery_mutation.json"))
    contribution, expenditure = data["models"]
    contribution["model"]["version"] = "2"
    contribution["model"]["expression"]["right"]["right"]["identifier"] = "business_delivery_cost"
    business = json.loads(json.dumps(expenditure))
    business["model"].update(identifier="funded_spend", output_metric="business_delivery_expenditure")
    business["model"]["expression"]["right"]["identifier"] = "business_delivery_cost"
    data["models"].extend([business, dict(unit="INR/orders", model=dict(identifier="funded_unit",
        version="1", output_metric="business_delivery_cost", expression=dict(kind="binary",
        operator="*", left=dict(kind="variable", identifier="delivery_cost"),
        right=dict(kind="variable", identifier="subsidy_fraction"))))])
    rule = next(r for r in data["requirements"] if r["target_metric"] == "delivery_expenditure")
    rule.update(statement="Maximum monthly business-funded delivery expenditure",
                target_metric="business_delivery_expenditure", evidence_refs=["subsidy_experiment"])
    data["constraints"] = [r["statement"] for r in data["requirements"]]
    config = json.loads(SOURCE.read_bytes())
    data["assumptions"].append(dict(identifier="no_response", statement=config["limitations"],
                                     evidence_status="unverified_assumption"))
    plan = Plan.model_validate_json(json.dumps(data))
    anchor = NumericalScenario(identifier="full_subsidy", plan_ref=Reviews.fingerprint(plan),
        source=SOURCE.name, origin=plan.origin, overrides=())
    stress = SearchSpec.model_validate(dict(stress.model_dump(), identifier="subsidy_stress",
        plan_ref=anchor.plan_ref, scenario_ref=Reviews.fingerprint(anchor)))
    cfg = MutationSpec.model_validate_json(json.dumps(dict(config, version=anchor.plan_ref,
                                                           stress=stress.model_dump(mode="json"))))
    return plan, anchor, cfg


def review_items(plan, anchor, cfg):
    return (plan, anchor, *(e.model for e in plan.models), *plan.requirements, *plan.assumptions,
            *(c.spec.model for c in cfg.stress.constraints), cfg.stress, cfg)


def mutation_fixture():
    args = fixture_definitions()
    if Reviews.fingerprint(args[2]) != PIN:
        raise ValueError("fixture requires review")
    reviews = Reviews(fixture_only=True)
    for item in review_items(*args):
        reviews.decide(item, "approved")
    return *args, reviews


def persist_fixture(store):
    plan, anchor, cfg, fixture = mutation_fixture()
    root = store.create_decision(plan)
    for item in review_items(plan, anchor, cfg):
        if not fixture.approval(item):
            raise ValueError("unreviewed fixture item")
        store.decide(root, item, "approved", "fixture-review")
    return plan, anchor, cfg, store.reviews(root)


def demo():
    with temporary_history() as name:
        with History(name) as store:
            args = persist_fixture(store)
            result, search = experiment(*args)
            key, _ = store.archive(result, search)
        with History(name) as reopened:
            versions = reopened.history(result.decision)
            restored = reopened.get(key)
            if restored != result or len(versions) != 1 + len(result.evaluated):
                raise ValueError("incomplete experiment history")
            return restored


if __name__ == "__main__":
    print(demo().model_dump_json(indent=2))
