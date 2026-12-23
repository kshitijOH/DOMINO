import pytest

from domino.schemas.approval import Reviews
from domino.schemas.discovery import Draft


@pytest.mark.parametrize("group", ["models", "assumptions", "proposed_bounds"])
def test_review(group, raw):
    item = getattr(Draft.model_validate_json(raw), group)[0]
    reviews = Reviews()
    assert reviews.status(item) == "pending"
    record = reviews.decide(item, "approved")
    assert record.identifier == item.identifier and record.fingerprint
    assert reviews.status(item) == "approved"
    assert Reviews().status(item) == "pending"
    reviews.decide(item, "rejected")
    assert reviews.status(item) == "rejected"


def test_changed_model(raw, payload):
    reviews = Reviews()
    reviews.decide(Draft.model_validate_json(raw).models[0], "approved")
    payload["models"][0]["expression"]["operator"] = "+"
    import json
    updated = Draft.model_validate_json(json.dumps(payload)).models[0]
    assert reviews.status(updated) == "pending"


def test_bounds(raw):
    proposal = Draft.model_validate_json(raw).proposed_bounds[0]
    reviews = Reviews()
    assert reviews.trusted_bounds(proposal) is None
    reviews.decide(proposal, "approved")
    assert reviews.trusted_bounds(proposal) == proposal.bounds
    reviews.decide(proposal, "rejected")
    assert reviews.trusted_bounds(proposal) is None
