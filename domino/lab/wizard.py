"""A per-session draft. No writes until the review screen is confirmed."""
import json
from uuid import uuid4

import streamlit as st

from domino.config import load_settings
from domino.generation.errors import DiscoveryError, Failure
from domino.generation.interpretation import Interpreter, interpret
from .design import go, title
from .guided import (OPS, ROLES, UNITS, Guidance, baseline, check_inputs, check_rules,
                     description, document, require, unresolved)
from .studio import message, submit

STEPS = ("Describe your decision", "Understand your inputs", "Clarify missing information",
         "Define success", "Controls and uncertainties", "Review and initialize")
EVIDENCE = ["User-provided", "Hypothetical", "AI-proposed"]
ANSWERS = ["Keep unknown", "Defer", "Provide a value", "Assume a value"]


def row(**fields):
    return {"uid": uuid4().hex, **fields}


def field(item, key, label, *, options=None, labels=None, area=False, flag=False, **kwargs):
    # Widgets disappear on navigation. Keep their values in a separate session draft.
    widget = "guide_"+item["uid"]+"_"+key
    def update():
        item[key] = st.session_state[widget]
        if key in ("name","source","detail","unit","evidence","value","operator","scope","statement"):
            item.pop("reviewed", None)
            st.session_state.pop("guide_"+item["uid"]+"_reviewed", None)
    args = dict(key=widget, on_change=update, **kwargs)
    if flag:
        value = st.checkbox(label, value=item.get(key, False), **args)
    elif options is not None:
        pos = options.index(item[key]) if item.get(key) in options else None
        value = st.selectbox(label, options, index=pos,
                             format_func=lambda x: labels.get(x,x) if labels else x, **args)
    else:
        value = (st.text_area if area else st.text_input)(label, value=item.get(key,""), **args)
    item[key] = value
    return value


def units(r):
    options = list(UNITS)
    if r.get("unit") and r["unit"] not in options:
        options.append(r["unit"])
    field(r, "unit", "Unit", options=options, accept_new_options=True,
          placeholder="Choose or type a unit", help="For example, choose Rupees per item for a price. "
          "For other rates type a unit such as INR per hour. Use the same quantity name in both fields.")


def remove(rows, r, label):
    if st.button(label, key="del_"+r["uid"], icon=":material/close:"):
        rows.remove(r)
        st.rerun()


def add(rows, label, **values):
    if st.button(label, icon=":material/add:", disabled=len(rows) >= 24):
        rows.append(row(**values))
        st.rerun()


def suggest(d):
    payload = json.dumps(description(d), ensure_ascii=False)
    d.pop("proposal", None)
    result = interpret(payload, Interpreter(load_settings()))
    d["batch"] = uuid4().hex
    d["proposal"] = (payload, result)


def interpretation_help(detail):
    if "relationship" in detail:
        return "A relationship can only describe uncertainty. Record it as an open question without a number, unit, comparison or role."
    if "unit" in detail:
        return "Check the measurement and rate in your description. For example, distinguish total rupees from rupees per customer."
    if "operator" in detail or "comparison_" in detail or "requirement" in detail:
        return "State each target with its measure, comparison, amount and unit. Give roles only to inputs."
    if "evidence" in detail:
        return "AI suggestions must remain unverified. Enter facts and their sources manually."
    if "number_" in detail or "value" in detail:
        return "State each known amount alongside its own measure. Leave genuinely missing numbers blank."
    return "Use separate statements for known inputs, missing information and business targets, or continue manually."


def offer(d):
    st.caption("Continue manually for free. The experimental AI action sends only the four fields above "
               "to Gemini once. Leave out confidential information.")
    if st.button("Interpret with Gemini", icon=":material/auto_awesome:"):
        try:
            suggest(d)
        except DiscoveryError as exc:
            if exc.reason == Failure.INVALID_FIRST:
                st.error("Nothing was added. " + interpretation_help(exc.detail))
            else:
                st.error("Interpretation unavailable. Check local Gemini access or continue manually. "
                         "No suggestions were applied.")
            st.text(str(exc))
        except Guidance as exc:
            st.warning(str(exc))
        except ValueError:
            st.error("Shorten the description and remove sensitive information.")
    if "proposal" not in d:
        return
    payload, result = d["proposal"]
    if json.loads(payload) != {k: d[k].strip() for k in json.loads(payload)}:
        del d["proposal"]
        st.info("Your description changed. Earlier suggestions were cleared.")
        return
    st.subheader("AI suggestions · unconfirmed")
    st.caption("Select only suggestions you want to edit. No approvals are granted.")
    picked = []
    for i, s in enumerate(result.suggestions):
        label = f"{s.kind.title()} · {s.name}"
        if s.value is not None:
            label += f" {OPS.get(s.operator, '')} {s.value} {s.unit}"
        if s.role:
            label += " · "+ROLES[s.role]
        if st.checkbox("Include suggestion "+str(i+1), key="pick_"+d["batch"]+str(i)):
            picked.append(s)
        st.text(label+" — "+s.detail)
    for text in result.questions:
        st.text(text)
    if st.button("Add selected suggestions and questions", disabled=not (picked or result.questions)):
        additions = dict(inputs=[], rules=[], questions=[row(text=q, ai=True) for q in result.questions])
        for s in picked:
            if s.kind == "relationship":
                additions["questions"].append(row(text=s.name+" — "+s.detail, ai=True))
                continue
            label = next((k for k,v in UNITS.items() if v == s.unit), s.unit)
            item = row(name=s.name, unit=label, ai=True, value="" if s.value is None else str(s.value))
            if s.kind == "requirement":
                additions["rules"].append(item | dict(statement=s.detail, operator=s.operator))
            else:
                additions["inputs"].append(item | dict(detail=s.detail, role=s.role,
                    evidence="Unknown" if s.value is None else "AI-proposed", source="AI interpretation"))
        if any(len(d[k])+len(v)>24 for k,v in additions.items()):
            st.error("Select fewer suggestions. Each section holds 24 entries.")
            return
        for k,v in additions.items():
            d[k].extend(v)
        del d["proposal"]
        d["stage"] = 1
        st.rerun()


def describe(d):
    field(d, "title", "Decision title", max_chars=128)
    field(d, "decision", "What are you considering?", area=True, max_chars=2000)
    field(d, "objective", "Business objective", max_chars=512)
    field(d, "context", "Relevant context (optional)", max_chars=1600)
    offer(d)


def inputs(d):
    st.caption("Add known amounts and missing numbers. For a percentage use a proportion such as 0.20 for 20%.")
    for i,r in enumerate(d["inputs"], 1):
        with st.expander(f"Input {i}", expanded=True):
            field(r,"name","Display name",max_chars=96)
            field(r,"detail","Description (optional)",max_chars=360)
            field(r,"evidence","Classification",options=EVIDENCE+["Unknown"])
            a,b = st.columns(2)
            if r["evidence"] != "Unknown":
                with a:
                    field(r,"value","Numerical value",max_chars=32)
            with b:
                units(r)
            if r["evidence"] != "Unknown":
                field(r,"source","Source or reason",max_chars=256)
            if r.get("ai") or r["evidence"]=="AI-proposed":
                field(r,"reviewed","I reviewed this AI suggestion for my draft",flag=True)
            remove(d["inputs"], r, "Remove input")
    add(d["inputs"], "Add input")


def clarify(d):
    missing = [r for r in d["inputs"] if r["evidence"] == "Unknown"]
    if not missing:
        st.caption("No missing numbers declared. Add unknown inputs in the previous step if needed.")
    for r in missing:
        st.text(f"What is the value of {r['name']} ({r['unit']})?")
        r.setdefault("answer", ANSWERS[0])
        field(r,"answer","How should we handle it?",options=ANSWERS)
        if not unresolved(r):
            field(r,"answer_value","Clarified value",max_chars=32)
            field(r,"answer_source","Source or assumption",max_chars=256)
    st.subheader("Open questions")
    st.caption("Record uncertainties such as how customers might respond. A question never changes a number.")
    for q in d["questions"]:
        if q.get("ai"):
            st.caption("AI question · unverified")
        field(q,"text","Question or unknown relationship",max_chars=360)
        field(q,"response","Answer or assumption (leave blank to defer)",max_chars=500)
        remove(d["questions"], q, "Remove question")
    add(d["questions"], "Add a question")


def success(d):
    st.caption("Choose an existing input or type a new metric. New metrics await a formula. "
               "For the same measure use the same name and unit.")
    names = {item["uid"]: item for item in d["inputs"]}
    for i,r in enumerate(d["rules"], 1):
        with st.expander(f"Requirement {i}", expanded=True):
            if r.get("binding") not in names:
                if r.get("binding") not in (None, "new"):
                    st.warning("The linked input was removed. Check the measure again.")
                    r.pop("name", None)
                r["binding"] = "new"
            labels = {"new": "A calculated result", **{k:v["name"] for k,v in names.items()}}
            binding = field(r,"binding","Measure",options=list(labels),labels=labels)
            if binding == "new":
                field(r,"name","Metric name",max_chars=96)
            else:
                r["name"], r["unit"] = names[binding]["name"], names[binding]["unit"]
                st.text("Unit · "+r["unit"])
            a,b = st.columns(2)
            with a:
                field(r,"operator","Comparison",options=list(OPS),labels=OPS)
            with b:
                field(r,"value","Target",max_chars=32)
            if binding == "new":
                units(r)
            r.setdefault("scope","all")
            field(r,"scope","Applies to",options=["all","baseline"],
                  labels={"all":"All scenarios","baseline":"Baseline only"})
            field(r,"statement","Requirement in your words (optional)",max_chars=360)
            if r.get("ai"):
                field(r,"reviewed","I reviewed this proposed target",flag=True)
            remove(d["rules"],r,"Remove requirement")
    add(d["rules"],"Add requirement")


def controls(d):
    st.caption("Set roles for known amounts. Ranges are optional proposals for later review. "
               "Change a baseline in Inputs or Clarify.")
    for r in d["inputs"]:
        if unresolved(r):
            continue
        with st.container(border=True):
            st.text(f"{r['name']}  ·  {baseline(r)}  ·  {r['unit']}")
            role = field(r,"role","Who controls this?",options=list(ROLES),labels=ROLES)
            if role in ("environmental","controlled") and field(r,"range","Propose a range",flag=True):
                for col,k,label in zip(st.columns(3),("low","high","step"),("Minimum","Maximum","Increment")):
                    with col:
                        field(r,k,label,max_chars=32)
                field(r,"whole","Whole numbers only",flag=True)
                field(r,"range_evidence","Range evidence",options=EVIDENCE)
                if role=="controlled":
                    field(r,"policies","Optional names from minimum to maximum, one per line",
                          area=True,max_chars=512)


def summary(d, raw):
    config = json.loads(raw)
    p = config["plan"]
    st.text(config["title"]+" · "+config["classification"].replace("_"," "))
    for text in (p["original"]["decision"],p["objectives"][0],p["original"]["context"]):
        if text:
            st.text(text)
    st.subheader("Starting point")
    facts = iter(p["original"]["facts"])
    for r in d["inputs"]:
        if unresolved(r):
            continue
        f = next(facts)
        st.text(f"{f['description']} · {baseline(r)} {r['unit']} · {ROLES[r['role']]} · {f['source']}")
        if r["role"] != "fixed" and r.get("range"):
            st.text(f"Proposed {r['low']} to {r['high']} by {r['step']} · {r['range_evidence']}")
            if r["role"]=="controlled" and r.get("policies"):
                st.text(r["policies"])
    for g in p["gaps"]:
        st.text("Unresolved · "+g["description"]+" · "+g["unit"])
    st.subheader("Success criteria")
    for original, r in zip(d["rules"], p["requirements"]):
        if original.get("statement"):
            st.text(r["statement"])
        st.text(f"{original['name']} · {OPS[r['operator']]} {r['threshold']} {r['unit']} · {r['scenario_scope']}")
    for q in d["questions"]:
        if q.get("text","").strip():
            st.text("Unverified · "+q["text"]+" · "+(q.get("response","").strip() or "Deferred"))
    st.caption("Hypothetical values, AI suggestions and ranges are unverified assumptions.")
    if config.get("search"):
        st.caption("Pending stress plan · up to 96 assignments. No automatic execution.")
    if config.get("mutation"):
        st.caption("Pending comparison · up to eight alternatives and 864 evaluations.")
    elif any(r.get("range") and r.get("role")=="controlled" for r in d["inputs"]):
        st.info("Control limits saved as proposals. Add an uncertainty range to configure paired comparisons.")
    st.caption("All reviews start pending. In Decision Studio, open Model and scenario discovery "
               "to find formulas, then select a model batch to explore scenarios. Inspect approvals opens the Approval Centre.")


def validate(d, stage):
    if stage == 0:
        description(d)
    elif stage == 1:
        require(d["inputs"], "Add at least one known or unknown input.")
        check_inputs(d["inputs"])
    elif stage == 2:
        for r in d["inputs"]:
            if not unresolved(r):
                baseline(r)
                if r["evidence"] == "Unknown":
                    require(r.get("answer_source","").strip(), "Add the source of your clarified value.")
    elif stage == 3:
        check_rules(d["rules"])
        names = {r["name"].strip().casefold() for r in d["inputs"]}
        for rule in d["rules"]:
            require(rule["binding"] != "new" or rule["name"].strip().casefold() not in names,
                    "Choose the matching input under Measure or give the calculated result a distinct name.")
    else:
        return document(d)


def wizard():
    d = st.session_state.setdefault("guide", row(stage=0, inputs=[], rules=[], questions=[]))
    step = d["stage"]
    title(f"Decision guide  /  {step+1:02} of 06", STEPS[step], "Draft only · nothing is saved until you confirm.")
    st.progress((step+1)/6)
    with st.container(key="panel_guide"):
        if step < 5:
            (describe, inputs, clarify, success, controls)[step](d)
        else:
            summary(d, document(d))
    back, forward = st.columns(2)
    with back:
        if st.button("Back" if step else "Exit to launch"):
            if step:
                d["stage"] -= 1
            else:
                go("Launch")
            st.rerun()
    with forward:
        if st.button("Create pending workspace" if step == 5 else "Continue", key=f"continue_{step}", type="primary"):
            try:
                raw = validate(d, step)
            except Guidance as exc:
                st.warning(str(exc))
            except ValueError as exc:
                st.error(message(exc))
            else:
                if step == 5:
                    submit(raw)
                else:
                    d["stage"] += 1
                    st.rerun()
