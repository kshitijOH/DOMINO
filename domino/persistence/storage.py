"""SQLite schema v1. One private directory and an allowlist of JSON record types."""
import json
import os
import re
import sqlite3
import stat
import tempfile
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from domino.engine.runner import Report
from domino.mutation.results import Comparison
from domino.schemas.discovery import ProposedAssumption, ProposedBounds
from domino.schemas.execution import NumericalScenario, Plan, Requirement
from domino.schemas.laboratory import Brief, Ledger, Proposals, SamplePage, ScenarioRun
from domino.schemas.model import MathematicalModel
from domino.schemas.mutation import Mutation, MutationSpec, Version
from domino.schemas.scenario import Relationship, ScenarioProposal
from domino.schemas.search import SearchSpec
from domino.search.results import Robustness, Witness

DATA = Path(__file__).resolve().parents[2] / "data"
REVIEWABLE = (MathematicalModel, ProposedAssumption, ProposedBounds, ScenarioProposal,
              Relationship, NumericalScenario, Requirement, Plan, SearchSpec, MutationSpec, Version)
TYPES = {t.__name__: t for t in (*REVIEWABLE, Report, Robustness, Witness, Mutation, Comparison,
                                  Brief, Ledger, Proposals, SamplePage, ScenarioRun)}
MAX_BYTES = 8_000_000
SECRET = re.compile(r"(?i)AIza[\w-]{30,}|(?:api[_ -]?key|password|secret|access_token)\s*[:=]|"
                    r"bearer\s+\S+|-----BEGIN .*PRIVATE KEY|sk-[\w-]{20,}|://[^/\s]+:[^/\s]+@")
BOUNDARY_DDL = """CREATE TABLE recovery(id INTEGER PRIMARY KEY CHECK(id=1),
    marker INTEGER NOT NULL, event_floor INTEGER NOT NULL, checksum TEXT NOT NULL)"""
DDL = (
    BOUNDARY_DDL,
    "CREATE TABLE restores(approval_floor INTEGER NOT NULL, created TEXT NOT NULL)",
    "CREATE TABLE decisions(id TEXT PRIMARY KEY, created TEXT NOT NULL)",
    """CREATE TABLE records(id TEXT PRIMARY KEY, decision TEXT NOT NULL REFERENCES decisions,
       kind TEXT NOT NULL, payload TEXT NOT NULL, UNIQUE(decision,kind,id))""",
    """CREATE TABLE versions(id TEXT PRIMARY KEY, decision TEXT NOT NULL REFERENCES decisions,
       parent TEXT, snapshot TEXT NOT NULL REFERENCES records, created TEXT NOT NULL,
       UNIQUE(decision,id), FOREIGN KEY(decision,parent) REFERENCES versions(decision,id))""",
    """CREATE TABLE approvals(seq INTEGER PRIMARY KEY, version TEXT NOT NULL REFERENCES versions,
       target TEXT NOT NULL REFERENCES records, kind TEXT NOT NULL, name TEXT NOT NULL,
       fingerprint TEXT NOT NULL, scope TEXT NOT NULL, action TEXT NOT NULL
       CHECK(action IN ('approved','rejected','revoked')), reviewer TEXT NOT NULL,
       created TEXT NOT NULL, checksum TEXT NOT NULL)""",
    "CREATE INDEX current_review ON approvals(version,kind,name,seq)",
    """CREATE TABLE events(seq INTEGER PRIMARY KEY, version TEXT NOT NULL REFERENCES versions,
       event TEXT NOT NULL, target TEXT NOT NULL REFERENCES records, reviewer TEXT NOT NULL,
       created TEXT NOT NULL, checksum TEXT NOT NULL)""",
)


def now():
    return datetime.now(UTC).isoformat()


def safe(text):
    if not isinstance(text, str) or not text.strip() or len(text) > 256 or SECRET.search(text):
        raise ValueError("invalid or sensitive metadata")
    return text


def digest(*parts):
    return sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()


def encode(obj):
    if type(obj) not in TYPES.values():
        raise ValueError("unsupported record")
    raw = obj.model_dump_json()
    if len(raw.encode()) > MAX_BYTES or SECRET.search(raw):
        raise ValueError("oversized or sensitive record")
    try:
        clean = type(obj).model_validate_json(raw)
        if clean != obj or clean.model_dump_json() != raw:
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError("invalid record") from None
    return raw


def location(name):
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
        raise ValueError("expected local database name")
    if DATA.is_symlink():
        raise ValueError("unsafe data directory")
    DATA.mkdir(mode=0o700, exist_ok=True)
    if not DATA.is_dir() or DATA.stat().st_uid != os.getuid():
        raise ValueError("unsafe owner")
    DATA.chmod(0o700)
    path = DATA / (name + ".sqlite3")
    for suffix in ("", "-journal", "-wal", "-shm"):
        item = path.with_name(path.name + suffix)
        try:
            info = item.lstat()
        except FileNotFoundError:
            continue
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
                or info.st_size > 128 * 1024**2):
            raise ValueError("unsafe database file")
    return path


def _unused(name):
    path = location(name)
    for suffix in ("", "-journal", "-wal", "-shm"):
        if os.path.lexists(str(path) + suffix):
            raise FileExistsError("destination or sidecar exists")
    return path


def _mark(db, name):
    floor = db.execute("SELECT coalesce(max(seq),0) FROM approvals").fetchone()[0]
    events = db.execute("SELECT coalesce(max(seq),0) FROM events").fetchone()[0]
    stamp = now()
    marker = db.execute("INSERT INTO restores VALUES(?,?)", (floor, stamp)).lastrowid
    db.execute("INSERT OR REPLACE INTO recovery VALUES(1,?,?,?)",
               (marker, events, digest(name, marker, floor, events, stamp)))


def _boundary(db, name, *, fresh=False):
    # Never interpret a missing marker as an original database.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recovery'").fetchone():
        raise ValueError("legacy history lacks recovery boundary")
    row = db.execute("""SELECT r.rowid, r.approval_floor, r.created, c.event_floor, c.checksum,
        (SELECT coalesce(max(seq),0) FROM approvals), (SELECT coalesce(max(seq),0) FROM events)
        FROM recovery c JOIN restores r ON r.rowid=c.marker
        WHERE c.id=1 AND c.marker=(SELECT max(rowid) FROM restores)""").fetchone()
    if row is None:
        raise ValueError("missing recovery boundary")
    marker, floor, stamp, events, checksum, last, latest = row
    if (type(floor) is not int or type(events) is not int or not 0 <= floor <= last
            or not 0 <= events <= latest or checksum != digest(name, marker, floor, events, stamp)
            or fresh and (floor != last or events != latest)):
        raise ValueError("invalid recovery boundary")
    return floor, events


def _check(db):
    if db.execute("PRAGMA user_version").fetchone() != (1,):
        raise ValueError("unsupported schema version")
    schema = db.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL")
    # Pre-fix v1 files remain readable for historical inspection only.
    if ({s for s, in schema} not in (set(DDL), set(DDL[1:]))
            or db.execute("PRAGMA page_size").fetchone() != (4096,)):
        raise ValueError("unexpected schema")
    db.execute("PRAGMA max_page_count=32768")
    if (db.execute("PRAGMA integrity_check").fetchone() != ("ok",)
            or db.execute("PRAGMA foreign_key_check").fetchone()):
        raise ValueError("invalid history")


def _copy(source, dest):
    source.backup(dest)


def _prepare(source, path, name):
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, isolation_level=None)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA temp_store=MEMORY")
        _copy(source, db)
        if db.execute("PRAGMA journal_mode=DELETE").fetchone() != ("delete",):
            raise ValueError("snapshot requires a standalone database")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        try:
            _mark(db, name)
            db.commit()
        except BaseException:
            db.rollback()
            raise
        _check(db)
        _boundary(db, name, fresh=True)
    finally:
        db.close()
    if any(os.path.lexists(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("unfinished SQLite snapshot")
    with path.open("rb") as stream:
        os.fsync(stream.fileno())


def _cleanup(path):
    # Only files belonging to this private operation, never the public destination.
    for suffix in ("-journal", "-wal", "-shm", ""):
        Path(str(path) + suffix).unlink(missing_ok=True)
    path.parent.rmdir()


class Storage:
    def __init__(self, name, *, create=False):
        self._name = name
        path = _unused(name) if create else location(name)
        if create:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        elif not path.exists():
            raise FileNotFoundError("missing local history")
        self._identity = path.stat()
        path.chmod(0o600)
        self.db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, isolation_level=None)
        try:
            self.db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_BYTES + 4096)
            for statement in ("PRAGMA trusted_schema=OFF", "PRAGMA foreign_keys=ON",
                              "PRAGMA temp_store=MEMORY"):
                self.db.execute(statement)
            if create:
                with self.transaction():
                    for statement in DDL:
                        self.db.execute(statement)
                    _mark(self.db, name)
                    self.db.execute("PRAGMA user_version=1")
            self.check()
        except BaseException:
            self.close()
            raise

    def check(self):
        _check(self.db)

    def _floors(self):
        return _boundary(self.db, self._name)

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    @contextmanager
    def transaction(self):
        nested = self.db.in_transaction
        self.db.execute("SAVEPOINT batch" if nested else "BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("RELEASE batch" if nested else "COMMIT")
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK TO batch" if nested else "ROLLBACK")
                if nested:
                    self.db.execute("RELEASE batch")
            raise

    def _put(self, decision, obj):
        raw = encode(obj)
        kind = type(obj).__name__
        key = digest(decision, kind, raw)
        if self.db.execute("SELECT 1 FROM records WHERE id=?", (key,)).fetchone():
            if self.get(key) != obj:
                raise ValueError("record conflict")
            return key
        limit = {Ledger: 64, SamplePage: 4096, Proposals: 64, ScenarioRun: 64,
                 Comparison: 32, Robustness: 64, Report: 512, Witness: 2048}.get(type(obj), 4096)
        if self.db.execute("SELECT count(*) FROM records WHERE kind=?", (kind,)).fetchone()[0] >= limit:
            raise ValueError("retention limit")
        self.db.execute("INSERT INTO records VALUES(?,?,?,?)", (key, decision, kind, raw))
        return key

    def get(self, key, decision=None):
        row = self.db.execute("SELECT decision,kind,payload FROM records WHERE id=?", (key,)).fetchone()
        if not row:
            raise KeyError("missing record")
        owner, kind, raw = row
        if (decision is not None and owner != decision or kind not in TYPES
                or digest(owner, kind, raw) != key):
            raise ValueError("corrupt record")
        obj = TYPES[kind].model_validate_json(raw)
        if encode(obj) != raw:
            raise ValueError("noncanonical record")
        return obj

    def copy_to(self, new_name):
        """Backup or restore only to a fresh store, never replace an active database."""
        if self.db.in_transaction:
            raise ValueError("finish transaction before copying")
        if not os.path.samestat(self._identity, location(self._name).stat()):
            raise ValueError("source changed")
        _unused(new_name)
        self.check()
        self._floors()
        path = Path(tempfile.mkdtemp(prefix=".restore-", dir=DATA)) / "snapshot.sqlite3"
        try:
            _prepare(self.db, path, new_name)
            # Atomic create-if-absent. A competing writer cannot be overwritten.
            os.link(path, _unused(new_name))
        finally:
            _cleanup(path)
