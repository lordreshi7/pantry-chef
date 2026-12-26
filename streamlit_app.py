"""Pantry Chef entry point."""
import streamlit as st

st.set_page_config(page_title="Pantry Chef", page_icon="🌿", layout="wide",
                   initial_sidebar_state="expanded", menu_items={})

from app.demo import cloud

if (not cloud() and st.context.headers
        and st.config.get_option("server.address") not in {"127.0.0.1", "::1", "localhost"}):
    st.error("Local mode requires --server.address 127.0.0.1. For the hosted demo set PANTRY_CHEF_CLOUD_DEMO=1.")
    st.stop()

from app.ui import render

render()
