"""Offline inventory exercise. All actions target disposable hypothetical records."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from domino.engine.semantics import CompilationError
from domino.lab.configuration import INVENTORY, portable
from domino.lab.discovery import generate
from domino.lab.reporting import boundaries, executive
from domino.lab.workspace import Lab, create
from domino.persistence import storage
from domino.persistence.history import History
from domino.schemas.laboratory import Ledger


def main():
    storage.location("probe")
    with TemporaryDirectory(dir=storage.DATA) as tmp, patch.object(storage, "DATA", Path(tmp)):
        name = create(document=INVENTORY.read_bytes())
        with History(name) as db:
            lab = Lab.load(db)
            batch, = generate(lab, offline=True)
            scenes = generate(lab, batch, offline=True)
            assert len(scenes) == 2 and all(lab.status(v,x) == "pending" for v,x in lab.register())
            try:
                lab.baseline()
            except CompilationError:
                pass
            else:
                raise AssertionError("pending execution")
            for item in lab.items:
                db.decide(lab.root, item, "approved", "inventory-test")
            baseline = lab.saved(lab.baseline())
            assert baseline.status == "PASS"
            print("Baseline", [(t.requirement.identifier, t.actual, t.margin) for t in baseline.tests])
            key, rows = lab.search()
            search = lab.saved(key)
            print("Stress", search.counts, search.verified_interactions, "interactions")
            print("Intervals", list(boundaries(search, rows)))
            assert search.counts["FAIL"] == 68 and search.evaluated == 96
            comparison = lab.saved(lab.compare()[0])
            print("Evaluations", comparison.consumed)
            for alt in comparison.evaluated:
                print(alt.mutation.changes, len(alt.repaired), len(alt.remaining), len(alt.broken))
            assert comparison.consumed == 384 and not db.selected(lab.plan.identifier)
            before = executive(lab)
            assert portable(lab)
        with History(name) as db:
            lab = Lab.load(db)
            assert lab.observations(next(lab.records(Ledger))) == rows
            assert before == executive(lab)
            point = search.failure_index[0][0]
            assert lab.replay(point).retained[0].observation.point == point
            with History(name) as other:
                other.decide(lab.root, lab.stress, "revoked", "inventory-test")
            try:
                lab.replay(point)
            except CompilationError:
                print("Reopen, exports, replay and cross-connection revocation verified")
            else:
                raise AssertionError("revoked replay")


if __name__ == "__main__":
    main()
