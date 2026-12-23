from base64 import b64encode
from html import escape
from pathlib import Path

import streamlit as st

ASSETS = Path(__file__).parent / "assets"


def image(name):
    return "data:image/svg+xml;base64," + b64encode((ASSETS / name).read_bytes()).decode()


LOGO = f'<div class="logo"><img src="{image("mark.svg")}" alt="">DOMINO</div>'
PAGES = {
    "Analysis": [("Decision Studio", "edit_square"), ("Model Review", "fact_check"),
                 ("Butterfly Effect", "hub"), ("Decision Tests", "rule")],
    "Experimentation": [("Command Centre", "monitoring"), ("Risk Landscape", "view_in_ar"),
                        ("Vulnerability Heatmap", "grid_view"), ("Mutation Simulator", "tune"),
                        ("Battle Arena", "compare_arrows")],
    "History": [("Time Machine", "history")],
}


def go(page):
    st.session_state.page = page


def home():
    with st.container(key="home"):
        st.html(f'<div class="line home-top">{LOGO}<span class="status">Offline laboratory</span></div>')
        left, right = st.columns([1.03, 1], vertical_alignment="center")
        with left:
            st.html("""<div class="lead"><div class="lid">Generative Adversarial Decision Testing</div>
            <h1>Every decision<br>has a <span>breaking<br>point.</span></h1>
            <p>Discover it. Challenge it. Engineer a better one.</p></div>""")
            st.button("Initialize Simulation", type="primary", icon=":material/arrow_forward:",
                      icon_position="right", on_click=go, args=("Launch",))
            st.button("Explore Existing Workspace" if "workspace" in st.session_state else "Explore Laboratory", icon=":material/folder_open:", on_click=go, args=("Open",))
            demo = st.button("Open offline demo", icon=":material/play_circle:", type="tertiary")
        with right:
            st.html(f'<img class="art" src="{image("chain.svg")}" alt="Six dominoes in a chain reaction">')
        st.html('<div class="line foot"><span>DOMINO &nbsp; / &nbsp; Local workspace</span>'
                '<span>Offline demo · Hypothetical free delivery · 384 shared conditions</span></div>')
        return demo


def title(group, name, text):
    st.html(f'<div class="intro"><div class="lid">{escape(group)}</div><h1>{escape(name)}</h1>'
            f'<p>{escape(text)}</p></div>')


def metrics(*items):
    for col, (name, value) in zip(st.columns(len(items)), items):
        col.metric(name, value)


def instruments(counts):
    """Use all observed assignments as the denominator, including invalid results."""
    total = sum(counts.values())
    if not total:
        st.info("No evaluated assignments.")
        return
    columns = st.columns(3)
    columns[0].metric("Evaluated assignments", f"{total:,}")
    for column, status, label, color in (
        (columns[1], "PASS", "Passing", "#4ADE80"),
        (columns[2], "FAIL", "Counterexamples", "#F87171"),
    ):
        value = counts[status]
        angle = value / total * 270
        column.html(f'<div class="cluster dial"><div aria-hidden="true" class="arc" '
                    f'style="background:conic-gradient(from 225deg,{color} {angle:.4f}deg,'
                    f'#51595f 0deg 270deg,transparent 270deg)"></div>'
                    f'<div>{label}<br><strong>{value:,}</strong> / {total:,}</div></div>')


def sidebar(lab, page):
    with st.sidebar:
        st.html(LOGO)
        statuses = [lab.status(lab.root,i) for i in lab.items]
        st.html(f'<div class="sidebox"><div class="lid">Workspace</div>'
                f'<b>{escape(lab.plan.identifier.replace("_"," ").title())}</b>'
                f'<small>{escape(lab.brief.classification.replace("_"," "))}<br>{statuses.count("approved")}'
                f'/{len(statuses)} run inputs approved<br>◷ {statuses.count("pending")} pending review</small></div>')
        for group, pages in PAGES.items():
            st.html(f'<div class="lid group">{group}</div>')
            for name, icon in pages:
                st.button(name, icon=f":material/{icon}:", on_click=go, args=(name,),
                          type="primary" if name == page else "secondary", width="stretch")
        st.divider()
        st.button("Switch workspace", icon=":material/swap_horiz:", on_click=go,
                  args=("Home",), width="stretch")


def plot(fig, key, alt):
    st.plotly_chart(fig, theme=None, width="stretch", key=key, alt=alt,
                    config={"displaylogo": False, "scrollZoom": True, "responsive": True,
                            "modeBarButtonsToRemove": ["sendDataToCloud"]})
