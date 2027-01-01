"""The shell: logo, menu and look. The pages live in alligator/modules/."""
import streamlit as st

from alligator.modules import MODULES
from alligator.style import CSS, LOGO

st.set_page_config(page_title="Alligator project", page_icon="🐊", layout="wide")
st.html(CSS)
st.logo(LOGO, size="large")
page = st.navigation({name: [st.Page(**p) for p in pages] for name, pages in MODULES.items()})
page.run()
