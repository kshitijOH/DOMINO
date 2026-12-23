"""Local application commands. Loading an artifact never installs an authorization."""
from contextlib import contextmanager
from decimal import Decimal
from uuid import uuid4

from domino.engine.runner import Report
from domino.mutation.results import Comparison
from domino.schemas.approval import Review, Reviews
from domino.schemas.execution import Plan
from domino.schemas.mutation import Mutation, Version
from domino.search.results import Robustness, Witness

from .storage import REVIEWABLE, Storage, digest, location, now, safe


class History(Storage):
    def _event(self, version, event, target, actor="local"):
        values = (version, event, target, safe(actor), now())
        self.db.execute("INSERT INTO events VALUES(NULL,?,?,?,?,?,?)", (*values, digest(*values)))

    def events(self, version):
        rows = self.db.execute("SELECT * FROM events WHERE version=? ORDER BY seq", (version,))
        for seq, *values, checksum in rows:
            if digest(*values) != checksum:
                raise ValueError("invalid audit event")
            yield seq, *values

    def create_decision(self, plan):
        if type(plan) is not Plan:
            raise ValueError("expected plan")
        with self.transaction():
            self.db.execute("INSERT INTO decisions VALUES(?,?)", (safe(plan.identifier), now()))
            key = Reviews.fingerprint(plan)
            self._insert(Version(identifier=key, plan=plan))
            self._event(key, "decision_created", self._put(plan.identifier, plan))
            return key

    def _insert(self, version):
        decision = version.plan.identifier
        key = self._put(decision, version)
        parent = version.mutation.parent if version.mutation else None
        self.db.execute("INSERT INTO versions VALUES(?,?,?,?,?)",
                        (version.identifier, decision, parent, key, now()))
        self._event(version.identifier, "version_created", key)

    def version(self, key):
        row = self.db.execute("SELECT decision,parent,snapshot FROM versions WHERE id=?", (key,)).fetchone()
        if not row:
            raise KeyError("unknown version")
        owner, parent, snapshot = row
        value = self.get(snapshot, owner)
        if not isinstance(value, Version) or value.identifier != key or value.plan.identifier != owner:
            raise ValueError("invalid version")
        change = value.mutation
        root = Reviews.fingerprint(value.plan)
        if change:
            if (change.decision != owner or change.parent != parent or parent != root
                    or digest(parent, Reviews.fingerprint(change)) != key):
                raise ValueError("invalid branch")
        elif parent is not None or root != key:
            raise ValueError("invalid root")
        return value

    def history(self, decision):
        rows = self.db.execute("SELECT id FROM versions WHERE decision=? ORDER BY rowid", (decision,))
        return tuple(self.version(key) for key, in rows)

    def compare(self, first, second):
        a, b = self.version(first), self.version(second)
        if a.plan.identifier != b.plan.identifier:
            raise ValueError("different decisions")
        def parameters(v):
            values = {f.identifier: Decimal(str(f.value)) for f in v.plan.original.facts}
            if v.mutation:
                values.update({k: pair[1] for k, pair in v.mutation.changes.items()})
            return values
        x, y = parameters(a), parameters(b)
        return {k: (x[k], y[k]) for k in x if x[k] != y[k]}

    def decide(self, version, item, action, reviewer):
        if type(item) not in REVIEWABLE or action not in ("approved", "rejected", "revoked"):
            raise ValueError("invalid review")
        with self.transaction():
            self._floors()
            v = self.version(version)
            if ((isinstance(item, Version) and item != v) or
                    (isinstance(item, Plan) and (v.mutation or v.plan != item)) or
                    (v.mutation and not isinstance(item, Version))):
                raise ValueError("wrong review version")
            if action == "revoked" and not self.reviews(version).approval(item):
                raise ValueError("no current approval")
            target = self._put(v.plan.identifier, item)
            scope = "fixture" if v.plan.origin == "hypothetical_fixture" else "assignment"
            values = (version, target, type(item).__name__, item.identifier, Reviews.fingerprint(item),
                      scope, action, safe(reviewer), now())
            cur = self.db.execute("INSERT INTO approvals VALUES(NULL,?,?,?,?,?,?,?,?,?,?)",
                                  (*values, digest(*values)))
            self._event(version, type(item).__name__ + "_" + action, target, reviewer)
            return cur.lastrowid

    def reviews(self, version):
        v = self.version(version)
        fixture = v.plan.origin == "hypothetical_fixture"
        result = Reviews(fixture_only=fixture)
        cache = {}
        def lookup(item):
            kind = type(item).__name__
            # Read the latest action even for a registry obtained before a revocation.
            floor, _ = self._floors()
            record = self.db.execute("""SELECT * FROM approvals WHERE version=? AND kind=?
                AND name=? AND seq > ? ORDER BY seq DESC LIMIT 1""",
                                     (version, kind, item.identifier, floor)).fetchone()
            if not record:
                return None
            seq, *values, checksum = record
            _, target, _, name, fingerprint, scope, action, actor, created = values
            if checksum != digest(*values) or scope != ("fixture" if fixture else "assignment"):
                raise ValueError("invalid approval")
            stamp = (self.db.total_changes, self.db.execute("PRAGMA data_version").fetchone(), checksum)
            if cache.get(seq) != stamp:
                stored = self.get(target, v.plan.identifier)
                if (type(stored) is not type(item) or stored.identifier != name
                        or Reviews.fingerprint(stored) != fingerprint):
                    raise ValueError("approval target mismatch")
                cache[seq] = stamp
            if action == "revoked":
                return None
            return Review(item_type=kind, identifier=name, fingerprint=fingerprint, action=action, scope=scope)
        result._lookup = lookup
        return result

    def select(self, version, reviewer):
        with self.transaction():
            v = self.version(version)
            if not self.reviews(version).approval(v):
                raise ValueError("separate version approval required")
            self._event(version, "selected", self._put(v.plan.identifier, v), reviewer)

    def selected(self, decision):
        """A revoked or restored selection stays historical until explicitly selected again."""
        _, event_floor = self._floors()
        row = self.db.execute("""SELECT e.version,e.created FROM events e
            JOIN versions v ON v.id=e.version
            WHERE v.decision=? AND e.event='selected' AND e.seq>? ORDER BY e.seq DESC LIMIT 1""",
                              (decision, event_floor)).fetchone()
        if not row:
            return None
        key, date = row
        v = self.version(key)
        latest = self.db.execute("""SELECT created FROM approvals WHERE version=? AND kind='Version'
            AND name=? ORDER BY seq DESC LIMIT 1""", (key, key)).fetchone()
        if self.reviews(key).approval(v) and latest[0] <= date:
            return v
        return None

    def save(self, version, obj):
        """Archive a historical record. Receipts inside reports have no authority."""
        with self.transaction():
            v = self.version(version)
            key = self._put(v.plan.identifier, obj)
            event = {Report: "execution", Robustness: "search", Witness: "counterexample",
                     Comparison: "comparison", Mutation: "mutation_evaluated"}.get(type(obj), "archived")
            self._event(version, event, key)
            return key

    def archive(self, comparison, search):
        """Atomically persist a completed experiment and its immutable decision branches."""
        with self.transaction():
            cfg = comparison.config
            root = cfg.version
            v = self.version(root)
            reviews = self.reviews(root)
            if (v.mutation or comparison.decision != v.plan.identifier or search.config != cfg.stress
                    or reviews.approval(cfg) != comparison.authorization
                    or reviews.approval(cfg.stress) != search.authorization):
                raise ValueError("mismatched experiment")
            if (not search.baseline.scenario or
                    tuple(t.requirement for t in search.baseline.tests) != comparison.requirements):
                raise ValueError("unrelated search results")
            from domino.mutation.engine import _authorize
            _authorize(v.plan, search.baseline.scenario, cfg, reviews)
            search_key = self.save(root, search)
            self.save(root, search.baseline)
            for witness in search.retained:
                self.save(root, witness)
            report_key = self.save(root, comparison)
            for alt in comparison.evaluated:
                item = alt.mutation
                if (item.parent != root or item.decision != v.plan.identifier
                        or item.authorization != comparison.authorization.fingerprint
                        or item.evidence != cfg.evidence):
                    raise ValueError("invalid provenance")
                key = digest(root, Reviews.fingerprint(item))
                branch = Version(identifier=key, plan=v.plan, mutation=item)
                if self.db.execute("SELECT 1 FROM versions WHERE id=?", (key,)).fetchone():
                    if self.version(key) != branch:
                        raise ValueError("version conflict")
                else:
                    self._insert(branch)
                self.save(key, item)
            return report_key, search_key


@contextmanager
def temporary_history():
    """An isolated, reopenable database under DOMINO/data, cleaned after use."""
    name = "test_" + uuid4().hex
    path = location(name)
    with History(name, create=True):
        pass
    try:
        yield name
    finally:
        path.unlink(missing_ok=True)
