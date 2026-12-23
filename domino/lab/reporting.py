"""Bounded exports from validated historical records. No review receipts."""
import json

from domino.schemas.laboratory import Ledger
from .configuration import clean, expression

MAX_EXPORT = 2_000_000


def public(value):
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    if isinstance(value, dict):
        return {k:public(v) for k,v in value.items() if k not in {
            "authorization", "authorization_ref", "approvals", "fingerprint", "reviewer"}}
    if isinstance(value, (list, tuple)):
        return [public(v) for v in value]
    if isinstance(value, str):
        clean(value)
    return value


def encoded(data):
    text = json.dumps(public(data), sort_keys=True, indent=2, ensure_ascii=False, default=str,
                      allow_nan=False)
    if len(text.encode()) > MAX_EXPORT:
        raise ValueError("report too large")
    return text


def boundaries(search, rows):
    axes = {a.variable:a for a in search.config.axes}
    units = {t.requirement.identifier:t.requirement.unit for t in search.baseline.tests}
    by_point = {r.ticks:r for r in rows if not r.additional}
    for t in search.transitions:
        axis = axes[t.variable]
        detail = dict(variable=t.variable, requirement=t.requirement, resolution=axis.step,
                      unit=axis.unit, margin_unit=units[t.requirement], adjacent=t.adjacent_ticks)
        for status, value in (("PASS", t.passing), ("FAIL", t.failing)):
            ticks = tuple(a.lattice[2] if a != axis else int((value-a.lattice[0])/a.lattice[1])
                          for a in axes.values())
            env = by_point.get(ticks)
            test = env.original.tests[t.requirement] if env else None
            if test and (test.status != status or env.inputs[t.variable] != value):
                raise ValueError("invalid interval")
            detail[status] = dict(value=value, margin=test.margin if test else None,
                                  assignment=env.inputs if env else None)
        yield detail


def executive(lab):
    def last(kind):
        events = lab.events(kind)
        return lab.saved(events[0][3]) if events else None

    p = lab.plan
    selected = lab.store.selected(p.identifier)
    sections = {
        "Decision":dict(brief=lab.brief, original=p.original, version=lab.root,
                        origin=p.origin, objectives=p.objectives, selected=selected.identifier if selected else None),
        "Models":[dict(model=m.model.identifier, version=m.model.version, metric=m.model.output_metric,
                       unit=m.unit, expression=expression(m.model.expression), review=lab.status(lab.root,m.model))
                  for m in p.models],
        "Requirements":p.requirements,
        "Approved assumptions":[a for a in p.assumptions if lab.reviews.approval(a)],
        "Information gaps":p.gaps,
        "Hypotheses for review":[dict(id=x.identifier, state=lab.status(lab.root,x),
            description=x.description, uncertainty=x.uncertainty, evidence=x.evidence_status)
            for x in list(lab.scenarios())[-24:]],
        "Latest baseline":last("execution"),
        "Observed vulnerabilities":None,
        "Latest alternatives":None,
        "Limits":["Hypotheses are not measured effects. Sample results are not probabilities.",
                  "Local intervals only. No exhaustive coverage, optimality or business guarantees.",
                  "Latest results per run type. Missing values indicate unavailable information."],
    }
    s = last("search")
    if s:
        sections["Observed vulnerabilities"] = dict(counts=s.counts, worst=s.worst, smallest=s.smallest,
            counterexamples=s.failure_index, interactions=s.verified_interactions,
            interaction_example=s.smallest_interaction, intervals=s.transitions, omitted=s.transitions_omitted,
            termination=s.termination, budget=s.config.budget, limitations=s.limitations)
    r = last("comparison")
    if r:
        sections["Latest alternatives"] = dict(shared=len(r.environments), unmodelled=r.config.limitations,
            original=r.original, nondominated=r.nondominated, ranking=r.config.ranking,
            alternatives=[dict(id=a.mutation.identifier, changes=a.mutation.changes, repaired=len(a.repaired),
                remaining=len(a.remaining), new_failures=len(a.broken), cost_INR=a.cost, outcomes=a.summary)
                for a in r.evaluated])
    if s:
        ledger = next((x for x in lab.records(Ledger) if x.report == lab.events("search")[0][3]), None)
        rows = lab.observations(ledger) if ledger else ()
        if not rows and r and lab.events("search")[0][0] < lab.events("comparison")[0][0]:
            rows = r.environments
        sections["Observed vulnerabilities"].update(axes=s.config.axes, seed=s.config.seed,
            boundaries=list(boundaries(s, rows)), evaluations=s.evaluated)
    data = encoded(sections)
    md = "# DOMINO · Decision review\n\n"
    md += f"Local version {lab.root[:12]} · {lab.brief.classification}. "
    md += "Selected locally.\n\n" if selected else "No local selection.\n\n"
    baseline = sections["Latest baseline"]
    if baseline:
        md += f"**Baseline {baseline.status.value}** across {len(baseline.tests)} requirements.\n\n"
    if s:
        md += (f"**Latest search** evaluated {s.evaluated} assignments. "
               f"{s.counts['PASS']} passed and {s.counts['FAIL']} failed. "
               f"{s.verified_interactions} compound interactions were verified. "
               "These counts describe the sample only.\n\n")
    if r:
        md += ("| Alternative | Repaired | Remaining | Newly failing | Cost (INR) |\n"
               "|---|---:|---:|---:|---:|\n")
        for i, alt in enumerate(r.evaluated, 1):
            cost = alt.cost if alt.cost is not None else "Unknown"
            md += f"| {i} | {len(alt.repaired)} | {len(alt.remaining)} | {len(alt.broken)} | {cost} |\n"
        md += "\n"
    for title, value in json.loads(data).items():
        body = encoded(value).replace(chr(96), r"\u0060")
        md += f"## {title}\n\n" + chr(96)*3 + "json\n" + body + "\n" + chr(96)*3 + "\n\n"
    if len(md.encode()) > MAX_EXPORT:
        raise ValueError("report too large")
    return md, data
