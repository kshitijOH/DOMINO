"""Recovery failures must never expose inherited authority."""
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

import pytest

from domino.engine.runner import execute
from domino.persistence import storage
from domino.persistence.history import History
from scripts.demo_mutations import persist_fixture, review_items
from scripts.verify_persistence import verify_recovery


@pytest.fixture
def source(monkeypatch):
    # Private namespace for each test, including crashes and deliberate cleanup failures.
    storage.location("probe")
    with TemporaryDirectory(dir=storage.DATA) as directory:
        monkeypatch.setattr(storage, "DATA", Path(directory))
        with History("original", create=True) as db:
            yield db, persist_fixture(db)


def test_checkpoint_reproduction():
    verify_recovery()


@pytest.mark.parametrize("stage", ["create", "backup", "copied", "transaction", "committed",
                                   "verification", "publish"])
def test_faults_before_publication(source, monkeypatch, stage):
    db, (_, _, c, live) = source
    before = storage.location("original").read_bytes()
    original_mark = storage._mark
    original_boundary = storage._boundary

    def fault(*args, **kwargs):
        raise OSError(stage)

    def interrupt(src, dst):
        src.backup(dst, pages=1, progress=fault)

    def rollback(dest, name):
        original_mark(dest, name)
        assert dest.in_transaction
        fault()

    def check_boundary(dest, name, *, fresh=False):
        if fresh:
            assert not dest.in_transaction
            if stage == "verification":
                dest.execute("UPDATE restores SET approval_floor=0")
            else:
                fault()
        return original_boundary(dest, name, fresh=fresh)

    if stage == "create":
        monkeypatch.setattr(storage.tempfile, "mkdtemp", fault)
    elif stage == "backup":
        monkeypatch.setattr(storage, "_copy", interrupt)
    elif stage == "copied":
        monkeypatch.setattr(storage, "_mark", fault)
    elif stage == "transaction":
        monkeypatch.setattr(storage, "_mark", rollback)
    elif stage == "publish":
        monkeypatch.setattr(os, "link", fault)
    else:
        monkeypatch.setattr(storage, "_boundary", check_boundary)
    with pytest.raises(ValueError if stage == "verification" else OSError):
        db.copy_to("result")
    assert not storage.location("result").exists()
    assert not list(storage.DATA.glob(".restore-*"))
    assert storage.location("original").read_bytes() == before and live.approval(c)


def test_boundary_transaction_rolls_back(source, monkeypatch):
    db, _ = source
    original = storage._mark

    def fail(dest, name):
        original(dest, name)
        raise KeyboardInterrupt

    monkeypatch.setattr(storage, "_mark", fail)
    monkeypatch.setattr(storage, "_cleanup", lambda path: None)
    with pytest.raises(KeyboardInterrupt):
        db.copy_to("result")
    orphan, = storage.DATA.glob(".restore-*/snapshot.sqlite3")
    with sqlite3.connect(orphan) as audit:
        assert audit.execute("SELECT count(*) FROM restores").fetchone() == (1,)
    audit.close()
    with pytest.raises(ValueError):
        History(str(orphan))
    assert not storage.location("result").exists()


def test_process_exit_after_backup(source):
    db, (_, _, cfg, live) = source
    code = """
import os, sys
from pathlib import Path
from domino.persistence import storage
from domino.persistence.history import History
storage.DATA = Path(sys.argv[1])
def terminate(db, name):
    os._exit(73)
storage._mark = terminate
with History("original") as h:
    h.copy_to("result")
"""
    process = subprocess.run([sys.executable, "-c", code, str(storage.DATA)])
    assert process.returncode == 73
    orphan, = storage.DATA.glob(".restore-*/snapshot.sqlite3")
    assert orphan.stat().st_mode & 0o777 == 0o600
    assert orphan.parent.stat().st_mode & 0o777 == 0o700
    assert live.approval(cfg)
    for name in (str(orphan.relative_to(storage.DATA)), orphan.parent.name):
        with pytest.raises(ValueError):
            History(name)
    with pytest.raises(FileNotFoundError):
        History("result")


@pytest.mark.parametrize("mode", ["DELETE", "WAL"])
def test_atomic_standalone_copy(source, monkeypatch, mode):
    db, (plan, anchor, cfg, live) = source
    assert db.db.execute("PRAGMA journal_mode=" + mode).fetchone()[0] == mode.lower()
    key = db.save(cfg.version, execute(plan, anchor, live))
    original = os.link

    def publish(stage, target):
        assert not target.exists()
        assert stage.stat().st_dev == target.parent.stat().st_dev
        assert stage.stat().st_mode & 0o777 == 0o600
        assert list(stage.parent.iterdir()) == [stage]
        with pytest.raises(FileNotFoundError):
            History("result")
        original(stage, target)

    monkeypatch.setattr(os, "link", publish)
    db.copy_to("result")
    with History("result") as copy:
        assert copy.db.execute("PRAGMA journal_mode").fetchone() == ("delete",)
        assert copy.get(key) == db.get(key)
        assert copy.db.execute("SELECT count(*) FROM approvals").fetchone()[0] > 0
        assert execute(plan, anchor, copy.reviews(cfg.version)).status == "INVALID"
        assert live.approval(cfg)


@pytest.mark.parametrize("statement", [
    "DELETE FROM recovery", "DELETE FROM restores", "UPDATE restores SET approval_floor=0",
    "UPDATE restores SET approval_floor=-1", "UPDATE recovery SET checksum='bad'",
    "UPDATE recovery SET marker=999", "DROP TABLE recovery",
])
def test_missing_or_invalid_boundary_denies_live_and_reopened_reviews(source, statement):
    db, (p, a, c, _) = source
    db.copy_to("result")
    with History("result") as dest, History("result") as other:
        r = dest.reviews(c.version)
        other.decide(c.version, c, "approved", "new-review")
        assert r.approval(c)
        other.db.execute(statement)
        with pytest.raises(ValueError):
            r.approval(c)
        with pytest.raises(ValueError):
            dest.decide(c.version, c, "approved", "new-review")
    with History("result") as dest:
        assert dest.version(c.version).plan == p
        result = execute(p, a, dest.reviews(c.version))
        assert result.status == "INVALID" and not result.models and not result.tests


def test_raw_database_copy_cannot_reuse_approvals(source):
    db, (_, _, c, _) = source
    with History("unexpected", create=True) as other:
        db.db.backup(other.db)
    with History("unexpected") as other:
        with pytest.raises(ValueError):
            other.reviews(c.version).approval(c)


def test_restore_chain_and_revocation(source):
    db, (p, a, c, live) = source
    db.decide(c.version, c, "revoked", "test")
    assert not live.approval(c)
    db.copy_to("first")
    with History("first") as first:
        assert not first.reviews(c.version).approval(c)
        for item in review_items(p, a, c):
            first.decide(c.version, item, "approved", "fresh")
        assert first.reviews(c.version).approval(c)
        first.copy_to("second")
    with History("second") as second:
        assert all(second.reviews(c.version).approval(item) is None for item in review_items(p, a, c))


def test_selection_does_not_carry_over(source):
    db, (p, _, c, _) = source
    v = db.version(c.version)
    db.decide(c.version, v, "approved", "test")
    db.select(c.version, "test")
    db.copy_to("result")
    with History("result") as dest:
        assert dest.selected(p.identifier) is None
        with pytest.raises(ValueError):
            dest.select(c.version, "test")
        dest.decide(c.version, v, "approved", "new-review")
        assert dest.selected(p.identifier) is None
        dest.select(c.version, "new-review")
        assert dest.selected(p.identifier) == v


def test_competing_destination_survives(source, monkeypatch):
    db, (p, _, _, _) = source
    original = os.link
    def compete(stage, target):
        with History("result", create=True) as other:
            other.create_decision(p)
        original(stage, target)
    monkeypatch.setattr(os, "link", compete)
    with pytest.raises(FileExistsError):
        db.copy_to("result")
    with History("result") as other:
        assert other.db.execute("SELECT count(*) FROM approvals").fetchone() == (0,)
        assert other.history(p.identifier)[0].plan == p


@pytest.mark.parametrize("suffix", ["", "-journal", "-wal", "-shm"])
def test_existing_files_untouched(source, suffix):
    db, _ = source
    path = Path(str(storage.location("result")) + suffix)
    path.write_bytes(b"preserve")
    with pytest.raises(FileExistsError):
        db.copy_to("result")
    assert path.read_bytes() == b"preserve"


def test_cleanup_interruption_after_link(source, monkeypatch):
    db, (_, _, c, _) = source
    def fail(path):
        raise OSError("cleanup interrupted")
    monkeypatch.setattr(storage, "_cleanup", fail)
    with pytest.raises(OSError, match="cleanup interrupted"):
        db.copy_to("result")
    with pytest.raises(ValueError, match="unsafe database file"):
        History("result")
    # Simulate finishing the unlink of this test's own staging name.
    orphan, = storage.DATA.glob(".restore-*/snapshot.sqlite3")
    orphan.unlink()
    with History("result") as restored:
        assert restored.reviews(c.version).approval(c) is None


def test_backup_path_restrictions(source):
    db, _ = source
    for name in ("../escape", ".restore-abc", "nested/result", "/absolute", "bad.sqlite3"):
        with pytest.raises(ValueError):
            db.copy_to(name)
    with pytest.raises(FileExistsError):
        db.copy_to("original")
    with db.transaction(), pytest.raises(ValueError):
        db.copy_to("result")


def test_cleanup_failure_before_publication_preserves_unrelated_files(source, monkeypatch):
    db, (_, _, c, live) = source
    def stop(dest, name):
        raise OSError("after backup")
    def cleanup(path):
        raise OSError("cannot remove staging file")
    sentinel = storage.DATA / "unrelated"
    sentinel.write_text("untouched")
    monkeypatch.setattr(storage, "_mark", stop)
    monkeypatch.setattr(storage, "_cleanup", cleanup)
    with pytest.raises(OSError, match="cannot remove"):
        db.copy_to("result")
    assert sentinel.read_text() == "untouched" and live.approval(c)
    with pytest.raises(FileNotFoundError):
        History("result")
    orphan, = storage.DATA.glob(".restore-*/snapshot.sqlite3")
    with pytest.raises(ValueError):
        History(str(orphan.relative_to(storage.DATA)))


def test_stored_witness_replay_needs_new_search_review(source):
    from domino.engine.semantics import CompilationError
    from domino.search.engine import replay, search
    db, (p, a, c, live) = source
    report = search(p, a, c.stress, live)
    key = db.save(c.version, report)
    db.copy_to("result")
    with History("result") as dest:
        recovered = dest.get(key)
        assert recovered == report
        witness = recovered.retained[0]
        for item in review_items(p, a, c):
            if item not in (c.stress, c):
                dest.decide(c.version, item, "approved", "fresh")
        reviews = dest.reviews(c.version)
        with pytest.raises(CompilationError):
            replay(p, a, recovered.config, reviews, witness.observation.point)
        dest.decide(c.version, recovered.config, "approved", "fresh")
    with History("result") as dest:
        replayed = replay(p, a, recovered.config, dest.reviews(c.version), witness.observation.point)
        result = next(w for w in replayed.retained if w.identifier == witness.identifier)
        assert result.observation.tests == witness.observation.tests
        assert dest.get(key) == report
