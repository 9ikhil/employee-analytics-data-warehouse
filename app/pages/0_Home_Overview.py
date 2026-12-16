"""Home / Overview page for the Employee Analytics & Data Warehouse System."""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.shell import (  # noqa: E402
    APP_SUBTITLE,
    APP_TITLE,
    require_page_access,
    initialize_app_state,
    render_mode_banner,
)

state = initialize_app_state()
if not require_page_access(state, "home.view", "Home / Overview"):
    st.stop()

st.title(f"🏢 {APP_TITLE}")
st.caption(APP_SUBTITLE)
render_mode_banner(state)

st.divider()
st.subheader("Your workspace")
st.markdown(
    """
    Use the menu to manage day-to-day people operations and explore workforce trends:

    - **Employees:** Browse the directory, onboard team members, and review career changes.
    - **Projects:** Organize projects, schedules, budgets, and team assignments.
    - **Performance Reviews:** Submit and review employee feedback.
    - **Analytics:** Explore workforce, performance, and project insights.
    """
)
st.info("The sections available to you depend on your account role.")
