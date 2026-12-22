"""Chinese labels for Streamlit controls whose labels are fixed by the frontend."""

from pathlib import Path

from streamlit.components.v1 import html


def install():
    script = Path(__file__).with_suffix(".js").read_text(encoding="utf-8")
    html("<script>" + script + "</script>", height=0, tab_index=-1)

