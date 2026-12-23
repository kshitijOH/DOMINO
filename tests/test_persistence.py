import sqlite3
import subprocess
from decimal import Decimal
from uuid import uuid4

import pytest

from domino.engine.semantics import CompilationError
from domino.mutation.engine import experiment
from domino.persistence import storage
from domino.persistence.history import History, temporary_history
from domino.schemas.approval import Reviews
from scripts.demo_mutations import mutation_fixture, review_items
from scripts.verify_persistence import verify


@pytest.fixture
def db():
    with temporary_history() as name, History(name) as h:
        yield h, name


def prepare(h):
    p, a, cfg, _ = mutation_fixture()
    root = h.create_decision(p)
    for item in review_items(p, a, cfg):
        h.decide(root, item, "approved", "fixture-review")
    return p, a, cfg, h.reviews(root)


def test_reopen_reproduce_and_rollback():
    verify()


def test_schema_and_git(db):
    h, name = db
    assert h.db.execute("PRAGMA foreign_keys").fetchone() == (1,)
    assert h.db.execute("PRAGMA user_version").fetchone() == (1,)
    assert storage.location(name).stat().st_mode & 0o777 == 0o600
    assert storage.DATA.stat().st_mode & 0o777 == 0o700
    for suffix in ("", "-wal", "-journal", "-shm"):
        subprocess.run(["git", "check-ignore", "-q", "data/" + name + ".sqlite3" + suffix], check=True)
    with pytest.raises(sqlite3.IntegrityError):
        h.db.execute("INSERT INTO versions VALUES('id','absent',NULL,'unknown','now')")


@pytest.mark.parametrize("name", ["", ".", "..", "/absolute", "../other", "a/b", "data/x",
                                  "a.sqlite3", "a?mode=ro", "a\\b", "file:test", ":memory:", "a"*65])
def test_invalid_path(name):
    with pytest.raises(ValueError):
        History(name, create=True)


def test_link_rejected(db):
    _, name = db
    link = uuid4().hex
    path = storage.location(link)
    path.symlink_to(storage.location(name))
    try:
        with pytest.raises(ValueError):
            History(link)
    finally:
        path.unlink()


def test_missing_and_existing(db):
    _, name = db
    with pytest.raises(FileNotFoundError):
        History(uuid4().hex)
    with pytest.raises(FileExistsError):
        History(name, create=True)


@pytest.mark.parametrize("statement", ["PRAGMA user_version=99", "DROP INDEX current_review"])
def test_unknown_schema(db, statement):
    h, name = db
    h.db.execute(statement)
    with pytest.raises(ValueError):
        History(name)


def test_sql_binding_and_history(db):
    h, _ = db
    raw = "x'); DROP TABLE decisions; --"
    plan = mutation_fixture()[0].model_copy(update={"identifier": raw})
    key = h.create_decision(plan)
    h.decide(key, plan, "approved", raw)
    assert h.history(raw)[0].plan == plan
    assert h.history("' OR 1=1 --") == ()
    with pytest.raises(sqlite3.IntegrityError):
        h.create_decision(plan)
    assert len(h.history(raw)) == 1


@pytest.mark.parametrize("payload", ["API_KEY=example", "password: example", "Bearer dummy"])
def test_sensitive_data_rejected(db, payload):
    h, _ = db
    plan = mutation_fixture()[0]
    root = h.create_decision(plan)
    with pytest.raises(ValueError):
        h.decide(root, plan, "approved", payload)
    with pytest.raises(ValueError):
        h.save(root, plan.model_copy(update={"objectives": (payload,)}))
    assert h.reviews(root).status(plan) == "pending"


def test_schema_invalid_and_oversized(db, monkeypatch):
    h, _ = db
    p, a, cfg, reviews = prepare(h)
    with pytest.raises(ValueError):
        h.save(cfg.version, reviews.approval(cfg))
    with pytest.raises(ValueError):
        h.save(cfg.version, cfg.model_copy(update={"evaluations": -1}))
    monkeypatch.setattr(storage, "MAX_BYTES", 16)
    with pytest.raises(ValueError):
        h.save(cfg.version, a)


def test_corruption_and_no_receipt_bypass(db):
    h, _ = db
    p, a, c, r = prepare(h)
    assert r.approval(c)
    key = h.save(c.version, c)
    h.db.execute("UPDATE records SET payload='{}' WHERE id=?", (key,))
    with pytest.raises(ValueError):
        h.get(key)
    with pytest.raises(ValueError):
        experiment(p, a, c, r)


def test_corrupt_metadata(db):
    h, _ = db
    p, a, c, r = prepare(h)
    h.db.execute("UPDATE approvals SET reviewer='changed'")
    with pytest.raises(ValueError):
        r.status(c)
    h.db.execute("UPDATE events SET event='changed'")
    with pytest.raises(ValueError):
        list(h.events(c.version))


def test_revocation_from_other_connection(db):
    h, name = db
    p, a, cfg, reviews = prepare(h)
    assert reviews.approval(cfg)
    with History(name) as other:
        other.decide(cfg.version, cfg, "revoked", "reviewer")
    assert not reviews.approval(cfg)
    with pytest.raises(CompilationError):
        experiment(p, a, cfg, reviews)
    with pytest.raises(ValueError):
        reviews.decide(cfg, "approved")
    h.decide(cfg.version, cfg, "rejected", "reviewer")
    assert reviews.status(cfg) == "rejected"
    assert reviews.status(cfg.model_copy(update={"ranking": "cost"})) == "pending"


def test_versions_adoption_and_decimal(db):
    h, _ = db
    args = prepare(h)
    p, _, cfg, reviews = args
    result, stress = experiment(*args)
    ref, _ = h.archive(result, stress)
    original, first, second, *_ = h.history(p.identifier)
    assert first.mutation.parent == second.mutation.parent == original.identifier
    assert original.mutation is None
    assert h.compare(original.identifier, first.identifier) == first.mutation.changes
    assert h.compare(first.identifier, second.identifier)["subsidy_fraction"] == (
        Decimal("0.50"), Decimal("0.95"))
    assert h.get(ref).model_dump_json() == result.model_dump_json()
    assert h.get(ref).evaluated[0].mutation.distance == result.evaluated[0].mutation.distance
    assert not h.reviews(first.identifier).approval(p)
    with pytest.raises(ValueError):
        h.select(first.identifier, "human")
    with pytest.raises(ValueError):
        h.decide(first.identifier, cfg, "approved", "human")
    h.decide(first.identifier, first, "approved", "human")
    h.select(first.identifier, "human")
    assert h.selected(p.identifier) == first
    assert list(h.events(first.identifier))[-1][2] == "selected"
    assert h.version(original.identifier) == original and h.get(ref) == result
    h.decide(first.identifier, first, "revoked", "human")
    assert h.selected(p.identifier) is None
    with pytest.raises(ValueError):
        h.select(first.identifier, "human")
    assert reviews.approval(cfg)


def test_rollback_on_invalid_branch(db):
    h, _ = db
    args = prepare(h)
    report, stress = experiment(*args)
    alt = report.evaluated[-1]
    altered = alt.model_copy(update={"mutation": alt.mutation.model_copy(update={"parent": "stale"})})
    invalid = report.model_copy(update={"evaluated": report.evaluated[:-1] + (altered,)})
    before = list(h.events(report.config.version))
    with pytest.raises(ValueError):
        h.archive(invalid, stress)
    assert list(h.events(report.config.version)) == before
    assert len(h.history(report.decision)) == 1


def test_local_snapshot_copy(db):
    h, _ = db
    p, _, cfg, _ = prepare(h)
    dest = uuid4().hex
    path = storage.location(dest)
    try:
        h.copy_to(dest)
        with History(dest) as copy:
            assert copy.version(cfg.version).plan == p
            assert not copy.reviews(cfg.version).approval(cfg)
            assert copy.db.execute("SELECT count(*) FROM approvals").fetchone()[0] > 0
            copy.decide(cfg.version, cfg, "approved", "new-review")
            assert copy.reviews(cfg.version).approval(cfg)
        with pytest.raises(FileExistsError):
            h.copy_to(dest)
    finally:
        path.unlink(missing_ok=True)


def test_scenario_and_hypothesis_review_history(db):
    from domino.generation.provider import MockProvider
    from domino.generation.scenarios import generate_scenarios
    from scripts.demo_scenarios import SCENARIOS, reference

    h, name = db
    _, source = reference()
    cases = generate_scenarios(source, MockProvider(SCENARIOS.read_text()), Reviews())
    proposal = next(s for s in cases.scenarios if s.links)
    root = h.create_decision(mutation_fixture()[0])
    pair = (proposal, proposal.links[0])
    keys = [h.save(root, x) for x in pair]
    for x in pair:
        assert h.reviews(root).status(x) == "pending"
        h.decide(root, x, "rejected", "local-review")
    with History(name) as other:
        assert [other.get(k) for k in keys] == list(pair)
        assert all(other.reviews(root).status(x) == "rejected" for x in pair)
