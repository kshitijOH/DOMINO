"""Separate, explicitly authorized single-request scenario verification."""
import json
import os

from domino.config import load_settings
from domino.generation.errors import DiscoveryError
from domino.generation.scenarios import ScenarioGemini, generate_scenarios
from domino.schemas.approval import Reviews
from scripts.demo_scenarios import reference


def main():
    # Only the local .env supplies credentials for this process.
    for key in ("GOOGLE_API_KEY", "GEMINI_API_KEY", "GEMINI_MODEL"):
        os.environ.pop(key, None)
    _, discovery = reference()
    reviews = Reviews()
    try:
        provider = ScenarioGemini(load_settings())
        result = generate_scenarios(discovery, provider, reviews, fixture=True, allow_repair=False)
    except DiscoveryError as exc:
        raise SystemExit(f"{exc} (attempts={exc.requests})") from None
    # Do not print unconstrained provider prose, IDs, or the original input.
    proposals = result.scenarios
    links = [edge for item in proposals for edge in item.links]
    print(json.dumps({
        "requests": result.requests,
        "response": str(provider.response_info),
        "scenarios_including_baseline": len(proposals),
        "categories": sorted({s.category for s in proposals}),
        "compounds": sum(bool(s.components) for s in proposals),
        "link_appearances": len(links),
        "all_pending": all(reviews.status(x) == "pending" for x in (*proposals, *links)),
    }, indent=2))


if __name__ == "__main__":
    main()
