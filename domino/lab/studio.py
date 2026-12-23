"""Native, explicit authoring and discovery actions."""
import json
from hashlib import sha256

import streamlit as st
from pydantic import ValidationError

from domino.engine.semantics import CompilationError
from domino.generation.errors import DiscoveryError
from .configuration import INVENTORY, LIMIT, decode, expression, portable, proposal_revision
from .discovery import submit_generation, preview, training_case
from domino.schemas.approval import Reviews
from domino.schemas.laboratory import ScenarioRun
from .workspace import create
from .design import go


def open_revision(name):
    st.session_state.clear()
    st.session_state.workspace = name
    st.session_state.page = "Decision Studio"
    st.rerun()


def message(exc):
    if isinstance(exc, ValidationError):
        errors = exc.errors(include_input=False, include_context=False, include_url=False)
        if any("controls" in e["loc"] for e in errors):
            return ("Check mutation controls. Custom identifiers need source plan, integer or continuous "
                    "domains, matching units and finite, aligned ticks. Policy values must be unique tick indices.")
        return "Check " + ", ".join(
            ".".join(str(k) for k in e["loc"] if isinstance(k,int) or str(k).isidentifier())[:90]
            + " (" + e["type"] + ")" for e in errors[:4])
    if isinstance(exc, CompilationError):
        if exc.issue.code in ("incompatible_addition", "output_unit_mismatch", "threshold_unit_mismatch"):
            return ("Check the units of the formula and its target. INR/units means rupees per item. "
                    "Multiplying that price by items gives rupees. Add or subtract only like units.")
        if exc.issue.code == "unsupported_unit":
            return "Choose a simple unit such as INR or units, or a rate such as INR/units."
        return "Plan check failed · " + exc.issue.code
    if isinstance(exc, json.JSONDecodeError):
        return f"Malformed JSON at line {exc.lineno}, column {exc.colno}."
    return "Check size, required fields, duplicate keys, references, units, axis baselines and sensitive content."


def submit(raw, lab=None):
    try:
        name = create(document=raw, parent=lab.root if lab else None)
    except (ValueError, TypeError, OverflowError) as error:
        st.error(message(error))
        return
    open_revision(name)


def upload_bytes(upload):
    if not 0 < upload.size <= LIMIT:
        raise ValueError("invalid size")
    return upload.getvalue()


def configuration_upload(label):
    # Streamlit 1.68 only accepts whole MiB. Keep the application limit in the label.
    return st.file_uploader(label + " · 256 KiB maximum", type="json")


def launch():
    st.subheader("Independent decision")
    with st.expander("Create from scratch"):
        st.caption("Start with one measured input and a requirement. Expand the immutable draft in Decision Studio.")
        with st.form("builder"):
            title = st.text_input("Decision title", max_chars=128)
            description = st.text_area("Description", max_chars=2000)
            objective = st.text_input("Objective")
            alternatives = st.text_area("Alternatives · one per line")
            variable = st.text_input("Input identifier")
            unit = st.text_input("Unit")
            baseline = st.number_input("Baseline", value=None, format="%.8f")
            source = st.text_input("Evidence source")
            statement = st.text_input("Requirement")
            op = st.selectbox("Comparison", [">=",">","<=","<","==","!="])
            threshold = st.number_input("Threshold", value=None, format="%.8f")
            if st.form_submit_button("Create independent decision"):
                fact = dict(identifier=variable, unit=unit, description=variable, value=baseline, source=source)
                rule = dict(identifier="goal", statement=statement, unit=unit, target_metric=variable,
                    origin="user_provided", operator=op, threshold=threshold, scenario_scope="all",
                    evidence_refs=[source])
                plan = dict(identifier=title, origin="user_provided", objectives=[objective],
                    original=dict(decision=description, facts=[fact]), models=[], assumptions=[],
                    requirements=[rule], bounds=[], gaps=[])
                submit(json.dumps(dict(title=title, alternatives=alternatives.splitlines(), plan=plan)))
    with st.expander("Import laboratory JSON or try retail replenishment"):
        st.caption("256 KiB maximum. No code, credentials, file paths or approvals. Every run input starts pending.")
        st.download_button("Download hypothetical inventory example", INVENTORY.read_bytes(),
                           file_name="inventory_lab.json", mime="application/json")
        if st.button("Create pending inventory workspace"):
            submit(INVENTORY.read_bytes())
        upload = configuration_upload("Laboratory configuration")
        if upload and st.button("Validate and import"):
            if upload.size > LIMIT:
                st.error("File exceeds 256 KiB.")
            else:
                submit(upload_bytes(upload))


def editor(lab, area="decision"):
    if lab.reviews.fixture_only:
        return
    raw = portable(lab)
    data = decode(raw)
    if area == "decision":
        st.download_button("Download decision configuration", raw, "decision.json", "application/json")
    with st.expander("Edit " + area + " · prepare new version"):
        st.caption("Saving creates a separate immutable workspace. Review every input again. No prior run or approval transfers.")
        st.caption("Edit structured JSON fields. Use [] for empty lists and null for optional configurations. "
                   "Search axes are environmental, controls are deliberate policies and other facts stay fixed.")
        st.download_button("Example with custom numerical controls",
                           INVENTORY.with_name("workshop_lab.json").read_bytes(),
                           "workshop.json", "application/json", key="workshop_"+area)
        st.download_button("Example configuration with search and policies", INVENTORY.read_bytes(),
                           "reference.json", "application/json", key="example_"+area)
        with st.form("revision_"+area):
            fields = {}
            plan = data["plan"]
            if area == "decision":
                data["title"] = st.text_input("Title", data["title"])
                plan["original"]["decision"] = st.text_area("Description", plan["original"]["decision"])
                plan["original"]["context"] = st.text_area("Context", plan["original"].get("context") or "") or None
                plan.setdefault("roles", [])
                st.caption("For custom controls declare one role per fact (controlled, environmental or fixed). "
                           "Add reviewed bounds and set source to plan on each custom control.")
                fields["alternatives"] = data
                fields["facts"] = plan["original"]
                for k in ("objectives","constraints","roles","gaps","models","assumptions","bounds","requirements","per_order"):
                    fields[k] = plan
            fields["search"] = data
            fields["mutation"] = data
            st.caption("Search includes axes, feasibility models, budgets, seed and ranking. Mutation includes policies, "
                       "implementation constraints, optional cost, evaluation limits and ranking. Policy choices are lattice ticks.")
            edits = {k:st.text_area(k.capitalize()+" JSON", json.dumps(d.get(k), indent=2),
                     height=220 if d.get(k) else 85, max_chars=LIMIT) for k,d in fields.items()}
            if st.form_submit_button("Save pending revision"):
                try:
                    for k, text in edits.items():
                        fields[k][k] = decode(text)
                except ValueError as exc:
                    st.error(message(exc))
                else:
                    submit(json.dumps(data), lab)


def discovery_controls(lab):
    if lab.reviews.fixture_only:
        return
    with st.container():
        notice = st.session_state.pop("generation_notice", None)
        if notice and notice[0] == st.session_state.workspace:
            _, seq, target = notice
            saved = lab.saved(target)
            if isinstance(saved, ScenarioRun):
                count = len(saved.proposals) - 1
                noun = "hypothesis" if count == 1 else "hypotheses"
                st.success(f"Scenario batch #{seq} saved · {saved.source} · "
                           f"{count} {noun} pending review plus 1 baseline")
                context = next(b for b in lab.proposals() if Reviews.fingerprint(b) == saved.batch)
                st.text(f"Model context {saved.batch[:12]} · {context.source} · {context.draft.summary}")
                st.button("Inspect generated scenarios", on_click=go, args=("Butterfly Effect",))
            else:
                st.success(f"Model submission #{seq} saved · {saved.source} · "
                           f"Pending models · {len(saved.draft.models)} · {Reviews.fingerprint(saved)[:12]}")
    with st.expander("Model and scenario discovery"):
        st.caption("Only the explicit submission sends the previewed data. One request, no repair. "
                   "Do not submit confidential inputs. Generated hypotheses require separate review.")
        batches = list(lab.proposals())
        batch = None
        if batches:
            batch = st.selectbox("Submission", [None, *batches], format_func=lambda b:
                "Discover models" if b is None else "Discover scenarios · "+Reviews.fingerprint(b)[:12]+" · "+b.source+" · "+b.draft.summary[:45])
        offline = training_case(lab) and st.checkbox("Use deterministic inventory test double · offline")
        try:
            payload = preview(lab, batch)
        except ValueError:
            st.error("Selected context is stale or exceeds the provider input limit.")
            return
        st.json(json.loads(payload), expanded=1)
        token = sha256(payload.encode()).hexdigest()
        label = "Generate scenarios" if batch else "Discover mathematical models"
        if st.button(label + (" · offline double" if offline else " · live Gemini"),
                     key="generate_"+token+str(offline)):
            try:
                _, seq, target = submit_generation(lab, batch, offline=offline, expected=payload)
            except DiscoveryError as error:
                st.error(f"Submission failed · {'offline double' if offline else 'Gemini'} · "
                         f"{error.reason.value} · attempts {error.requests}")
                st.caption("No proposal was saved. Check the submitted information and local provider access. "
                           "If a formula or reference failed validation, review its details below.")
                if error.detail:
                    st.text(error.detail)
            except ValueError:
                st.error("Submission failed. Check for changed inputs, unsafe content or previous reviews.")
            else:
                if batch:
                    st.session_state.scenario_batch = seq
                st.session_state.generation_notice = (st.session_state.workspace, seq, target)
                st.rerun()
    for index, batch in enumerate(reversed(batches)):
        with st.expander(f"Validated proposals · models · {batch.source} · batch {len(batches)-index}"):
            d = batch.draft
            st.caption("Structure validated. Economic correctness is unverified. "
                       "Check output units before saving a revision. For per-item prices, "
                       "declare currency per quantity in Facts (e.g. INR/units).")
            st.json(d.model_dump(mode="json"), expanded=1)
            units = {r.target_metric: r.unit for r in lab.plan.requirements}
            proposals = []
            for model in d.models:
                st.text(f"{model.output_metric} = {expression(model.expression)} · {lab.status(lab.root,model)}")
                proposals.append(dict(model=model.model_dump(mode="json"), unit=units.get(model.output_metric)))
            st.text("Inputs · " + ", ".join(f"{q.identifier} ({q.unit})" for q in (*lab.plan.original.facts,*d.missing)))
            with st.form("proposed_"+sha256(batch.model_dump_json().encode()).hexdigest()):
                for index, entry in enumerate(proposals):
                    if not entry["unit"]:
                        entry["unit"] = st.text_input("Output unit for "+entry["model"]["output_metric"],
                            key=f"output_{Reviews.fingerprint(batch)}_{index}", help="INR means rupees. INR/units means rupees per item.")
                with st.expander("Advanced · edit formula structure"):
                    edits = st.text_area("Proposed models and output units JSON", json.dumps(proposals,indent=2))
                st.caption("Replace models in a new pending version. Matching output gaps are retired. "
                           "Other gaps, assumptions and bounds are retained. "
                           "Current business requirements must still resolve.")
                if st.form_submit_button("Prepare proposal revision"):
                    try:
                        edited = decode(edits)
                        if isinstance(edited, list):
                            for entry, original in zip(edited, proposals):
                                if isinstance(entry, dict) and entry.get("model") == original["model"] and not entry.get("unit"):
                                    entry["unit"] = original["unit"]
                        submit(proposal_revision(lab, d, json.dumps(edited)), lab)
                    except ValueError as error:
                        st.error(message(error))
