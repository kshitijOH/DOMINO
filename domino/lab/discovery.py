"""Explicit discovery commands and an isolated, labelled offline training case."""
import json

from domino.config import load_settings
from domino.generation.discovery import discover, model_payload
from domino.generation.gemini_client import GeminiProvider
from domino.generation.provider import MockProvider
from domino.generation.scenarios import ScenarioGemini, generate_scenarios, scenario_context
from domino.schemas.approval import Reviews
from domino.schemas.discovery import DiscoveryResult, Draft
from domino.schemas.laboratory import Proposals, ScenarioRun
from domino.schemas.scenario import Limits

from .configuration import INVENTORY, configuration, decode


def training_case(lab):
    return lab.plan == configuration(INVENTORY.read_bytes())[0] and lab.brief.classification == "hypothetical"


def training_provider(lab, causal=False):
    if not training_case(lab):
        raise ValueError("offline example only")
    if causal:
        case = dict(identifier="shortage", description="A promotion may exhaust stock",
            category="external_disruption", trigger="Nearby store runs a promotion",
            horizon="short_term", uncertainty="Substitution unknown", impact="high",
            objectives=["o0"], constraints=["c0"], evidence_refs=["demand"], gaps=[], events=[],
            links=[dict(identifier="shortage_link", cause="decision", effect="demand",
                direction="increase", reasoning="Shoppers may switch stores if inventory is available",
                assumption_key="traffic", assumption="Nearby stock runs out")])
        return MockProvider(json.dumps(dict(scenarios=[case], interactions=[])))
    p = lab.plan
    draft = Draft(summary=p.original.decision, objectives=p.objectives, missing=(),
        models=tuple(m.model.model_copy(update={"identifier":"proposal_"+m.model.identifier})
                     for m in p.models), constraints=p.constraints, assumptions=(), proposed_bounds=(),
        questions=("How stable is lead time?",), limitations=("No delivery delays modelled",),
        warnings=("Hypothetical offline training proposal",))
    return MockProvider(draft.model_dump_json())


def context(lab, batch):
    if batch.original_ref != lab.root or batch not in lab.proposals():
        raise ValueError("unrelated proposals")
    return DiscoveryResult(original=lab.plan.original, draft=batch.draft, requests=batch.requests)


def _targets(lab):
    facts = {f.identifier for f in lab.plan.original.facts}
    return tuple(dict.fromkeys((r.target_metric, r.unit) for r in lab.plan.requirements
                               if r.target_metric not in facts))


def preview(lab, batch=None):
    if batch is None:
        return model_payload(lab.plan.original, _targets(lab))
    return scenario_context(context(lab, batch), lab.reviews, Limits(),
                            lab.brief.classification == "hypothetical")


def generate(lab, batch=None, *, offline=False, expected=None):
    return submit_generation(lab, batch, offline=offline, expected=expected)[0]


def submit_generation(lab, batch=None, *, offline=False, expected=None):
    if lab.reviews.fixture_only:
        raise ValueError("pinned workspace")
    if expected is not None and preview(lab, batch) != expected:
        raise ValueError("changed submission")
    if offline:
        provider = training_provider(lab, batch is not None)
    else:
        provider = (GeminiProvider if batch is None else ScenarioGemini)(load_settings())
    if batch is None:
        result = discover(lab.plan.original, provider, allow_repair=False, targets=_targets(lab))
        d = result.draft
        records = [Proposals(original_ref=lab.root, draft=d, requests=result.requests,
                             source="offline double" if offline else "Gemini")]
        proposed = (*d.models, *d.assumptions, *d.proposed_bounds)
    else:
        result = generate_scenarios(context(lab, batch), provider, lab.reviews,
            fixture=lab.brief.classification == "hypothetical", allow_repair=False)
        records = result.scenarios
        proposed = [x for s in records if s.links for x in (s, *s.links)]
    with lab.store.transaction():
        if any(lab.status(lab.root, x) != "pending" for x in proposed):
            raise ValueError("existing review collision")
        for record in records:
            decode(record.model_dump_json())
            target = lab.store.save(lab.root, record)
        if batch:
            target = lab.store.save(lab.root, ScenarioRun(batch=Reviews.fingerprint(batch),
                proposals=tuple(Reviews.fingerprint(s) for s in records),
                source="offline double" if offline else "Gemini"))
        # Identical content shares a record. Each committed submission has a distinct audit event.
        seq, = lab.store.db.execute(
            "SELECT max(seq) FROM events WHERE version=? AND event='archived' AND target=?",
            (lab.root, target)).fetchone()
    return records, seq, target
