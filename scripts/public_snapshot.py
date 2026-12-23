"""Offline maintainer tool. Export only reviewed fixture observations into the static site."""
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

from scripts import evaluate_release as study
from domino.search.domain import assignment
from domino.search.engine import sample

SITE = study.ROOT / "public_demo"
ALLOW = {"index.html", "lab.css", "demo.js", "snapshot.js", "mark.svg", "chain.svg"}
DIGEST = "90e4acd602fd38ba0e1bacb23bd362df3c74c118b3faf973469dcc2947f056de"


def snapshot():
    raw = (study.ROOT / "docs/evaluation.json").read_bytes()
    study.check(hashlib.sha256(raw).hexdigest() == DIGEST, "review the new release first")
    cases = json.loads(raw)["cases"]
    export = {}
    with study.isolated() as tmp, patch.object(study.storage, "DATA", Path(tmp)):
        for case in study.CASES:
            data = cases[case]
            with study.History(study.workspace(case)) as db:
                lab = study.Lab.load(db)
                spec = lab.stress
                report, observations = sample(lab.plan, lab.anchor, spec, lab.reviews)
                summary = json.loads(json.dumps(study.summary(report, observations), default=str))
                study.check(summary == data["search"], "search mismatch")
                rules = data["requirements"]
                rows = []
                for obs in observations:
                    values = assignment(spec, obs.point)
                    tests = study.row(obs.tests).tests
                    rows.append([[float(values[a.variable]) for a in spec.axes],
                                 [float(tests[k].actual) for k in rules],
                                 [float(tests[k].margin) for k in rules]])
                export[case] = dict(
                    objective=data["objectives"][0], facts=data["facts"], rules=rules,
                    axes=[a.variable for a in spec.axes], rows=rows,
                    interactions=report.verified_interactions,
                    breaks=data["search"]["boundaries"], matched=data["matched"],
                    policies=[{k:alt[k] for k in ("changes","repaired","remaining","introduced")}
                              for alt in data["paired"]["ranked"]],
                    limitations=data["limitations"])
    return "const SNAPSHOT = " + json.dumps(export, allow_nan=False, separators=(",", ":")) + ";\n"


def verify_tree():
    study.check(not SITE.is_symlink() and {p.name for p in SITE.iterdir()} == ALLOW, "unexpected path")
    for p in SITE.iterdir():
        study.check(not p.is_symlink() and p.is_file() and p.stat().st_nlink == 1, "unsafe file")
    study.check((SITE/"snapshot.js").read_text() == snapshot(), "snapshot changed")


if __name__ == "__main__":
    verify_tree()
    print("Six static files. All three observation ledgers reproduced.")
