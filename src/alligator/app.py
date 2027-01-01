"""The shell: logo, menu and look. The pages live in alligator/modules/."""
import streamlit as st

from alligator import rules
from alligator.modules import MODULES
from alligator.style import CSS, ICON, LOGO

st.set_page_config(page_title="Alligator project", page_icon=str(ICON), layout="wide")
st.html(CSS)
st.logo(LOGO, size="large")
# One shop has nothing to allocate between stores.
pages = {name: {p["url_path"]: st.Page(**p) for p in all_ if not (rules.one_shop() and p["url_path"] == "allocation")}
         for name, all_ in MODULES.items()}
st.session_state["pages"] = {path: p for group in pages.values() for path, p in group.items()}      # for links between pages
page = st.navigation({name: list(group.values()) for name, group in pages.items()})
page.run()
