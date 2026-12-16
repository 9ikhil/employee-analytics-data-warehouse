"""Main Streamlit multipage entrypoint for the Employee Analytics & Data Warehouse System."""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.shell import (  # noqa: E402
    APP_TITLE,
    has_access,
    initialize_app_state,
    inject_shell_styles,
    render_login_screen,
    render_mode_banner,
    render_sidebar_status,
    sanitize_error_message,
)
from src.db_manager import DatabaseError  # noqa: E402
from src.permissions import AuthenticationSetupError  # noqa: E402


def main() -> None:
    """Configure the Streamlit shell, initialize managers once, and run page navigation."""
    st.set_page_config(
        page_title=APP_TITLE,
        page_icon="🏢",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    inject_shell_styles()
    state = initialize_app_state()

    if state.is_ready and state.authenticated_user is not None and state.auth_manager is not None:
        try:
            refreshed_user = state.auth_manager.get_authenticated_user(
                state.authenticated_user.user_id
            )
        except (AuthenticationSetupError, DatabaseError) as exc:
            state.bind_authenticated_user(None)
            state.auth_setup_error = sanitize_error_message(exc)
        else:
            state.bind_authenticated_user(refreshed_user)

    render_sidebar_status(state)
    if not state.is_ready:
        def _render_workspace_unavailable() -> None:
            render_mode_banner(state)

        st.navigation(
            [
                st.Page(
                    _render_workspace_unavailable,
                    title="Workspace Status",
                    icon="🚨",
                    default=True,
                )
            ],
            position="sidebar",
        ).run()
        return
    if state.authenticated_user is None:
        render_login_screen(state)
        return

    page_specs = [
        ("pages/0_Home_Overview.py", "Home / Overview", "🏠", "home.view"),
        ("pages/1_Employee_Management.py", "Employee Management", "👤", "employees.directory.read"),
        ("pages/2_Project_Management.py", "Project Management", "📁", "projects.read"),
        ("pages/3_Performance_Reviews.py", "Performance Reviews", "⭐", "reviews.read"),
        ("pages/4_Analytics_Dashboard.py", "Analytics Dashboard", "📊", "analytics.kpi"),
        ("pages/5_User_Admin.py", "User & Role Management", "🔐", "users.manage"),
    ]
    pages = [
        st.Page(path, title=title, icon=icon, default=path == "pages/0_Home_Overview.py")
        for path, title, icon, permission in page_specs
        if has_access(state, permission)
    ]

    with st.sidebar:
        st.markdown(f"### 🏢 {APP_TITLE}")
        st.caption("Team operations and workforce insights")

    current_page = st.navigation(pages, position="sidebar")
    current_page.run()


if __name__ == "__main__":
    main()
