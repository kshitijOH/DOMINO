"""Streamlit views. Model values flow through typed records and native text controls."""

import json

import streamlit as st

from domino.schemas.approval import Reviews
from domino.engine.scenarios import factors
from domino.schemas.laboratory import Ledger
from domino.schemas.model import MathematicalModel
from domino.schemas.mutation import Version
from .reporting import boundaries, executive, public
from .studio import discovery_controls, editor
from .configuration import expression
from . import charts
from .design import go, instruments, metrics, plot, title
from .workspace import amount, draft, options


def pretty(name):
    return "AOV" if name == "aov" else name.replace("_", " ").capitalize()


def fmt(n):
    return "Unknown" if n is None else f"{n:,.2f}"


def outcomes(tests, lab):
    units = {r.identifier: r.unit for r in lab.plan.requirements}
    if isinstance(tests, dict):
        items = tests.items()
    else:
        items = [(t.requirement.identifier, t) for t in tests]
    st.dataframe([dict(Requirement=pretty(k), Status=t.status.value, Actual=fmt(t.actual), Unit=units[k],
                       Margin=fmt(t.margin), Violation=fmt(t.violation)) for k, t in items],
                 hide_index=True, width="stretch")


def inspect(lab, item, key, version=None):
    version = version or lab.root
    state = lab.status(version, item)
    if isinstance(item, MathematicalModel):
        st.text(f"{item.output_metric} = {expression(item.expression)}")
        st.text("References · " + ", ".join(sorted(item.references())))
    st.text(("◷ " if state == "pending" else "") + f"{type(item).__name__}  /  {item.identifier}  ·  {state.upper()}")
    with st.expander("Inspect evidence and exact content"):
        st.code(Reviews.fingerprint(item), language=None)
        st.json(item.model_dump(mode="json"), expanded=2)
    with st.form(key + version + state + Reviews.fingerprint(item), clear_on_submit=True):
        action = st.selectbox("Review action", ["approved", "rejected"] +
                              (["revoked"] if state == "approved" else []), format_func=pretty)
        reviewer = st.text_input("Local reviewer reference", max_chars=64)
        confirm = st.checkbox("I reviewed this exact version")
        if st.form_submit_button("Record review"):
            if reviewer.strip() and confirm:
                lab.store.decide(version, item, action, reviewer)
                st.rerun()
            st.warning("Enter a reviewer reference and confirm your review.")


def studio(lab):
    title("Analysis  /  01", "Decision Studio", "Inspect the baseline before exploring its consequences.")
    p = lab.plan
    st.text(f"{lab.brief.title} · {lab.brief.classification} · version {lab.root[:12]}")
    if lab.brief.parent:
        st.text("Previous workspace plan · " + lab.brief.parent)
    if lab.brief.alternatives:
        st.text("Alternatives · " + " / ".join(lab.brief.alternatives))
    with st.container(key="panel_mission"):
        st.text(p.original.decision)
        if p.original.context:
            st.text(p.original.context)
        for objective in p.objectives:
            st.text(objective)
    metrics(("Requirements", len(p.requirements)), ("Mathematical models", len(p.models)),
            ("Input gaps", len(p.gaps)), ("Versions", len(lab.store.history(p.identifier))))
    st.subheader("Decision inputs")
    cfg = lab.config
    roles = {a.variable: "Environmental" for a in lab.stress.axes} if lab.stress else {}
    if cfg:
        roles.update({a.variable: "Policy control" for a in cfg.controls})
    roles.update({r.variable: pretty(r.role) for r in p.roles})
    st.dataframe([dict(Input=pretty(f.identifier), Value=f.value, Unit="INR/orders"
                 if f.identifier in p.per_order else f.unit, Role=roles.get(f.identifier, "Fixed"),
                 Source=getattr(f,"source","Unknown"), Evidence=f.evidence_status.value) for f in (*p.original.facts, *p.gaps)], hide_index=True)
    st.subheader("Business requirements")
    st.dataframe([dict(Requirement=r.statement, Metric=r.target_metric, Rule=r.operator,
                       Threshold=r.threshold, Unit=r.unit) for r in p.requirements], hide_index=True)
    if cfg:
        st.text(cfg.limitations)
    editor(lab)
    discovery_controls(lab)
    st.button("Inspect approvals", on_click=go, args=("Model Review",), type="primary")


def review(lab):
    title("Analysis  /  02", "Model Review", "Approval is specific to this workspace, version and content.")
    st.subheader("Approval Centre")
    items = lab.register()
    labels = [f"{type(x).__name__} · {x.identifier} · {lab.status(v,x)}" for v,x in items]
    st.caption("Check economic meaning, units, evidence and assumptions before approving. Local reviewer references are unauthenticated.")
    with st.container(key="panel_review"):
        idx = st.selectbox("Review target", range(len(items)), format_func=labels.__getitem__)
        version, item = items[idx]
        inspect(lab, item, "model", version)
        if isinstance(item, Version):
            st.caption("Selection is separate from review. Inspect the exact branch in Time Machine.")
            if st.button("Go to selection"):
                st.session_state.inspect_version = version
                go("Time Machine")
                st.rerun()
    with st.expander("Review register"):
        st.dataframe([dict(Object=x.identifier, Kind=type(x).__name__, Status=lab.status(v,x))
                      for v,x in items], hide_index=True)


def butterfly(lab):
    title("Analysis  /  03", "Butterfly Effect", "Follow a hypothesis from trigger to consequence. Edges show proposed influence.")
    discovery_controls(lab)
    proposals = sorted((s for s in lab.scenarios() if s.links), key=lambda s: (-s.depth, -len(s.components)))
    if not proposals:
        st.info("No causal relationships saved.")
        return
    metrics = {x.model.output_metric for x in lab.plan.models}
    events = lab.scenario_runs()
    if events:
        options = list(events)
        preferred = st.session_state.get("scenario_batch")
        selected = st.selectbox("Scenario batch", options,
            index=options.index(preferred) if preferred in events else 0,
            format_func=lambda n:f"#{n} · {events[n].source} · model context {events[n].batch[:12]}")
        run = events[selected]
        proposals = [s for s in proposals if Reviews.fingerprint(s) in run.proposals]
        batch = next(b for b in lab.proposals() if Reviews.fingerprint(b)==run.batch)
        metrics.update(m.output_metric for m in batch.draft.models)
    def describe(p):
        return " + ".join(map(pretty, p.components)) if p.components else pretty(p.identifier)
    scenario = st.selectbox("Causal hypothesis", proposals, format_func=describe)
    links = scenario.links
    if lab.reviews.fixture_only:
        st.caption("Offline hypothetical exercise")
        metrics.update(("delivery_expenditure","capacity_utilisation"))
    statuses = {e.identifier: lab.status(lab.root,e) for e in links}
    nodes = list(charts.depths(scenario))
    st.text(scenario.description)
    st.text(f"{lab.status(lab.root, scenario).upper()} · {scenario.evidence_status} · "
            f"{sum(factors(scenario).values())} review points · not a probability")
    with st.expander("Effects, paths and review priority"):
        st.caption("No numerical propagation. Null values indicate unknown effects.")
        st.json(dict(scenario=scenario.model_dump(mode="json"), priority=factors(scenario)), expanded=2)
    chart, detail = st.columns([2.2, 1])
    with detail:
        focus = st.selectbox("Inspect node", nodes, index=len(nodes)-1, format_func=pretty)
        st.caption(f"Depth {charts.depths(scenario)[focus]} of {scenario.depth} · {pretty(scenario.category)}")
        related = [e for e in links if focus in (e.effect, e.cause)]
        edge = st.selectbox("Relationship", related, format_func=lambda e: f"{pretty(e.cause)} → {pretty(e.effect)}")
        st.text(edge.reasoning)
        st.caption("Underlying assumption")
        st.text(edge.assumption)
        st.text(f"{edge.direction.upper()} · {statuses[edge.identifier].upper()}")
        st.text(f"Evidence: {edge.evidence_status.value}")
        if edge.delay:
            st.text(f"Delay: {pretty(edge.delay)}")
    with chart:
        with st.container(key="panel_graph"):
            mode = st.segmented_control("Graph view", ["3D", "2D", "Table"], default="3D", required=True)
            if mode == "Table":
                st.dataframe([dict(Cause=e.cause, Effect=e.effect, Direction=e.direction,
                                    Status=statuses[e.identifier], Assumption=e.assumption,
                                    Depth=charts.depths(scenario)[e.effect]) for e in links],
                             hide_index=True)
            else:
                plot(charts.causal(scenario, statuses, focus, mode == "3D", metrics), "causal"+mode+Reviews.fingerprint(scenario),
                     "Directed hypotheses. Use the node inspector or table for individual relationships.")
            st.caption("Edges · ◷ Amber pending / ✓ Green approved / × Red rejected. Drag to orbit, scroll to zoom or use pan in the toolbar.")
    st.text(f"Uncertainty: {scenario.uncertainty}")
    st.text("Evidence references: " + (", ".join(scenario.evidence_refs) or "None supplied"))
    target = st.radio("Review scope", ["Relationship", "Scenario"], horizontal=True)
    inspect(lab, edge if target == "Relationship" else scenario, "hypothesis")


def decision_tests(lab):
    title("Analysis  /  04", "Decision Tests", "Recompile the exact baseline against current approvals.")
    st.caption("All applicable requirements use their reviewed measurement units and thresholds.")
    if st.button("Evaluate baseline", icon=":material/play_arrow:", type="primary"):
        lab.baseline()
    saved = lab.events("execution")
    if not saved:
        st.info("No baseline evaluation yet. Review the plan and scenario first.")
        return
    report = lab.saved(saved[0][3])
    st.text(f"Last stored outcome  /  {report.status.value}  ·  {saved[0][5]}")
    for model in lab.plan.models:
        st.text(f"{model.model.output_metric} ({model.unit}) = {expression(model.model.expression)}")
    st.text(" · ".join(f"{v.identifier} {v.value if v.value is not None else 'unknown'} {v.unit}" for v in report.inputs))
    for t in report.tests:
        st.text(f"{t.requirement.target_metric} {t.requirement.operator} {t.requirement.threshold} {t.requirement.unit}")
    outcomes(report.tests, lab)
    with st.expander("Units, numerical inputs and model trace"):
        st.json(public(report), expanded=2)


def command(lab):
    title("Experimentation  /  01", "Simulation Command Centre",
          "Run an authorized stress search or compare policies on shared assignments.")
    cfg = lab.config
    editor(lab, "stress domain")
    if not lab.stress:
        st.info("This plan has no environmental search configuration.")
        return
    a, b = st.columns(2)
    with a:
        if st.button("Run stress search", icon=":material/radar:", width="stretch"):
            with st.spinner("Evaluating approved environmental assignments…"):
                lab.search()
    with b:
        if st.button("Compare policies", disabled=not cfg, type="primary", icon=":material/compare_arrows:", width="stretch"):
            with st.spinner("Evaluating shared conditions and saving alternatives…"):
                lab.compare()
    operations = [e for e in reversed(list(lab.store.events(lab.root))) if e[2] in ("comparison","search")]
    if not operations:
        st.info("Idle · No completed operations. No evaluations have been consumed.")
    else:
        event = st.selectbox("Completed operation", operations,
            format_func=lambda e: f"{pretty(e[2])} · {e[5][:19]} UTC · #{e[0]}")
        result = lab.saved(event[3])
        paired = event[2] == "comparison"
        used = result.consumed if paired else result.evaluated
        cap = result.config.evaluations if paired else result.config.budget.evaluations
        counts = result.original.counts if paired else result.counts
        # History.archive writes the underlying search before its comparison in one transaction.
        search = result
        if paired:
            prior = next((e for e in operations if e[0] < event[0] and e[2] == "search"), None)
            search = lab.saved(prior[3]) if prior else None
            if search and search.config != result.config.stress:
                search = None
        st.html(f'<div class="cluster"><div class="line">Evaluation budget'
                f'<strong>{used:,} / {cap:,}</strong></div><div class="rail">'
                f'<div style="width:{100*used/cap:.4f}%"></div></div>{cap-used:,} remaining</div>')
        instruments(counts)
        if search:
            metrics(("Verified interactions", search.verified_interactions),
                    ("Observed transitions", len(search.transitions)+search.transitions_omitted))
            st.caption("Interactions and transition intervals refer to the original stress search.")
        st.text(f"Idle · Last selected operation stopped by {pretty(result.termination).lower()}")
        st.caption(f"Invalid {counts['INVALID']} · Incomplete {counts['INCOMPLETE']} · Sample counts do not estimate real-world probability.")
        if paired:
            st.text(f"{len(result.environments)} shared assignments · {len(result.evaluated)} alternatives · {len(result.rejected)} excluded")
        else:
            st.text(f"{result.verified_interactions} verified interactions · {result.infeasible} infeasible points")
            if result.transitions:
                st.dataframe([t.model_dump(mode="json") for t in result.transitions], hide_index=True)
        if search:
            with st.expander("Counterexamples and reproduction keys"):
                st.text(f"{search.infeasible} infeasible · {search.duplicates} duplicates · {search.iterations} iterations")
                st.json(public(search.model_dump(mode="json", include={"smallest","worst","failure_index",
                    "smallest_interaction","retained","limitations","termination"})), expanded=1)
                if search.failure_index:
                    entry = st.selectbox("Replay ticks", search.failure_index, format_func=str)
                    if st.button("Replay selected counterexample"):
                        st.json(public(lab.replay(entry[0])), expanded=1)
            with st.expander("Breaking Point Explorer"):
                st.caption("Observed single-variable intervals. Other axes remain at baseline. No global threshold is inferred.")
                rows = result.environments if paired else ()
                if not paired:
                    ledger = next((l for l in lab.records(Ledger) if l.report == event[3]), None)
                    if ledger:
                        rows = lab.observations(ledger)
                    else:
                        linked = next((x for x in operations[::-1] if x[0]>event[0]), None)
                        if linked and linked[2]=="comparison":
                            rows = lab.saved(linked[3]).environments
                if not rows:
                    st.caption("Legacy summary only. Assignment margins are unavailable.")
                if not search.transitions:
                    st.text("No verified transition observed.")
                else:
                    st.json(list(boundaries(search, rows)), expanded=3)
        st.download_button("Download historical report", json.dumps(public(result)),
                           file_name="domino-report.json", mime="application/json")
    with st.expander("Configured domain and limits"):
        st.json((cfg or lab.stress).model_dump(mode="json"), expanded=2)


def comparison(lab):
    events = lab.events("comparison")
    if not events:
        st.info("Run Compare policies in the Command Centre to create a paired report.")
        return None
    idx = st.selectbox("Experiment", range(len(events)),
                       format_func=lambda i: f"#{events[i][0]} · {events[i][5][:19]} UTC")
    return lab.saved(events[idx][3])


def inspect_assignment(lab, envs, indices, key):
    if not indices:
        st.info("No assignments match this filter.")
        return
    idx = st.selectbox("Inspect assignment", indices, key=key, format_func=lambda i:
                       f"#{i+1} · {envs[i].original.status.value} · ticks {envs[i].ticks}")
    e = envs[idx]
    st.text("   /   ".join(f"{pretty(k)} {v}" for k, v in e.inputs.items()))
    outcomes(e.original.tests, lab)
    if e.original.status == "FAIL":
        if st.button("Replay under current reviews", key=key+"_replay"):
            result = lab.replay(e.ticks)
            witness = next((w for w in result.retained if w.observation.point == e.ticks), None)
            if witness:
                st.json(public(witness), expanded=2)
            else:
                st.text(result.conclusion)
    return idx


def observations(lab, heatmap=False):
    title("Experimentation", "Vulnerability Heatmap" if heatmap else "Decision Risk Landscape",
          "Explore measured outcomes only. Each assignment includes all environmental inputs.")
    spec = lab.stress
    if not spec:
        st.info("No stress domain configured.")
        return
    ledgers = list(lab.records(Ledger))[::-1]
    if ledgers and (not lab.events("comparison") or
            st.radio("Source", ["Stored comparison", "Stored search"], horizontal=True) == "Stored search"):
        ledger = st.selectbox("Stored search ledger", ledgers, format_func=lambda l:l.report[:16])
        envs = lab.observations(ledger)
        rules = [t.requirement for t in lab.saved(ledger.report).baseline.tests]
    else:
        report = comparison(lab)
        if not report:
            return
        envs, rules = report.environments, report.requirements
    axes = [a for a in spec.axes if a.upper > a.lower]
    if len(axes) < 2:
        st.info("Choose a domain with at least two varying axes for this visualization.")
        inspect_assignment(lab, envs, list(range(len(envs))), "single")
        return
    a, b, c = st.columns([1,1,1.6])
    x = a.selectbox("Horizontal axis", axes, format_func=lambda t: pretty(t.variable))
    y = b.selectbox("Vertical axis", [v for v in axes if v != x], format_func=lambda t: pretty(t.variable))
    rule = c.selectbox("Requirement", rules, format_func=lambda r:r.statement)
    st.text(f"{pretty(rule.target_metric)} {rule.operator} {rule.threshold:,.2f} {rule.unit} · signed margin in {rule.unit}")
    indices = list(range(len(envs)))
    with st.container(key="panel_risk"):
        if heatmap:
            xs, ys, cells = charts.bins(envs, spec, x, y)
            slot = st.empty()

            st.caption("Failed / valid observations across other inputs. Dots are unevaluated. N/A means only invalid or incomplete observations.")
            cell = st.selectbox("Inspect evaluated bin", sorted(cells), format_func=lambda k:
                f"{pretty(x.variable)} {xs[k[1]]} · {pretty(y.variable)} {ys[k[0]]} · {len(cells[k])} observed")
            indices = cells[cell]
            fig = charts.heat(envs, rule, xs, ys, cells, cell)
            fig.update_layout(xaxis_title=charts.unit(x), yaxis_title=charts.unit(y))
            with slot.container():
                plot(fig, "heat", "Copper outlines the selected bin. Dots are unevaluated.")
        else:
            flat = st.toggle("2D projection", value=False)
            slot = st.empty()
            missing = sum(e.original.tests[rule.identifier].margin is None for e in envs)
            st.caption(f"{len(envs)} observations · {missing} without a margin. Use 2D to see invalid and incomplete points. No interpolation.")
    st.text("Units   /   " + "   ·   ".join(f"{pretty(a.variable)} ({a.unit})" for a in spec.axes))
    only = st.checkbox("Only failures of this requirement")
    selected = inspect_assignment(lab, envs, [i for i in indices if not only or
                       envs[i].original.tests[rule.identifier].status == "FAIL"], "heat_idx" if heatmap else "risk_idx")


    if not heatmap:
        with slot.container():
            plot(charts.landscape(envs, (x, y), rule, not flat, spec.axes, selected), "risk"+str(flat),
                 "Copper highlights the inspected assignment. Each marker is an observation.")


def policy(item):
    return "  /  ".join(f"{pretty(k)} {v[0]} → {v[1]}" for k, v in item.changes.items())


def simulator(lab):
    title("Experimentation  /  04", "Decision Mutation Simulator",
          "Edit a draft without triggering execution. A changed policy needs a separate review.")
    cfg = lab.config
    editor(lab, "policy")
    if not cfg:
        st.info("No approved control definitions are attached to this workspace.")
        return
    reviews = lab.reviews
    if not reviews.approval(cfg):
        st.warning("The parent mutation configuration needs current approval.")
        return
    ticks = []
    with st.container(key="panel_draft"):
        for axis in cfg.controls:
            base = axis.lattice[2]
            st.text(f"{pretty(axis.variable)}  /  Original {amount(axis, base)} {axis.unit}")
            if axis.policies:
                tick = st.selectbox("Policy", list(axis.policies), key="policy_"+axis.variable,
                                    index=list(axis.policies.values()).index(base))
                ticks.append(axis.policies[tick])
            else:
                percent = axis.unit == "fraction" and all(
                    v*100 == round(v*100) for v in [axis.lower, axis.step, axis.upper])
                low, step = (round(axis.lower*100), round(axis.step*100)) if percent else (0, 1)
                high = low + step * axis.lattice[3]

                def sync(src, dst):
                    st.session_state[dst] = st.session_state[src]

                slide, number = "slide_"+axis.variable, "tick_"+axis.variable
                st.session_state.setdefault(slide, low+step*base)
                st.session_state.setdefault(number, low+step*base)
                left, right = st.columns([3,1])
                value = left.slider(pretty(axis.variable), low, high, key=slide, step=step,
                                    format="%d%%" if percent else "%d",
                                    on_change=sync, args=(slide,number))
                right.number_input("Percentage" if percent else "Step index", low, high, step=step,
                                   key=number, on_change=sync, args=(number,slide))
                if (value-low) % step:
                    st.warning(f"Use increments of {step} from {low}.")
                    return
                ticks.append((value-low)//step)
            st.metric("Proposed " + pretty(axis.variable), f"{amount(axis, ticks[-1])} {axis.unit}")
            st.caption(f"Resolution {axis.step:g} · Permitted range {axis.lower:g} – {axis.upper:g}")
    st.text(cfg.limitations)
    try:
        proposed = draft(cfg, ticks)
    except ValueError:
        st.warning("Choose at most two changes within the configured candidate budget.")
        return
    if proposed:
        st.caption("This narrower run uses the same stress domain. No alternative will be adopted.")
        inspect(lab, proposed, "draft")
        if st.button("Evaluate authorized draft", type="primary", disabled=not reviews.approval(proposed)):
            with st.spinner("Comparing against the original…"):
                lab.compare(proposed)
            st.rerun()
    else:
        st.info("The controls match the original. Adjust a value to create a draft.")
    past = lab.events("comparison")
    if past:
        saved = lab.saved(past[0][3])
        st.subheader("Latest completed experiment")
        st.caption("Historical results are independent of unsaved slider changes.")
        if proposed and saved.config != proposed:
            st.warning("No preview for this draft. These results use a different configuration.")
        if saved.evaluated:
            choice = st.selectbox("Evaluated proposal", saved.evaluated,
                                  format_func=lambda a: policy(a.mutation))
            paired(saved, choice)
        else:
            st.text("No alternative evaluated. Check the configured budget and exclusions.")
            st.json(saved.exclusions)


def paired(report, alt):
    st.text(policy(alt.mutation))
    idx = st.selectbox("Shared assignment", range(len(report.environments)),
        format_func=lambda i: f"#{i+1} · " + " / ".join(
            f"{pretty(k)} {v}" for k, v in report.environments[i].inputs.items()))
    original = report.environments[idx].original
    rows = []
    for rule in report.requirements:
        old, new = original.tests[rule.identifier], alt.rows[idx].tests[rule.identifier]
        rows.append({"Metric":pretty(rule.target_metric), "Unit":rule.unit, "Original":fmt(old.actual),
                     "Before":old.status.value, "Original margin":fmt(old.margin),
                     "Proposed":fmt(new.actual), "After":new.status.value, "New margin":fmt(new.margin)})
    st.dataframe(rows, hide_index=True)
    with st.expander("Requirement thresholds"):
        for rule in report.requirements:
            st.text(f"{pretty(rule.target_metric)} {rule.operator} {rule.threshold} {rule.unit}")


def arena(lab):
    title("Experimentation  /  05", "Decision Battle Arena",
          "Compare outcomes on identical assignments. Rankings apply only to this sample.")
    report = comparison(lab)
    if not report:
        return
    if report.rejected:
        with st.expander("Excluded policies"):
            st.json(report.exclusions)
    if not report.evaluated:
        st.info("No complete policy comparison was produced.")
        return
    order = report.ranked + report.insufficient
    alt = st.selectbox("Alternative", sorted(report.evaluated, key=lambda a: order.index(a.mutation.identifier)),
                       format_func=lambda a: policy(a.mutation))
    key = alt.mutation.identifier
    versions = lab.store.history(lab.plan.identifier)
    branch = next(v for v in versions if v.mutation == alt.mutation)
    selected = lab.store.selected(lab.plan.identifier)
    state = ("Nondominated" if key in report.nondominated else "Dominated"
             if key in report.dominated else "Insufficient information")
    st.text(f"{state} · Ranking by {report.config.ranking} · " +
            ("Selected locally" if branch == selected else "Not selected"))
    metrics(("Repaired",len(alt.repaired)),("Remaining",len(alt.remaining)),("New failures",len(alt.broken)),
            ("Cost · INR",fmt(alt.cost)))
    a,b = st.columns(2)
    for col, name, stats in ((a, "Original", report.original), (b, "Alternative", alt.summary)):
        with col.container(key="panel_original" if name == "Original" else "panel_proposed"):
            st.subheader(name)
            st.text(" · ".join(f"{pretty(k)} {pair[int(name == 'Alternative')]}" for k, pair in alt.mutation.changes.items()))
            st.text(f"{stats.counts['PASS']} passing · {stats.counts['FAIL']} failing")
            st.dataframe([{"Requirement": pretty(r.identifier), "Worst violation":fmt(stats.worst.get(r.identifier)),
                           "Unit":r.unit} for r in report.requirements], hide_index=True)
    plot(charts.battle(report, alt), "battle", "Grouped counts by decision status")
    paired(report, alt)
    st.text(report.config.limitations)
    with st.expander("Trace repairs and regressions by ledger index"):
        st.json(dict(repaired=alt.repaired, remaining=alt.remaining, newly_broken=alt.broken,
                     requirement_regressions=alt.regressions))


def timeline(lab):
    title("History  /  01", "Decision Time Machine", "Inspect immutable branches, receipts and historical results.")
    versions = lab.store.history(lab.plan.identifier)
    selected = lab.store.selected(lab.plan.identifier)
    preferred = st.session_state.get("inspect_version")
    start = next((i for i, v in enumerate(versions) if v.identifier == preferred), 0)
    v = st.selectbox("Version", versions, index=start, format_func=lambda v:
        ("Original" if not v.mutation else policy(v.mutation))+"  ·  "+v.identifier[:9])
    markers = {}
    for version in versions:
        kinds = [e[2] for e in lab.store.events(version.identifier)]
        markers[version.identifier] = "".join(tag for suffix, tag in (
            ("comparison", "  ◆"), ("_approved", "  ✓"), ("_revoked", "  ⊘"))
            if any(k.endswith(suffix) for k in kinds))
    with st.container(key="panel_timeline"):
        st.caption("Copper · inspecting    /    ◆ experiment    /    ✓ approval event    /    ⊘ revocation event")
        plot(charts.timeline(versions, selected, v, markers), "timeline", "Each line connects a stored parent and child")
    st.text("Selected locally" if v == selected else "Not selected")
    events = list(lab.store.events(v.identifier))
    st.dataframe([{"Event":e[2], "Actor":e[4], "UTC":e[5], "Record":e[3][:12]} for e in events[::-1]],
                 hide_index=True, height=240)
    event = st.selectbox("Inspect historical record", events[::-1],
                         format_func=lambda e:f"#{e[0]} · {e[2]} · {e[5][:19]}")
    item = lab.saved(event[3])
    st.download_button("Download record", json.dumps(public(item)), file_name="domino-record.json",
                       mime="application/json")
    with st.expander("Stored content"):
        st.json(public(item), expanded=1)
    with st.expander("Executive decision report"):
        st.caption("Latest historical results by run type. No experiment is rerun.")
        try:
            md, data = executive(lab)
        except ValueError:
            st.warning("Executive export blocked by report size or content validation.")
        else:
            st.download_button("Executive Markdown", md, "executive.md", "text/markdown")
            st.download_button("Executive JSON", data, "executive.json", "application/json")
    with st.expander("Version review and explicit local selection"):
        inspect(lab, v, "version", v.identifier)
        if lab.store.reviews(v.identifier).approval(v):
            who = st.text_input("Selection reviewer", max_chars=64)
            confirm = st.checkbox("Select this exact version for local history only", key=v.identifier)
            if st.button("Confirm local selection", disabled=not (who.strip() and confirm)):
                lab.store.select(v.identifier, who)
                st.rerun()


VIEWS = {"Decision Studio": studio, "Model Review": review, "Butterfly Effect": butterfly,
         "Decision Tests": decision_tests, "Command Centre": command, "Risk Landscape": observations,
         "Vulnerability Heatmap": lambda lab: observations(lab, True), "Mutation Simulator": simulator,
         "Battle Arena": arena, "Time Machine": timeline}
