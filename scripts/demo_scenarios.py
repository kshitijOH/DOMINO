"""Phase 3 offline demonstration using only hypothetical fixture inputs."""
import json
from pathlib import Path

from domino.engine.scenarios import factors, prioritize
from domino.generation.discovery import discover
from domino.generation.provider import MockProvider
from domino.generation.scenarios import generate_scenarios
from domino.graph.causal import catalog
from domino.schemas.approval import Reviews
from scripts.test_discovery import fixture, mock_draft

SCENARIOS = Path(__file__).resolve().parents[1] / "examples/free_delivery_scenarios.json"


def reference():
    spec, original = fixture()
    discovery = discover(original, MockProvider(json.dumps(mock_draft(spec))))
    return spec, discovery


def report(result, discovery, reviews):
    refs = catalog(discovery)
    rows = []
    for item in prioritize(result.scenarios):
        scores = factors(item)
        rows.append(dict(
            proposal=item.model_dump(), review=reviews.status(item),
            link_reviews={e.identifier: reviews.status(e) for e in item.links},
            review_points=sum(scores.values()), factors=scores,
        ))
    return dict(
        notice="Hypotheses for review only. Points are not probabilities. No model was executed.",
        scenario_requests=result.requests, objectives=refs["objectives"],
        constraints=refs["constraints"], scenarios=rows,
    )


def demo():
    spec, discovery = reference()
    reviews = Reviews()
    result = generate_scenarios(discovery, MockProvider(SCENARIOS.read_text()), reviews,
                                fixture=True, allow_repair=False)
    output = report(result, discovery, reviews)
    output["hypothetical_fixture_inputs"] = discovery.original.model_dump()
    output["hypothetical_references_only"] = [s.model_dump() for s in spec.scenarios]
    return output


if __name__ == "__main__":
    print(json.dumps(demo(), indent=2))
