"""End-to-end local history round trip with fresh connections and no external services."""
from unittest.mock import patch
from uuid import uuid4

from domino.engine.compiler import compile_tests
from domino.engine.runner import execute, run
from domino.engine.semantics import CompilationError
from domino.mutation.engine import experiment
from domino.persistence.history import History, temporary_history
from domino.persistence.storage import location
from domino.schemas.approval import Reviews
from domino.search.engine import replay, search
from scripts.demo_mutations import mutation_fixture, persist_fixture, review_items


def denied(operation, *args):
    try:
        operation(*args)
    except CompilationError:
        return
    raise AssertionError("inherited authority accepted")


def verify_recovery():
    """Reproduce the interruption and test successful copies on both sides of revocation."""
    with temporary_history() as name, History(name) as source:
        p, a, c, live = persist_fixture(source)
        root = c.version
        suite = compile_tests(p, a, live)
        target = "verify_" + uuid4().hex
        interrupted = "verify_" + uuid4().hex
        path = location(interrupted)
        source.copy_to(target)
        try:
            with patch("domino.persistence.storage.now", side_effect=OSError("marker failure")) as fault:
                try:
                    source.copy_to(interrupted)
                except OSError as error:
                    if str(error) != "marker failure":
                        raise
                else:
                    raise AssertionError("interruption did not occur")
            fault.assert_called_once()
            assert not path.exists()
            print("After SQLite backup: interrupted, destination absent")
            source.decide(root, c, "revoked", "fixture-review")
            assert live.approval(c) is None
            denied(experiment, p, a, c, live)
            with History(target) as restored:
                reviews = restored.reviews(root)
                assert not any(reviews.approval(x) for x in review_items(p, a, c))
                assert execute(p, a, reviews).status == run(suite, reviews).status == "INVALID"
                denied(search, p, a, c.stress, reviews)
                denied(replay, p, a, c.stress, reviews, (0, 0, 0, 0))
                denied(experiment, p, a, c, reviews)
                for item in review_items(p, a, c):
                    if item != c and item != c.stress:
                        restored.decide(root, item, "approved", "fresh-fixture-review")
                assert execute(p, a, reviews).status == "PASS"
                denied(search, p, a, c.stress, reviews)
                restored.decide(root, c.stress, "approved", "fresh-fixture-review")
                denied(experiment, p, a, c, reviews)
                restored.decide(root, c, "approved", "fresh-fixture-review")
                assert experiment(p, a, c, reviews)[0].consumed == c.evaluations
                assert live.approval(c) is None
                print("Source revoked. Inherited math, replay, search and mutation blocked.")
                print("Fresh fixture approvals restored execution only in the copy.")
        finally:
            location(target).unlink(missing_ok=True)


def verify():
    plan, anchor, cfg, fixture = mutation_fixture()
    with temporary_history() as name:
        with History(name) as store:
            root = store.create_decision(plan)
            keys = []
            for item in review_items(plan, anchor, cfg):
                assert fixture.approval(item)
                store.decide(root, item, "approved", "fixture-review")
                keys.append(store.save(root, item))
            comparison, search = experiment(plan, anchor, cfg, store.reviews(root))
            ids = store.archive(comparison, search)
            versions = store.history(plan.identifier)
            assert len(versions) == 1 + len(comparison.evaluated)
            assert all(store.reviews(v.identifier).status(v) == "pending" for v in versions[1:])
            before = tuple(store.events(root))
            try:
                with store.transaction():
                    store.decide(root, cfg, "revoked", "rollback-test")
                    store.save(root, {"approved": True})
            except ValueError:
                pass
            else:
                raise AssertionError("unexpected record accepted")
            assert tuple(store.events(root)) == before
        with History(name) as store:
            old, stress = [store.get(k) for k in ids]
            assert old == comparison and stress == search
            assert store.history(plan.identifier) == versions
            assert store.version(root).plan == plan
            p, a, *_, c = [store.get(k) for k in keys]
            reviews = store.reviews(root)
            assert Reviews.fingerprint(p) == root
            assert all(reviews.approval(store.get(k)) for k in keys)
            witness = stress.retained[0]
            repeat = replay(p, a, stress.config, reviews, witness.observation.point)
            recovered = next(w for w in repeat.retained if w.identifier == witness.identifier)
            assert recovered.observation.tests == witness.observation.tests
            assert experiment(p, a, c, reviews) == (old, stress)
            store.decide(root, c, "revoked", "fixture-review")
            try:
                experiment(p, a, c, reviews)
            except CompilationError:
                pass
            else:
                raise AssertionError("historical receipt bypassed revocation")
            assert store.get(ids[0]) == old and store.version(root).plan == plan
            events = [event for v in versions for event in store.events(v.identifier)]
            print(len(versions), "versions,", len(events), "audit events,", len(stress.failure_index),
                  "counterexample keys,", len(stress.retained), "full witnesses")
            print("Reopen, fingerprints, rollback, replay, comparison and revocation passed")


if __name__ == "__main__":
    verify()
    verify_recovery()
