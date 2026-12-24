"""Local Pantry Chef entry point."""
import streamlit as st

st.set_page_config(page_title="Pantry Chef", page_icon="🌿", layout="wide",
                   initial_sidebar_state="expanded", menu_items={})

from app.ui import render

render()
