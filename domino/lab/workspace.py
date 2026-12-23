"""Local laboratory controller. A run always gets current, version-scoped reviews."""
import json
from dataclasses import dataclass
from decimal import localcontext
from uuid import uuid4

from domino.engine.compiler import compile_tests
from domino.engine.runner import run
from domino.generation.provider import MockProvider
from domino.generation.scenarios import generate_scenarios
from domino.mutation.engine import experiment, validate_controls
from domino.mutation.results import Environment, row, summary, validate_row
from domino.persistence.history import History
from domino.persistence import storage
from domino.schemas.approval import Reviews
from domino.schemas.execution import NumericalScenario, Plan
from domino.schemas.laboratory import Brief, Ledger, Proposals, SamplePage
from domino.schemas.mutation import MutationSpec
from domino.schemas.scenario import ScenarioProposal
from domino.schemas.search import SearchSpec, TICKS
from domino.search.domain import assignment
from domino.search.engine import replay, sample
from scripts.demo_mutations import mutation_fixture, persist_fixture
from scripts.demo_scenarios import SCENARIOS, reference

from .configuration import configuration, decode


def hypotheses():
    _, discovery = reference()
    return generate_scenarios(discovery, MockProvider(SCENARIOS.read_text()), Reviews(),
                              fixture=True, allow_repair=False).scenarios


def names():
    if storage.DATA.is_symlink() or not storage.DATA.is_dir():
        return []
    return sorted(p.stem for p in storage.DATA.glob("lab_*.sqlite3") if not p.is_symlink())


def create(*, demo=False, plan_json=None, config_json=None, document=None, parent=None):
    """Only the built-in digest-pinned exercise may receive fixture receipts."""
    brief = spec = None
    if document is not None:
        if demo or plan_json or config_json:
            raise ValueError("ambiguous workspace")
        p, a, spec, c, brief = configuration(document)
        if parent:
            brief = Brief(**dict(brief.model_dump(), parent=parent))
    elif not demo:
        raw = decode(plan_json)
        if not isinstance(raw, dict):
            raise ValueError("expected plan")
        p, a, _, _, brief = configuration(json.dumps({"title": raw.get("identifier"), "plan": raw}))
        if config_json:
            decode(config_json)
        c = MutationSpec.model_validate_json(config_json) if config_json else None
        if c and (c.version != a.plan_ref or c.stress.scenario_ref != Reviews.fingerprint(a)
                  or c.evidence != "hypothetical_search"):
            raise ValueError("scope mismatch")
        if c:
            validate_controls(p, c)
            if p.roles and any(not p.permits(x.variable, "environmental") for x in c.stress.axes):
                raise ValueError("environmental role required")
    name = "lab_" + uuid4().hex[:12]
    with History(name, create=True) as store, store.transaction():
        if demo:
            p, a, c, _ = persist_fixture(store)
        else:
            store.create_decision(p)
            store.save(a.plan_ref, brief)
            if spec:
                store.save(a.plan_ref, spec)
        store.save(a.plan_ref, a)
        if c:
            store.save(a.plan_ref, c)
        if demo:
            for proposal in hypotheses():
                store.save(a.plan_ref, proposal)
    return name


@dataclass
class Lab:
    store: History
    plan: Plan
    anchor: NumericalScenario
    config: MutationSpec | None
    stress: SearchSpec | None
    brief: Brief

    @classmethod
    def load(cls, store):
        roots = store.db.execute("SELECT id FROM versions WHERE parent IS NULL").fetchall()
        if len(roots) != 1:
            raise ValueError("one workspace per store")
        root = roots[0][0]
        plan = store.version(root).plan
        refs = dict(store.db.execute("""SELECT r.kind, min(e.seq) FROM events e JOIN records r
            ON r.id=e.target WHERE e.version=? AND e.event='archived'
            AND r.kind IN ('NumericalScenario','MutationSpec','Brief','SearchSpec') GROUP BY r.kind""", (root,)))

        def read(kind):
            key, = store.db.execute("SELECT target FROM events WHERE seq=?", (refs[kind],)).fetchone()
            return store.get(key, plan.identifier)
        anchor = read("NumericalScenario")
        cfg = read("MutationSpec") if "MutationSpec" in refs else None
        if anchor.plan_ref != root or (cfg and cfg.version != root):
            raise ValueError("mismatched workspace")
        if plan.origin == "hypothetical_fixture" and (plan, anchor, cfg) != mutation_fixture()[:3]:
            raise ValueError("unrecognized fixture")
        stress = cfg.stress if cfg else read("SearchSpec") if "SearchSpec" in refs else None
        brief = read("Brief") if "Brief" in refs else Brief(title=plan.identifier,
            classification="hypothetical" if plan.origin == "hypothetical_fixture" else "user_input")
        if stress and (stress.plan_ref != root or stress.scenario_ref != Reviews.fingerprint(anchor)):
            raise ValueError("unrelated search")
        return cls(store, plan, anchor, cfg, stress, brief)

    @property
    def root(self):
        return self.anchor.plan_ref

    @property
    def reviews(self):
        return self.store.reviews(self.root)

    @property
    def items(self):
        p, c = self.plan, self.config
        items = [p, self.anchor, *(m.model for m in p.models), *p.assumptions, *p.bounds, *p.requirements]
        if c:
            items.extend(e.spec.model for e in (*c.stress.constraints, *c.implementation))
            if c.cost:
                items.append(c.cost.model)
            if c.additional:
                items.append(c.additional)
            items.extend([c.stress, c])
        elif self.stress:
            items.extend(e.spec.model for e in self.stress.constraints)
            items.append(self.stress)
        return items

    def events(self, kind):
        return [e for e in self.store.events(self.root) if e[2] == kind][::-1]

    def saved(self, key):
        return self.store.get(key, self.plan.identifier)

    def records(self, kind):
        rows = self.store.db.execute("""SELECT DISTINCT r.id, min(e.seq) AS first
            FROM events e JOIN records r ON e.target=r.id
            WHERE e.version=? AND e.event='archived' AND r.kind=? GROUP BY r.id ORDER BY first""",
            (self.root, kind.__name__))
        for key, _ in rows:
            yield self.saved(key)

    def scenario_runs(self):
        keys = {row[0] for row in self.store.db.execute(
            "SELECT id FROM records WHERE decision=? AND kind='ScenarioRun'", (self.plan.identifier,))}
        return {e[0]: self.saved(e[3]) for e in self.events("archived") if e[3] in keys}

    def scenarios(self):
        return self.records(ScenarioProposal)

    def proposals(self):
        return self.records(Proposals)

    def register(self):
        items = [(self.root, x) for x in self.items]
        for batch in self.proposals():
            d = batch.draft
            items.extend((self.root, x) for x in (*d.models, *d.assumptions, *d.proposed_bounds))
        for scene in self.scenarios():
            items.extend((self.root, x) for x in (scene, *scene.links))
        items.extend((v.identifier, v) for v in self.store.history(self.plan.identifier))
        return list({(v, type(x), Reviews.fingerprint(x)): (v, x) for v, x in items}.values())

    def status(self, version, item):
        state = self.store.reviews(version).status(item)
        if state == "pending":
            floor, _ = self.store._floors()
            last = self.store.db.execute("""SELECT fingerprint,action FROM approvals WHERE
                version=? AND kind=? AND name=? AND seq>? ORDER BY seq DESC LIMIT 1""",
                (version, type(item).__name__, item.identifier, floor)).fetchone()
            if last == (Reviews.fingerprint(item), "revoked"):
                return "revoked"
        return state

    def baseline(self):
        reviews = self.reviews
        suite = compile_tests(self.plan, self.anchor, reviews)
        report = run(suite, reviews)
        return self.store.save(self.root, report)

    def search(self):
        spec = self.stress
        report, observations = sample(self.plan, self.anchor, spec, self.reviews)
        envs = tuple(Environment(ticks=o.point, inputs=assignment(spec, o.point),
            additional=False, original=row(o.tests), counterexample=None) for o in observations)
        with self.store.transaction():
            key = self.store.save(self.root, report)
            for w in report.retained:
                self.store.save(self.root, w)
            pages = tuple(self.store.save(self.root, SamplePage(report=key, root=self.root,
                offset=i, rows=envs[i:i+32])) for i in range(0, len(envs), 32))
            self.store.save(self.root, Ledger(report=key, root=self.root, pages=pages))
        return key, envs

    def observations(self, ledger):
        report = self.saved(ledger.report)
        if (ledger.root != self.root or report.config != self.stress
                or report.baseline.scenario != self.anchor
                or report.authorization.fingerprint != Reviews.fingerprint(self.stress)):
            raise ValueError("wrong ledger scope")
        rules = {t.requirement.identifier: t.requirement for t in report.baseline.tests}
        rows = []
        for key in ledger.pages:
            page = self.saved(key)
            if (not isinstance(page, SamplePage) or page.report != ledger.report
                    or page.root != self.root or page.offset != len(rows)):
                raise ValueError("invalid sample page")
            for env in page.rows:
                if assignment(report.config, env.ticks) != env.inputs:
                    raise ValueError("invalid assignment")
                validate_row(env.original, rules)
                rows.append(env)
        if (len(rows) != report.evaluated or len({e.ticks for e in rows}) != len(rows)
                or summary(e.original for e in rows).counts != report.counts):
            raise ValueError("invalid search summary")
        return tuple(rows)

    def replay(self, ticks):
        return replay(self.plan, self.anchor, self.stress, self.reviews, ticks)

    def compare(self, config=None):
        cfg = config or self.config
        if config is not None:
            if not self.config or not self.reviews.approval(self.config):
                raise ValueError("parent review required")
            changes = {c.variable: c.policies["draft"] for c in cfg.controls}
            ticks = [changes.get(c.variable, c.lattice[2]) for c in self.config.controls]
            if cfg != draft(self.config, ticks):
                raise ValueError("outside draft scope")
        result, search = experiment(self.plan, self.anchor, cfg, self.reviews)
        return self.store.archive(result, search)


def options(control):
    _, _, base, end = control.lattice
    return sorted(control.policies.values()) if getattr(control, "policies", None) else range(end + 1)


def amount(control, tick):
    if type(tick) is not int or tick not in options(control):
        raise ValueError("unauthorized setting")
    with localcontext(TICKS):
        low, step, *_ = control.lattice
        return low + step * tick


def draft(cfg, ticks):
    """Narrow the lattice to explicit choices. The new fingerprint requires its own review."""
    axes = []
    for control, tick in zip(cfg.controls, ticks, strict=True):
        amount(control, tick)
        base = control.lattice[2]
        if base != tick:
            axes.append(dict(control.model_dump(), policies={"current": base, "draft": tick}))
    if not axes:
        return None
    if len(axes) > 2:
        raise ValueError("choose one or two controls")
    # Preserve all other inputs as fixed. Phase 6 checks implementation and cost dependencies.
    count = 2 ** len(axes) - 1
    if count > cfg.candidates:
        raise ValueError("candidate budget")
    return MutationSpec.model_validate(dict(cfg.model_dump(), controls=tuple(axes),
        identifier="draft_" + Reviews.fingerprint(cfg)[:16] + "_" + "_".join(map(str, ticks)),
        candidates=count))
