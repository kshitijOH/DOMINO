"""Run from the project root with .venv/bin/python -m streamlit run app.py."""
import sqlite3

import streamlit as st
from pydantic import ValidationError

from domino.engine.semantics import CompilationError
from domino.lab.design import ASSETS, go, home, sidebar, title
from domino.lab.pages import VIEWS
from domino.lab.studio import configuration_upload, launch, upload_bytes, message
from domino.lab.configuration import decode
from domino.lab.wizard import wizard
from domino.lab.workspace import Lab, create, names
from domino.persistence.history import History
from domino.schemas.approval import Reviews
from domino.schemas.execution import NumericalScenario, Plan

st.set_page_config(page_title="DOMINO · Decision Intelligence Laboratory", layout="wide",
                   initial_sidebar_state="auto", menu_items={"Get help":None, "Report a bug":None})
st.html(ASSETS / "lab.css")


def enter(name, page="Decision Studio"):
    st.session_state.clear()
    st.session_state.workspace = name
    go(page)
    st.rerun()


def main():
    page = st.session_state.get("page", "Home")
    if page == "Home":
        if home():
            with st.spinner("Opening a hypothetical workspace and comparing six policies…"):
                name = create(demo=True)
                with History(name) as store:
                    Lab.load(store).compare()
            enter(name, "Battle Arena")
    elif page == "Guide":
        wizard()
    elif page in ("Open", "Launch"):
        st.button("DOMINO", icon=":material/arrow_back:", on_click=go, args=("Home",))
        if page == "Open":
            title("Local history", "Existing workspaces", "Open a local laboratory workspace. Current reviews are checked again before execution.")
            available = names()
            if not available:
                st.info("No workspaces yet. Launch a simulation or open the offline demo.")
            else:
                name = st.selectbox("Workspace", available)
                if st.button("Open workspace", type="primary"):
                    with History(name) as store:
                        Lab.load(store)
                    enter(name)
        else:
            title("New workspace", "Launch Decision Simulation", "Describe a decision, define success and choose what to test.")
            with st.container(key="panel_new"):
                st.subheader("Your decision")
                st.caption("Six guided steps · Manual entry or optional AI suggestions · No formulas required")
                st.button("Resume decision guide" if "guide" in st.session_state else "Create a guided decision",
                          on_click=go, args=("Guide",), type="primary")
            st.subheader("Examples and advanced options")
            if st.button("Start free-delivery workspace"):
                enter(create(demo=True))
            st.caption("The hypothetical workspace starts with pinned fixture reviews. Runs require an explicit action.")
            launch()
            with st.expander("Import a plan for review"):
                st.caption("Use a non-fixture Plan JSON without credentials. All imported objects start pending.")
                upload = configuration_upload("Plan")
                if upload:
                    decode(upload_bytes(upload))
                    p = Plan.model_validate_json(upload_bytes(upload))
                    a = NumericalScenario(identifier="baseline", plan_ref=Reviews.fingerprint(p),
                        origin="user_provided", source="local plan", overrides=())
                    st.text(f"Plan reference: {a.plan_ref}\nScenario reference: {Reviews.fingerprint(a)}")
                    cfg = configuration_upload("Optional MutationSpec bound to these references")
                    if st.button("Create pending workspace"):
                        enter(create(plan_json=upload_bytes(upload), config_json=upload_bytes(cfg) if cfg else None))
    else:
        name = st.session_state.workspace
        if name not in names():
            st.error("Local workspace unavailable.")
            st.button("Home", on_click=go, args=("Home",))
            return
        with History(name) as store:
            lab = Lab.load(store)
            sidebar(lab, page)
            st.caption(f"DOMINO   /   {name}   /   Local only")
            VIEWS[page](lab)


try:
    main()
except CompilationError as exc:
    st.error(f"Execution blocked · {exc.issue.code}. Check the current approvals and numerical inputs.")
except ValidationError as exc:
    st.error(message(exc))
except (OSError, sqlite3.Error, ValueError, KeyError, OverflowError, TypeError):
    st.error("Workspace action blocked. Check the local records, authorization and storage limits.")
    st.button("Return home", key="recover", on_click=go, args=("Home",))
